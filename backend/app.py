import os
import asyncio
from fastapi import (
    FastAPI,
    WebSocket,
    WebSocketDisconnect,
    Depends,
    HTTPException,
    UploadFile,
    File,
)
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy import select, desc, delete
from sqlalchemy.ext.asyncio import AsyncSession
from dotenv import load_dotenv

from db import SessionLocal, init_db, User, Message, Document, HiddenMessage
from auth import (
    get_password_hash,
    verify_password,
    create_access_token,
    get_current_user_token,
)
from websocket_manager import ConnectionManager
from rag_service import build_llm, process_pdfs, ask_question

load_dotenv()

APP_HOST = os.getenv("APP_HOST", "0.0.0.0")
APP_PORT = int(os.getenv("APP_PORT", "8000"))

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")
FRONTEND_DIR = os.path.normpath(os.path.join(BASE_DIR, "../frontend"))
os.makedirs(UPLOAD_DIR, exist_ok=True)

app = FastAPI(title="AdmitAssist")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

manager = ConnectionManager()

# Global shared workspace state
RAG_LLM = None
RAG_VECTORSTORE = None


class AuthPayload(BaseModel):
    username: str
    password: str


class MessagePayload(BaseModel):
    content: str


async def get_db() -> AsyncSession:
    async with SessionLocal() as session:
        yield session


async def broadcast_message(session: AsyncSession, msg: Message):
    username = None
    if msg.user_id:
        u = await session.get(User, msg.user_id)
        username = u.username if u else "unknown"

    await manager.broadcast({
        "type": "message",
        "message": {
            "id": msg.id,
            "username": username if not msg.is_bot else "AI Assistant",
            "content": msg.content,
            "is_bot": msg.is_bot,
            "created_at": str(msg.created_at),
        }
    })


async def post_system_message(session: AsyncSession, text: str):
    """Write a [System] prefixed message into chat and broadcast it."""
    msg = Message(user_id=None, content=f"[System] {text}", is_bot=False)
    session.add(msg)
    await session.commit()
    await session.refresh(msg)
    await manager.broadcast({
        "type": "message",
        "message": {
            "id": msg.id,
            "username": None,
            "content": msg.content,
            "is_bot": False,
            "created_at": str(msg.created_at),
        }
    })


async def rebuild_vectorstore():
    """Rebuild the global FAISS vectorstore from all documents currently in the DB."""
    global RAG_VECTORSTORE

    async with SessionLocal() as session:
        res = await session.execute(select(Document))
        docs = res.scalars().all()

    if not docs:
        RAG_VECTORSTORE = None
        return

    pdf_paths = [os.path.join(UPLOAD_DIR, doc.filename) for doc in docs]
    existing_paths = [p for p in pdf_paths if os.path.exists(p)]

    if not existing_paths:
        RAG_VECTORSTORE = None
        return

    RAG_VECTORSTORE, _ = await asyncio.to_thread(process_pdfs, existing_paths)


async def maybe_answer_with_llm(content: str):
    global RAG_LLM, RAG_VECTORSTORE

    stripped = content.strip()

    if not stripped.lower().startswith("@ai"):
        return

    user_query = stripped[3:].strip()

    if not user_query:
        reply_text = "Please add a question after @ai."
    elif RAG_VECTORSTORE is None:
        reply_text = "No application document is active yet. Please upload a PDF first, then ask @ai."
    else:
        try:
            if RAG_LLM is None:
                RAG_LLM = build_llm()

            result = await asyncio.to_thread(
                ask_question,
                RAG_LLM,
                RAG_VECTORSTORE,
                user_query,
            )
            reply_text = result["answer"]
        except Exception as e:
            reply_text = f"(RAG error) {e}"

    async with SessionLocal() as session:
        bot_msg = Message(user_id=None, content=reply_text, is_bot=True)
        session.add(bot_msg)
        await session.commit()
        await session.refresh(bot_msg)
        await broadcast_message(session, bot_msg)


@app.on_event("startup")
async def on_startup():
    global RAG_LLM
    await init_db()
    RAG_LLM = build_llm()
    # Rebuild vectorstore from any documents persisted before restart
    await rebuild_vectorstore()


@app.post("/api/signup")
async def signup(payload: AuthPayload, session: AsyncSession = Depends(get_db)):
    existing = await session.execute(select(User).where(User.username == payload.username))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=400, detail="Username already taken")

    u = User(username=payload.username, password_hash=get_password_hash(payload.password))
    session.add(u)
    await session.commit()

    token = create_access_token({"sub": u.username})
    return {"ok": True, "token": token}


@app.post("/api/login")
async def login(payload: AuthPayload, session: AsyncSession = Depends(get_db)):
    res = await session.execute(select(User).where(User.username == payload.username))
    u = res.scalar_one_or_none()

    if not u or not verify_password(payload.password, u.password_hash):
        raise HTTPException(status_code=401, detail="Invalid credentials")

    token = create_access_token({"sub": u.username})
    return {"ok": True, "token": token}


@app.get("/api/messages")
async def get_messages(
    limit: int = 100,
    username: str = Depends(get_current_user_token),
    session: AsyncSession = Depends(get_db),
):
    res = await session.execute(select(User).where(User.username == username))
    u = res.scalar_one_or_none()
    if not u:
        raise HTTPException(status_code=401, detail="Invalid user")

    # Exclude messages this user has locally hidden
    hidden_exists = (
        select(HiddenMessage)
        .where(HiddenMessage.message_id == Message.id)
        .where(HiddenMessage.user_id == u.id)
        .exists()
    )
    stmt = (
        select(Message)
        .where(~hidden_exists)
        .order_by(desc(Message.created_at))
        .limit(limit)
    )
    res = await session.execute(stmt)
    items = list(reversed(res.scalars().all()))

    out = []
    for m in items:
        msg_username = None
        if not m.is_bot and m.user_id:
            msg_user = await session.get(User, m.user_id)
            msg_username = msg_user.username if msg_user else "unknown"

        out.append({
            "id": m.id,
            "username": "AI Assistant" if m.is_bot else (msg_username or None),
            "content": m.content,
            "is_bot": m.is_bot,
            "created_at": str(m.created_at),
        })

    return {"messages": out}


@app.post("/api/upload")
async def upload_pdf(
    file: UploadFile = File(...),
    username: str = Depends(get_current_user_token),
    session: AsyncSession = Depends(get_db),
):
    if not file.filename:
        raise HTTPException(status_code=400, detail="No file uploaded.")

    if not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are supported.")

    safe_name = os.path.basename(file.filename)
    save_path = os.path.join(UPLOAD_DIR, safe_name)

    res = await session.execute(select(User).where(User.username == username))
    u = res.scalar_one_or_none()
    if not u:
        raise HTTPException(status_code=401, detail="Invalid user")

    try:
        content = await file.read()
        with open(save_path, "wb") as f:
            f.write(content)

        # Upsert: update existing record if same filename, otherwise insert
        existing = await session.execute(
            select(Document).where(Document.filename == safe_name)
        )
        doc = existing.scalar_one_or_none()
        if doc:
            doc.uploader_id = u.id
        else:
            doc = Document(filename=safe_name, uploader_id=u.id)
            session.add(doc)
        await session.commit()
        await session.refresh(doc)

        await rebuild_vectorstore()
        await post_system_message(session, f"{username} uploaded {safe_name}")

        return {
            "ok": True,
            "filename": safe_name,
            "message": f"Document '{safe_name}' uploaded and processed successfully.",
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to process PDF: {e}")


@app.get("/api/documents")
async def list_documents(
    username: str = Depends(get_current_user_token),
    session: AsyncSession = Depends(get_db),
):
    res = await session.execute(select(Document).order_by(Document.created_at))
    docs = res.scalars().all()

    out = []
    for doc in docs:
        uploader_name = None
        if doc.uploader_id:
            u = await session.get(User, doc.uploader_id)
            uploader_name = u.username if u else "unknown"
        out.append({
            "id": doc.id,
            "filename": doc.filename,
            "uploader": uploader_name,
            "created_at": str(doc.created_at),
        })

    return {"documents": out}


@app.delete("/api/documents/{doc_id}")
async def delete_document(
    doc_id: int,
    username: str = Depends(get_current_user_token),
    session: AsyncSession = Depends(get_db),
):
    doc = await session.get(Document, doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    filename = doc.filename
    try:
        os.remove(os.path.join(UPLOAD_DIR, filename))
    except FileNotFoundError:
        pass

    await session.delete(doc)
    await session.commit()

    await rebuild_vectorstore()
    await post_system_message(session, f"{username} removed {filename}")

    return {"ok": True, "deleted_id": doc_id, "filename": filename}


# --- Legacy endpoints (kept for compatibility) ---

@app.get("/api/upload/status")
async def upload_status(
    username: str = Depends(get_current_user_token),
    session: AsyncSession = Depends(get_db),
):
    res = await session.execute(select(Document).order_by(Document.created_at))
    docs = res.scalars().all()
    if not docs:
        return {"has_document": False, "filename": None}
    return {"has_document": True, "filename": docs[-1].filename}


@app.post("/api/document/clear")
async def clear_document(
    username: str = Depends(get_current_user_token),
    session: AsyncSession = Depends(get_db),
):
    # Legacy: removes the most recently uploaded document only.
    # Closest equivalent to old "remove current document" behavior.
    # When frontend fully migrates to DELETE /api/documents/{id}, this can be retired.
    res = await session.execute(
        select(Document).order_by(desc(Document.created_at)).limit(1)
    )
    doc = res.scalar_one_or_none()

    if not doc:
        return {"ok": True, "message": "No document to remove.", "deleted_file": None}

    filename = doc.filename
    try:
        os.remove(os.path.join(UPLOAD_DIR, filename))
    except FileNotFoundError:
        pass

    await session.delete(doc)
    await session.commit()

    await rebuild_vectorstore()

    return {"ok": True, "message": "Current document removed.", "deleted_file": filename}


@app.post("/api/messages")
async def post_message(
    payload: MessagePayload,
    username: str = Depends(get_current_user_token),
    session: AsyncSession = Depends(get_db),
):
    res = await session.execute(select(User).where(User.username == username))
    u = res.scalar_one_or_none()

    if not u:
        raise HTTPException(status_code=401, detail="Invalid user")

    m = Message(user_id=u.id, content=payload.content, is_bot=False)
    session.add(m)
    await session.commit()
    await session.refresh(m)

    await broadcast_message(session, m)

    asyncio.create_task(maybe_answer_with_llm(payload.content))

    return {"ok": True, "id": m.id}


@app.delete("/api/messages/{message_id}")
async def delete_message(
    message_id: int,
    username: str = Depends(get_current_user_token),
    session: AsyncSession = Depends(get_db),
):
    msg = await session.get(Message, message_id)
    if not msg:
        raise HTTPException(status_code=404, detail="Message not found")

    res = await session.execute(select(User).where(User.username == username))
    u = res.scalar_one_or_none()
    if not u:
        raise HTTPException(status_code=401, detail="Invalid user")

    # Local-hide: insert into hidden_messages (idempotent — ignore if already hidden)
    existing = await session.get(HiddenMessage, (u.id, message_id))
    if not existing:
        session.add(HiddenMessage(user_id=u.id, message_id=message_id))
        await session.commit()

    return {"ok": True, "hidden_id": message_id}


@app.post("/api/chat/clear")
async def clear_chat(
    username: str = Depends(get_current_user_token),
    session: AsyncSession = Depends(get_db),
):
    res = await session.execute(select(User).where(User.username == username))
    u = res.scalar_one_or_none()
    if not u:
        raise HTTPException(status_code=401, detail="Invalid user")

    # Local-hide all currently visible messages for this user (idempotent)
    hidden_exists = (
        select(HiddenMessage)
        .where(HiddenMessage.message_id == Message.id)
        .where(HiddenMessage.user_id == u.id)
        .exists()
    )
    visible_ids = (await session.execute(
        select(Message.id).where(~hidden_exists)
    )).scalars().all()

    for msg_id in visible_ids:
        session.add(HiddenMessage(user_id=u.id, message_id=msg_id))

    if visible_ids:
        await session.commit()

    return {"ok": True, "message": "Chat history cleared from your view."}


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await manager.connect(websocket)
    try:
        while True:
            data = await websocket.receive_text()
            await websocket.send_json({"type": "ack", "echo": data})
    except WebSocketDisconnect:
        manager.disconnect(websocket)


# Mount static frontend LAST
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="static")
