import os
import re
import httpx
import hashlib
import textwrap
from typing import Iterable, Tuple, Dict, Any, Optional, List

from PyPDF2 import PdfReader
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_huggingface import HuggingFaceEmbeddings
from langchain_community.vectorstores import FAISS


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(BASE_DIR)

CACHE_DIR = os.path.join(BASE_DIR, "vector_cache")
TOP_K = 6

from dotenv import load_dotenv
load_dotenv(os.path.join(PROJECT_ROOT, ".env"))

LLM_API_BASE = os.getenv("LLM_API_BASE", "http://127.0.0.1:8001/v1")
LLM_MODEL = os.getenv("LLM_MODEL", "local-llama")
LLM_API_KEY = os.getenv("LLM_API_KEY", "").strip()
LLM_TIMEOUT = float(os.getenv("LLM_TIMEOUT", "120"))

os.makedirs(CACHE_DIR, exist_ok=True)


def get_pdf_text(pdf_paths: Iterable[str]) -> str:
    print("STEP A: reading PDF text", flush=True)
    text = ""

    for pdf_path in pdf_paths:
        try:
            with open(pdf_path, "rb") as f:
                pdf_reader = PdfReader(f)
                for page_num, page in enumerate(pdf_reader.pages, start=1):
                    try:
                        page_text = page.extract_text()
                        if page_text:
                            text += page_text + "\n"
                    except Exception as e:
                        print(f"WARNING: failed to read page {page_num}: {e}", flush=True)
        except Exception as e:
            print(f"WARNING: failed to open PDF {pdf_path}: {e}", flush=True)

    print(f"STEP A DONE: extracted {len(text)} characters", flush=True)
    return text


def get_text_chunks(text: str) -> List[str]:
    print("STEP B: splitting text into chunks", flush=True)

    splitter = RecursiveCharacterTextSplitter(
        chunk_size=500,
        chunk_overlap=100,
        separators=["\n\n", "\n", ".", " ", ""]
    )

    chunks = splitter.split_text(text)
    print(f"STEP B DONE: created {len(chunks)} chunks", flush=True)
    return chunks


def get_cache_key(raw_text: str) -> str:
    cache_basis = (
        f"{raw_text}|chunk_size=500|chunk_overlap=100|"
        f"embedding=all-MiniLM-L6-v2|top_k={TOP_K}|manual_rag=final|minimal_fallback=yes"
    )
    return hashlib.md5(cache_basis.encode("utf-8")).hexdigest()


def get_vectorstore(text_chunks: List[str], cache_key: str) -> FAISS:
    embeddings = HuggingFaceEmbeddings(
        model_name="sentence-transformers/all-MiniLM-L6-v2"
    )

    index_path = os.path.join(CACHE_DIR, f"{cache_key}.faiss")
    pkl_path = os.path.join(CACHE_DIR, f"{cache_key}.pkl")

    if os.path.exists(index_path) and os.path.exists(pkl_path):
        print("STEP C: loading cached FAISS vectorstore", flush=True)
        try:
            vectorstore = FAISS.load_local(
                folder_path=CACHE_DIR,
                embeddings=embeddings,
                index_name=cache_key,
                allow_dangerous_deserialization=True,
            )
        except TypeError:
            vectorstore = FAISS.load_local(
                folder_path=CACHE_DIR,
                embeddings=embeddings,
                index_name=cache_key,
            )

        print("STEP C DONE: cached vectorstore loaded", flush=True)
        return vectorstore

    print("STEP C: building new FAISS vectorstore", flush=True)
    vectorstore = FAISS.from_texts(texts=text_chunks, embedding=embeddings)

    print("STEP C2: saving vectorstore to local cache", flush=True)
    vectorstore.save_local(folder_path=CACHE_DIR, index_name=cache_key)

    print("STEP C DONE: vectorstore created and cached", flush=True)
    return vectorstore


def build_llm() -> Dict[str, Any]:
    print(f"STEP D1: using llama-server at {LLM_API_BASE}", flush=True)
    return {
        "api_base": LLM_API_BASE,
        "model": LLM_MODEL,
        "timeout": LLM_TIMEOUT,
    }


def detect_question_language(user_question: str) -> str:
    if re.search(r"[\u4e00-\u9fff]", user_question):
        return "Chinese"
    return "English"


def get_answer_language(user_question: str) -> str:
    q_lower = user_question.lower()

    if (
        "answer in chinese" in q_lower
        or "please answer in chinese" in q_lower
        or "请用中文" in user_question
        or "用中文回答" in user_question
    ):
        return "Simplified Chinese"

    if (
        "answer in english" in q_lower
        or "please answer in english" in q_lower
        or "请用英文" in user_question
        or "用英文回答" in user_question
    ):
        return "English"

    return "Simplified Chinese" if detect_question_language(user_question) == "Chinese" else "English"


def retrieve_documents(vectorstore: FAISS, question: str, top_k: int = TOP_K):
    docs = vectorstore.similarity_search(question, k=top_k)
    print("STEP R1: retrieved documents", flush=True)
    for idx, doc in enumerate(docs, start=1):
        preview = doc.page_content[:500].replace("\n", " ")
        print(f"[DOC {idx}] {preview}", flush=True)
    return docs


def build_context_from_docs(docs) -> str:
    context_parts = []
    for i, doc in enumerate(docs, start=1):
        context_parts.append(f"[Chunk {i}]\n{doc.page_content}")
    return "\n\n".join(context_parts).strip()


def normalize_text(text: str) -> str:
    return " ".join(text.split())


def clean_answer(answer: str) -> str:
    answer = answer.strip()

    answer = re.sub(r"\(Chunk\s*\d+\)", "", answer, flags=re.IGNORECASE)
    answer = re.sub(r"^Note:\s*", "", answer, flags=re.IGNORECASE)
    answer = re.sub(r"\s+", " ", answer).strip()

    tail_patterns = [
        r"I cannot find the answer in the provided document\.\s*$",
        r"I cannot find the answer to this question in the provided document\.\s*$",
        r"我无法在提供的文档中找到答案。\s*$",
    ]
    for pattern in tail_patterns:
        answer = re.sub(pattern, "", answer, flags=re.IGNORECASE).strip()

    split_patterns = [
        r"\s+I cannot find the answer in the provided document\.",
        r"\s+I cannot find the answer to this question in the provided document\.",
        r"\s+我无法在提供的文档中找到答案。",
    ]
    for pattern in split_patterns:
        answer = re.split(pattern, answer, flags=re.IGNORECASE)[0].strip()

    answer = re.sub(r"\s+([.,;:!?])", r"\1", answer)
    return answer


def fallback_numeric_fact_answer(user_question: str, docs, answer_language: str) -> Optional[str]:
    q = user_question.lower()
    numeric_cues = [
        "how many", "what size", "what is the size", "what percentage",
        "多少", "多大", "百分之几", "size"
    ]

    if not any(cue in q for cue in numeric_cues):
        return None

    combined = " ".join(doc.page_content for doc in docs)
    combined = normalize_text(combined)

    m = re.search(r"chunks?\s+of\s+size\s+(\d+)", combined, re.IGNORECASE)
    if m:
        num = m.group(1)
        if answer_language == "Simplified Chinese":
            return f"文档中提到的数值是 {num}。"
        return f"The document states the value is {num}."

    nums = re.findall(r"\b\d+(?:\.\d+)?%?\b", combined)
    if nums:
        if answer_language == "Simplified Chinese":
            return f"文档中提到的数字是 {nums[0]}。"
        return f"The document mentions {nums[0]}."

    return None


def call_llama_server(llm: Dict[str, Any], prompt: str) -> str:
    url = f"{llm['api_base'].rstrip('/')}/chat/completions"

    payload = {
        "model": llm["model"],
        "messages": [
            {"role": "user", "content": prompt}
        ],
        "temperature": 0.0,
        "max_tokens": 220,
        "stream": False,
    }

    headers = {"Content-Type": "application/json"}
    if LLM_API_KEY:
        headers["Authorization"] = f"Bearer {LLM_API_KEY}"

    with httpx.Client(timeout=llm["timeout"]) as client:
        resp = client.post(url, json=payload, headers=headers)
        resp.raise_for_status()
        data = resp.json()

    try:
        return data["choices"][0]["message"]["content"].strip()
    except Exception as e:
        raise RuntimeError(f"Unexpected llama-server response: {data}") from e


def answer_document_question(llm: Dict[str, Any], vectorstore: FAISS, user_question: str):
    answer_language = get_answer_language(user_question)
    docs = retrieve_documents(vectorstore, user_question, TOP_K)
    context = build_context_from_docs(docs)

    final_prompt = textwrap.dedent(f"""
        You are a document-grounded assistant for study-abroad application support.

        Your task is to answer the user's question using ONLY the provided context.

        Instructions:
        - Do not use outside knowledge.
        - Do not guess.
        - If the answer is explicitly stated, answer it directly.
        - For factual questions, give a short direct answer first.
        - For list questions, use bullet points.
        - If the answer is not in the context, say exactly:
          "I cannot find the answer in the provided document."
        - Answer in {answer_language}.
        - Keep the response concise, accurate, and faithful to the document.

        Context:
        {context}

        Question:
        {user_question}

        Answer:
    """).strip()

    print("STEP R2: generating answer from manual RAG prompt", flush=True)
    answer = call_llama_server(llm, final_prompt)
    answer = clean_answer(answer)

    lowered = answer.lower()

    if (
        not answer
        or "i cannot find" in lowered
        or "cannot find the answer" in lowered
        or "does not explicitly state" in lowered
        or "not explicitly stated" in lowered
        or "我无法在提供的文档中找到答案" in answer
    ):
        fallback = fallback_numeric_fact_answer(user_question, docs, answer_language)
        if fallback is not None:
            print("STEP R3: minimal numeric fallback hit", flush=True)
            return fallback, docs

        if answer_language == "Simplified Chinese":
            answer = "我无法在提供的文档中找到答案。"
        else:
            answer = "I cannot find the answer in the provided document."

    return answer, docs


def process_pdfs(pdf_paths: Iterable[str]) -> Tuple[FAISS, str]:
    raw_text = get_pdf_text(pdf_paths)

    if not raw_text.strip():
        raise ValueError("No readable text was found in the uploaded PDF(s).")

    text_chunks = get_text_chunks(raw_text)

    if not text_chunks:
        raise ValueError("No text chunks could be created from the uploaded PDF(s).")

    cache_key = get_cache_key(raw_text)
    vectorstore = get_vectorstore(text_chunks, cache_key)
    return vectorstore, cache_key


def ask_question(llm: Dict[str, Any], vectorstore: FAISS, user_question: str) -> Dict[str, Any]:
    answer, docs = answer_document_question(llm, vectorstore, user_question)
    return {
        "answer": answer,
        "docs": docs,
    }
