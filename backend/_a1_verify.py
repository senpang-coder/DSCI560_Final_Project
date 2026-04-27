import asyncio
import hashlib
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

import httpx
from sqlalchemy import create_engine, inspect, select, text

BASE_DIR = Path(__file__).resolve().parent
TEST_DB_PATH = BASE_DIR / "a1_verify.sqlite3"
TEST_UPLOAD_DIR = BASE_DIR / "uploads_a1_verify"

os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{TEST_DB_PATH.as_posix()}"
os.environ["JWT_SECRET"] = "admitassist-a1-verify"
os.environ["AUTO_MIGRATE_DOCS"] = "1"

if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

import app as app_module  # noqa: E402
import db as db_module  # noqa: E402
import web_assist as web_assist_module  # noqa: E402
from auth import create_access_token, get_password_hash  # noqa: E402
from db import Document, DocumentVersion, Message, OfficialSource, User, Workspace, WorkspaceMember, WorkspaceTask  # noqa: E402


def _assert(condition: bool, message: str):
    if not condition:
        raise AssertionError(message)


def _make_fake_pdf(text: str) -> bytes:
    return f"%PDF-FAKE\n{text}".encode("utf-8")


def _fake_extract_pdf_text_from_bytes(content: bytes, limit: int = 5000) -> str:
    try:
        return content.decode("utf-8", errors="ignore")[:limit]
    except Exception:
        return ""


async def _fake_chat_completion(messages, temperature: float = 0.0, max_tokens: int = 180) -> str:
    system_text = ""
    user_text = ""
    for item in messages:
        if item.get("role") == "system":
            system_text = item.get("content", "")
        if item.get("role") == "user":
            user_text = item.get("content", "")
            break

    if "Return JSON only in this shape" in system_text and "Recent workspace chat messages" in user_text:
        return json.dumps(
            {
                "tasks": [
                    {
                        "title": "Draft statement of purpose v2",
                        "description": "Revise the SOP based on the team's discussion.",
                        "assignee_name": "alice",
                        "due_text": "Jan 15, 2027",
                    },
                    {
                        "title": "Request recommendation letter",
                        "description": "Reach out to the advisor for a recommendation letter.",
                        "assignee_name": "",
                        "due_text": "",
                    },
                ]
            }
        )

    if "Action Items, Blockers, and Key Deadlines" in system_text:
        return (
            "Action Items\n"
            "- Draft statement of purpose v2 (owner: alice, due: Jan 15, 2027)\n"
            "- Request recommendation letter (owner: TBD, due: TBD)\n\n"
            "Blockers\n"
            "- None\n\n"
            "Key Deadlines\n"
            "- Application deadline: Jan 15, 2027"
        )

    if "Recent group chat messages (chronological)" in user_text:
        return (
            "What Was Discussed\n"
            "- The team discussed upcoming application materials.\n\n"
            "Decisions & Agreements\n"
            "- Alice will revise the SOP.\n\n"
            "Open Items\n"
            "- Confirm who will request the recommendation letter."
        )

    if "Return JSON only with keys \"status\", \"answer\", and \"used_sources\"" in system_text:
        return json.dumps(
            {
                "status": "supported",
                "answer": "The application deadline is Jan 15, 2027.",
                "used_sources": [1],
            }
        )

    for item in messages:
        if item.get("role") == "user":
            user_text = item.get("content", "")
            break

    if "Resume / CV" in user_text or "canonical_type=1.0" in user_text or "canonical_type=0.5" in user_text:
        explanation = (
            "Both appear to be resume-style documents describing the applicant's education "
            "and experience."
        )
        confidence = "high"
    else:
        explanation = "The files share overlapping opening sections and likely serve the same document purpose."
        confidence = "medium"

    return json.dumps({"confidence": confidence, "explanation": explanation})


async def _fake_search_and_fetch_web_sources(user_query: str, official_sources: list[dict] | None = None):
    normalized = web_assist_module._normalize_user_query(user_query)
    _assert("deadline" in normalized.lower(), f"Expected deadline query, got {user_query!r}")
    _assert("2027" in normalized, f"Expected year normalization in query, got {normalized!r}")
    _assert(
        "applied data science" in normalized.lower(),
        f"Expected acronym expansion in query, got {normalized!r}",
    )
    base_url = (
        official_sources[0]["url"]
        if official_sources
        else "https://viterbigradadmission.usc.edu/programs/masters/msprograms/applied-data-science/"
    )
    title = (
        official_sources[0].get("title")
        if official_sources
        else "USC Applied Data Science Admissions"
    )
    return [
        {
            "title": title or "USC Graduate Admission",
            "url": base_url,
            "snippet": "Application deadline: Jan 15, 2027.",
            "content": "The USC Applied Data Science application deadline is Jan 15, 2027.",
            "source": "official_source" if official_sources else "search",
            "role": (official_sources[0].get("role") if official_sources else "program") or "program",
            "score": 220.0,
        }
    ]


async def _prepare_environment():
    if TEST_DB_PATH.exists():
        TEST_DB_PATH.unlink()
    shutil.rmtree(TEST_UPLOAD_DIR, ignore_errors=True)
    TEST_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

    app_module.UPLOAD_DIR = str(TEST_UPLOAD_DIR)
    app_module._PDF_SIMILARITY_CACHE.clear()
    app_module.RAG_VECTORSTORES = {}
    app_module._extract_pdf_text_from_bytes = _fake_extract_pdf_text_from_bytes
    app_module.chat_completion = _fake_chat_completion
    app_module.search_and_fetch_web_sources = _fake_search_and_fetch_web_sources

    await db_module.init_db()


async def _dispose_environment():
    await db_module.engine.dispose()


async def _seed_workspace(username: str, workspace_name: str):
    async with db_module.SessionLocal() as session:
        user = User(username=username, password_hash=get_password_hash("pw"))
        session.add(user)
        await session.flush()

        workspace = Workspace(name=workspace_name, created_by_user_id=user.id)
        session.add(workspace)
        await session.flush()

        session.add(WorkspaceMember(workspace_id=workspace.id, user_id=user.id))
        await session.commit()
        return user.id, workspace.id


async def _insert_message(
    workspace_id: int,
    user_id: int | None,
    content: str,
    *,
    is_bot: bool = False,
):
    async with db_module.SessionLocal() as session:
        message = Message(
            workspace_id=workspace_id,
            user_id=user_id,
            content=content,
            is_bot=is_bot,
        )
        session.add(message)
        await session.commit()
        await session.refresh(message)
        return message


def _auth_headers(username: str):
    token = create_access_token({"sub": username})
    return {"Authorization": f"Bearer {token}"}


async def _upload(
    client: httpx.AsyncClient,
    workspace_id: int,
    username: str,
    filename: str,
    text: str,
    category: str | None = None,
    **extra_form,
):
    data = {}
    if category is not None:
        data["category"] = category
    for key, value in extra_form.items():
        if value is not None:
            data[key] = str(value)

    response = await client.post(
        f"/api/workspaces/{workspace_id}/upload",
        headers=_auth_headers(username),
        data=data,
        files={"file": (filename, _make_fake_pdf(text), "application/pdf")},
    )
    return response


async def _get_document(workspace_id: int, filename: str, category: str | None = None):
    async with db_module.SessionLocal() as session:
        stmt = select(Document).where(
            Document.workspace_id == workspace_id,
            Document.filename == filename,
        )
        if category is not None:
            stmt = stmt.where(Document.category == category)
        result = await session.execute(stmt)
        return result.scalar_one()


async def _get_versions(doc_id: int):
    async with db_module.SessionLocal() as session:
        result = await session.execute(
            select(DocumentVersion)
            .where(DocumentVersion.document_id == doc_id)
            .order_by(DocumentVersion.version_number)
        )
        return result.scalars().all()


async def _get_documents(workspace_id: int, filename: str):
    async with db_module.SessionLocal() as session:
        result = await session.execute(
            select(Document).where(
                Document.workspace_id == workspace_id,
                Document.filename == filename,
            )
        )
        return result.scalars().all()


async def _get_document_unique_like_definitions():
    async with db_module.engine.begin() as conn:
        def _collect(sync_conn):
            inspector = inspect(sync_conn)
            definitions = []
            for constraint in inspector.get_unique_constraints("documents"):
                definitions.append(
                    (
                        constraint.get("name"),
                        tuple(constraint.get("column_names") or []),
                    )
                )
            for index in inspector.get_indexes("documents"):
                if index.get("unique"):
                    definitions.append(
                        (
                            index.get("name"),
                            tuple(index.get("column_names") or []),
                        )
                    )
            return definitions

        return await conn.run_sync(_collect)


def _verify_legacy_uniqueness_migration():
    with tempfile.TemporaryDirectory() as temp_dir:
        db_path = Path(temp_dir) / "legacy_uniqueness.sqlite3"
        engine = create_engine(f"sqlite:///{db_path.as_posix()}")
        try:
            with engine.begin() as conn:
                conn.execute(
                    text(
                        "CREATE TABLE documents ("
                        "id INTEGER PRIMARY KEY, "
                        "workspace_id INTEGER NULL, "
                        "category VARCHAR(50) NOT NULL DEFAULT 'uncategorized', "
                        "filename VARCHAR(255) NOT NULL"
                        ")"
                    )
                )
                conn.execute(
                    text(
                        "CREATE UNIQUE INDEX uq_documents_workspace_filename "
                        "ON documents (workspace_id, filename)"
                    )
                )
                db_module._ensure_document_uniqueness_schema(conn)

                inspector = inspect(conn)
                unique_defs = []
                for constraint in inspector.get_unique_constraints("documents"):
                    unique_defs.append(tuple(constraint.get("column_names") or []))
                for index in inspector.get_indexes("documents"):
                    if index.get("unique"):
                        unique_defs.append(tuple(index.get("column_names") or []))

                _assert(
                    ("workspace_id", "category", "filename") in unique_defs,
                    f"Schema repair should add category-aware uniqueness, found {unique_defs}",
                )
                _assert(
                    ("workspace_id", "filename") not in unique_defs,
                    f"Schema repair should drop the old uniqueness scope, found {unique_defs}",
                )
        finally:
            engine.dispose()


async def main():
    await _prepare_environment()
    transport = httpx.ASGITransport(app=app_module.app)

    try:
        await _seed_workspace("alice", "alice-case")
        await _seed_workspace("bob", "bob-case")
        await _seed_workspace("carol", "carol-case")
        await _seed_workspace("dave", "dave-case")
        await _seed_workspace("erin", "erin-case")

        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            alice_workspace = 1
            bob_workspace = 2
            carol_workspace = 3
            dave_workspace = 4
            erin_workspace = 5

            print("[1/11] category required")
            res = await _upload(
                client,
                alice_workspace,
                "alice",
                "CV.pdf",
                "Resume of Alice. Education, work experience, and projects.",
            )
            _assert(res.status_code == 400, f"Expected 400 when category is missing, got {res.status_code}")
            _assert(
                res.json()["detail"] == "Category is required before upload.",
                f"Unexpected detail: {res.text}",
            )

            print("[2/11] latest duplicate stays duplicate_of_latest")
            res = await _upload(
                client,
                alice_workspace,
                "alice",
                "CV.pdf",
                "Resume of Alice. Education, work experience, and projects.",
                category="application_doc",
            )
            first = res.json()
            _assert(res.status_code == 200 and first["created_new_document"], f"Initial upload failed: {res.text}")
            doc = await _get_document(alice_workspace, "CV.pdf")
            _assert(doc.category == "application_doc", f"Expected application_doc, got {doc.category}")

            res = await _upload(
                client,
                alice_workspace,
                "alice",
                "CV.pdf",
                "Resume of Alice. Education, work experience, and projects.",
                category="application_doc",
            )
            duplicate = res.json()
            _assert(res.status_code == 200 and duplicate["duplicate_of_latest"], f"Expected duplicate_of_latest: {res.text}")
            versions = await _get_versions(doc.id)
            _assert(len(versions) == 1, f"Duplicate upload should not create v2, found {len(versions)} versions")

            print("[3/11] same-name historical duplicate restores without creating v3")
            res = await _upload(
                client,
                alice_workspace,
                "alice",
                "CV.pdf",
                "Resume of Alice. Education, work experience, projects, and updated leadership impact.",
                category="application_doc",
            )
            second_version = res.json()
            _assert(second_version["version_number"] == 2, f"Expected v2, got {res.text}")

            res = await _upload(
                client,
                alice_workspace,
                "alice",
                "CV.pdf",
                "Resume of Alice. Education, work experience, and projects.",
                category="application_doc",
            )
            historical = res.json()
            _assert(historical["requires_confirmation"], f"Expected confirmation for historical match: {res.text}")
            _assert(historical["reason"] == "historical_hash_match", f"Wrong reason: {res.text}")
            _assert(historical["matched_version_number"] == 1, f"Expected historical v1: {res.text}")
            _assert(historical["latest_version_number"] == 2, f"Expected latest v2: {res.text}")
            _assert(historical["preferred_action"] == "restore_as_latest", f"Preferred action missing: {res.text}")

            res = await _upload(
                client,
                alice_workspace,
                "alice",
                "CV.pdf",
                "Resume of Alice. Education, work experience, and projects.",
                category="application_doc",
                confirm_action="restore_as_latest",
                confirm_token=historical["confirm_token"],
            )
            restored = res.json()
            _assert(restored["restored_as_latest"], f"Expected restore_as_latest response: {res.text}")
            _assert(restored["restored_to_version_number"] == 1, f"Expected restore to v1: {res.text}")
            versions = await _get_versions(doc.id)
            _assert(len(versions) == 2, f"Restore should not create v3, found {len(versions)} versions")

            doc = await _get_document(alice_workspace, "CV.pdf")
            latest_version = next(version for version in versions if version.id == doc.latest_version_id)
            _assert(latest_version.version_number == 1, "latest_version_id should point back to v1")

            version_list = await client.get(
                f"/api/workspaces/{alice_workspace}/documents/{doc.id}/versions",
                headers=_auth_headers("alice"),
            )
            version_payload = version_list.json()["versions"]
            latest_flags = {item["version_number"]: item["is_latest"] for item in version_payload}
            _assert(latest_flags[1] is True and latest_flags[2] is False, "Version list should mark v1 as latest after restore")

            print("[4/11] different filename can prompt same-logical-document merge")
            resume_v1 = "Resume of Bob. Education Carnegie Mellon. Work experience in analytics. Skills Python SQL."
            cv_new = "Curriculum Vitae for Bob. Education Carnegie Mellon. Work experience in analytics. Skills Python SQL. Research publications and mentoring."

            res = await _upload(
                client,
                bob_workspace,
                "bob",
                "Resume.pdf",
                resume_v1,
                category="application_doc",
            )
            created_resume = res.json()
            _assert(created_resume["created_new_document"], f"Resume create failed: {res.text}")
            resume_doc = await _get_document(bob_workspace, "Resume.pdf")

            res = await _upload(
                client,
                bob_workspace,
                "bob",
                "CV.pdf",
                cv_new,
                category="application_doc",
            )
            similar = res.json()
            _assert(similar["requires_confirmation"], f"Expected similar-doc confirmation: {res.text}")
            _assert(similar["reason"] == "similar_doc_candidate", f"Wrong confirmation reason: {res.text}")
            _assert(similar["candidates"], f"Expected at least one candidate: {res.text}")
            first_candidate = similar["candidates"][0]
            _assert(first_candidate["doc_id"] == resume_doc.id, f"Expected Resume as target: {res.text}")
            _assert(first_candidate["confidence"] in {"high", "medium"}, f"Expected AI confidence: {res.text}")

            res = await _upload(
                client,
                bob_workspace,
                "bob",
                "CV.pdf",
                cv_new,
                category="application_doc",
                confirm_action="merge_into_existing",
                confirm_token=similar["confirm_token"],
                merge_into_doc_id=resume_doc.id,
            )
            merged = res.json()
            _assert(merged.get("merged_into") == resume_doc.id, f"Expected merge into Resume: {res.text}")
            _assert(merged["version_number"] == 2, f"Expected Resume v2 after merge: {res.text}")

            print("[5/11] merged upload still checks historical versions instead of blind v3")
            res = await _upload(
                client,
                bob_workspace,
                "bob",
                "CV.pdf",
                resume_v1,
                category="application_doc",
            )
            candidate_again = res.json()
            _assert(candidate_again["reason"] == "similar_doc_candidate", f"Expected similar prompt again: {res.text}")

            res = await _upload(
                client,
                bob_workspace,
                "bob",
                "CV.pdf",
                resume_v1,
                category="application_doc",
                confirm_action="merge_into_existing",
                confirm_token=candidate_again["confirm_token"],
                merge_into_doc_id=resume_doc.id,
            )
            historical_after_merge = res.json()
            _assert(
                historical_after_merge["reason"] == "historical_hash_match",
                f"Expected historical match after merge target chosen: {res.text}",
            )
            _assert(
                historical_after_merge["matched_version_number"] == 1
                and historical_after_merge["latest_version_number"] == 2,
                f"Historical match payload incorrect: {res.text}",
            )

            res = await _upload(
                client,
                bob_workspace,
                "bob",
                "CV.pdf",
                resume_v1,
                category="application_doc",
                confirm_action="restore_as_latest",
                confirm_token=historical_after_merge["confirm_token"],
            )
            restored_merge = res.json()
            _assert(restored_merge["restored_as_latest"], f"Expected restore response: {res.text}")

            resume_versions = await _get_versions(resume_doc.id)
            _assert(len(resume_versions) == 2, f"Restore-after-merge should still have only 2 versions, got {len(resume_versions)}")
            resume_doc = await _get_document(bob_workspace, "Resume.pdf")
            restored_latest = next(version for version in resume_versions if version.id == resume_doc.latest_version_id)
            _assert(restored_latest.version_number == 1, "Resume latest_version_id should point back to v1")

            print("[6/11] confirmation retries preserve category and UI keeps Cancel without Skip upload")
            bob_docs = await client.get(
                f"/api/workspaces/{bob_workspace}/documents",
                headers=_auth_headers("bob"),
            )
            docs_payload = bob_docs.json()["documents"]
            resume_payload = next(item for item in docs_payload if item["id"] == resume_doc.id)
            _assert(
                resume_payload["category"] == "application_doc",
                f"Category should remain application_doc after merge/restore flow: {bob_docs.text}",
            )
            app_js_source = (BASE_DIR.parent / "frontend" / "app.js").read_text(encoding="utf-8")
            _assert("Skip upload" not in app_js_source, "Frontend should not render a Skip upload button anymore")
            _assert("resetPendingUploadState();" in app_js_source, "Cancel flow should continue clearing pending upload state")
            _assert(
                "This is the only remaining version. Use × to delete the whole document." in app_js_source,
                "Frontend should show a clear hint when the history delete action is blocked",
            )
            _assert(
                "deleteBtn.disabled = true;" in app_js_source,
                "History delete button should be disabled for the only remaining version",
            )

            print("[7/11] cross-category identical uploads create separate logical documents")
            checklist_text = "Application checklist with deadlines, required materials, and submission notes."
            res = await _upload(
                client,
                alice_workspace,
                "alice",
                "Checklist.pdf",
                checklist_text,
                category="application_doc",
            )
            _assert(res.json()["created_new_document"], f"Applicant checklist upload failed: {res.text}")
            applicant_checklist = await _get_document(
                alice_workspace,
                "Checklist.pdf",
                "application_doc",
            )

            res = await _upload(
                client,
                alice_workspace,
                "alice",
                "Checklist.pdf",
                checklist_text,
                category="reference_doc",
            )
            reference_upload = res.json()
            _assert(
                reference_upload["created_new_document"] and not reference_upload["duplicate_of_latest"],
                f"Cross-category upload should create a new logical document: {res.text}",
            )
            reference_checklist = await _get_document(
                alice_workspace,
                "Checklist.pdf",
                "reference_doc",
            )
            _assert(
                applicant_checklist.id != reference_checklist.id,
                "Cross-category uploads should not collapse into one logical document",
            )
            checklist_docs = await _get_documents(alice_workspace, "Checklist.pdf")
            _assert(len(checklist_docs) == 2, f"Expected two Checklist documents across categories, found {len(checklist_docs)}")
            document_unique_defs = await _get_document_unique_like_definitions()
            _assert(
                any(
                    columns == ("workspace_id", "category", "filename")
                    for _, columns in document_unique_defs
                ),
                f"Documents uniqueness should include category, found {document_unique_defs}",
            )
            _assert(
                not any(
                    columns == ("workspace_id", "filename")
                    for _, columns in document_unique_defs
                ),
                f"Old documents uniqueness scope should be gone, found {document_unique_defs}",
            )
            _verify_legacy_uniqueness_migration()

            res = await _upload(
                client,
                alice_workspace,
                "alice",
                "Checklist.pdf",
                checklist_text,
                category="reference_doc",
            )
            _assert(
                res.json()["duplicate_of_latest"],
                f"Same-category duplicate detection should still work inside reference_doc: {res.text}",
            )

            print("[8/11] deleting a middle version renumbers later versions and preserves downloads")
            for text in [
                "Essay draft A with introduction and goals.",
                "Essay draft B with stronger examples.",
                "Essay draft C with refined conclusion.",
                "Essay draft D with final polish.",
            ]:
                res = await _upload(
                    client,
                    carol_workspace,
                    "carol",
                    "Essay.pdf",
                    text,
                    category="application_doc",
                )
                _assert(res.status_code == 200, f"Essay version upload failed: {res.text}")

            essay_doc = await _get_document(carol_workspace, "Essay.pdf", "application_doc")
            essay_versions = await _get_versions(essay_doc.id)
            _assert(
                [version.version_number for version in essay_versions] == [1, 2, 3, 4],
                f"Expected Essay history [1,2,3,4], got {[version.version_number for version in essay_versions]}",
            )
            essay_v2 = next(version for version in essay_versions if version.version_number == 2)

            res = await client.delete(
                f"/api/workspaces/{carol_workspace}/documents/{essay_doc.id}/versions/{essay_v2.id}",
                headers=_auth_headers("carol"),
            )
            middle_delete = res.json()
            _assert(res.status_code == 200, f"Middle version delete failed: {res.text}")
            _assert(middle_delete["renumbered"] is True, f"Expected renumbering after middle delete: {res.text}")

            essay_doc = await _get_document(carol_workspace, "Essay.pdf", "application_doc")
            essay_versions = await _get_versions(essay_doc.id)
            _assert(
                [version.version_number for version in essay_versions] == [1, 2, 3],
                f"Expected Essay history [1,2,3] after delete, got {[version.version_number for version in essay_versions]}",
            )
            essay_latest = next(version for version in essay_versions if version.id == essay_doc.latest_version_id)
            _assert(essay_latest.version_number == 3, "Latest should stay on the former v4 after renumbering")

            essay_version_list = await client.get(
                f"/api/workspaces/{carol_workspace}/documents/{essay_doc.id}/versions",
                headers=_auth_headers("carol"),
            )
            essay_payload = essay_version_list.json()["versions"]
            essay_flags = {item["version_number"]: item["is_latest"] for item in essay_payload}
            _assert(essay_flags[3] is True, "Renumbered latest version should still be marked as current latest")
            for version in essay_versions:
                download = await client.get(
                    f"/api/workspaces/{carol_workspace}/documents/{essay_doc.id}/versions/{version.id}/download",
                    headers=_auth_headers("carol"),
                )
                _assert(download.status_code == 200, f"Download failed after renumbering for version id={version.id}")

            print("[9/11] deleting the latest version updates latest marker and invalidates RAG cache")
            for text in [
                "Resume delete-latest draft A.",
                "Resume delete-latest draft B.",
                "Resume delete-latest draft C.",
            ]:
                res = await _upload(
                    client,
                    dave_workspace,
                    "dave",
                    "LatestDelete.pdf",
                    text,
                    category="application_doc",
                )
                _assert(res.status_code == 200, f"LatestDelete upload failed: {res.text}")

            latest_delete_doc = await _get_document(dave_workspace, "LatestDelete.pdf", "application_doc")
            latest_delete_versions = await _get_versions(latest_delete_doc.id)
            latest_version = next(version for version in latest_delete_versions if version.version_number == 3)
            app_module.RAG_VECTORSTORES[dave_workspace] = object()

            res = await client.delete(
                f"/api/workspaces/{dave_workspace}/documents/{latest_delete_doc.id}/versions/{latest_version.id}",
                headers=_auth_headers("dave"),
            )
            latest_delete_payload = res.json()
            _assert(res.status_code == 200, f"Latest version delete failed: {res.text}")
            _assert(
                dave_workspace not in app_module.RAG_VECTORSTORES,
                "Deleting a latest version should invalidate the workspace RAG cache",
            )
            _assert(
                latest_delete_payload["latest_version_number"] == 2,
                f"Expected latest version number 2 after deleting v3: {res.text}",
            )

            latest_delete_doc = await _get_document(dave_workspace, "LatestDelete.pdf", "application_doc")
            latest_delete_versions = await _get_versions(latest_delete_doc.id)
            _assert(
                [version.version_number for version in latest_delete_versions] == [1, 2],
                f"Expected [1,2] after deleting latest, got {[version.version_number for version in latest_delete_versions]}",
            )
            current_latest = next(
                version for version in latest_delete_versions if version.id == latest_delete_doc.latest_version_id
            )
            _assert(current_latest.version_number == 2, "Deleting latest should promote the next-highest remaining version")

            latest_delete_list = await client.get(
                f"/api/workspaces/{dave_workspace}/documents/{latest_delete_doc.id}/versions",
                headers=_auth_headers("dave"),
            )
            latest_delete_flags = {
                item["version_number"]: item["is_latest"]
                for item in latest_delete_list.json()["versions"]
            }
            _assert(
                latest_delete_flags[2] is True and latest_delete_flags[1] is False,
                "Version list should mark v2 as latest after deleting v3",
            )

            print("[10/11] deleting the oldest version renumbers from the front")
            for text in [
                "Oldest delete draft A.",
                "Oldest delete draft B.",
                "Oldest delete draft C.",
            ]:
                res = await _upload(
                    client,
                    erin_workspace,
                    "erin",
                    "OldestDelete.pdf",
                    text,
                    category="application_doc",
                )
                _assert(res.status_code == 200, f"OldestDelete upload failed: {res.text}")

            oldest_delete_doc = await _get_document(erin_workspace, "OldestDelete.pdf", "application_doc")
            oldest_delete_versions = await _get_versions(oldest_delete_doc.id)
            oldest_version = next(version for version in oldest_delete_versions if version.version_number == 1)

            res = await client.delete(
                f"/api/workspaces/{erin_workspace}/documents/{oldest_delete_doc.id}/versions/{oldest_version.id}",
                headers=_auth_headers("erin"),
            )
            oldest_delete_payload = res.json()
            _assert(res.status_code == 200, f"Oldest version delete failed: {res.text}")
            _assert(oldest_delete_payload["renumbered"] is True, f"Expected renumbering after deleting v1: {res.text}")

            oldest_delete_doc = await _get_document(erin_workspace, "OldestDelete.pdf", "application_doc")
            oldest_delete_versions = await _get_versions(oldest_delete_doc.id)
            _assert(
                [version.version_number for version in oldest_delete_versions] == [1, 2],
                f"Expected [1,2] after deleting oldest, got {[version.version_number for version in oldest_delete_versions]}",
            )
            oldest_latest = next(
                version for version in oldest_delete_versions if version.id == oldest_delete_doc.latest_version_id
            )
            _assert(oldest_latest.version_number == 2, "Former v3 should become v2 and stay latest after deleting v1")
            for version in oldest_delete_versions:
                download = await client.get(
                    f"/api/workspaces/{erin_workspace}/documents/{oldest_delete_doc.id}/versions/{version.id}/download",
                    headers=_auth_headers("erin"),
                )
                _assert(download.status_code == 200, f"Download failed after deleting oldest version for id={version.id}")

            print("[11/11] only remaining history version is blocked in UI and backend")
            remaining_delete_target = next(
                version for version in oldest_delete_versions if version.version_number == 1
            )
            res = await client.delete(
                f"/api/workspaces/{erin_workspace}/documents/{oldest_delete_doc.id}/versions/{remaining_delete_target.id}",
                headers=_auth_headers("erin"),
            )
            _assert(res.status_code == 200, f"Expected deleting one of two versions to work: {res.text}")

            oldest_delete_doc = await _get_document(erin_workspace, "OldestDelete.pdf", "application_doc")
            oldest_delete_versions = await _get_versions(oldest_delete_doc.id)
            _assert(
                len(oldest_delete_versions) == 1 and oldest_delete_versions[0].version_number == 1,
                f"Expected exactly one remaining version after deleting from two versions, got {[version.version_number for version in oldest_delete_versions]}",
            )

            final_version = oldest_delete_versions[0]
            rejected = await client.delete(
                f"/api/workspaces/{erin_workspace}/documents/{oldest_delete_doc.id}/versions/{final_version.id}",
                headers=_auth_headers("erin"),
            )
            _assert(rejected.status_code == 400, f"Only-version delete should be rejected, got {rejected.status_code}")
            rejected_payload = rejected.json()
            _assert(
                "only remaining version" in rejected_payload["detail"].lower(),
                f"Unexpected rejection detail: {rejected.text}",
            )

            oldest_delete_doc = await _get_document(erin_workspace, "OldestDelete.pdf", "application_doc")
            oldest_delete_versions = await _get_versions(oldest_delete_doc.id)
            _assert(
                len(oldest_delete_versions) == 1 and oldest_delete_doc.latest_version_id == oldest_delete_versions[0].id,
                "Backend rejection should leave the single remaining version and document intact",
            )

            print("[12/13] draft tasks can be generated from the latest AI next-steps message")
            next_steps_message = await _insert_message(
                alice_workspace,
                None,
                (
                    "Action Items\n"
                    "- Draft statement of purpose v2 (owner: alice, due: Jan 15, 2027)\n"
                    "- Request recommendation letter (owner: TBD, due: TBD)\n\n"
                    "Blockers\n"
                    "- None\n\n"
                    "Key Deadlines\n"
                    "- Application deadline: Jan 15, 2027"
                ),
                is_bot=True,
            )
            draft_res = await client.post(
                f"/api/workspaces/{alice_workspace}/tasks/generate",
                headers=_auth_headers("alice"),
            )
            _assert(draft_res.status_code == 200, f"Task generate failed: {draft_res.text}")
            draft_payload = draft_res.json()
            _assert(
                draft_payload["source"] == "next_steps_message",
                f"Expected next_steps_message source, got {draft_payload}",
            )
            _assert(
                draft_payload["source_message_id"] == next_steps_message.id,
                f"Expected source_message_id={next_steps_message.id}, got {draft_payload}",
            )
            _assert(len(draft_payload["tasks"]) == 2, f"Expected 2 task drafts, got {draft_payload}")
            _assert(
                draft_payload["tasks"][0]["title"] == "Draft statement of purpose v2",
                f"Unexpected draft title payload: {draft_payload}",
            )

            bulk_res = await client.post(
                f"/api/workspaces/{alice_workspace}/tasks/bulk",
                headers=_auth_headers("alice"),
                json={"tasks": [draft_payload["tasks"][0]]},
            )
            _assert(bulk_res.status_code == 200, f"Task bulk create failed: {bulk_res.text}")
            bulk_payload = bulk_res.json()
            _assert(bulk_payload["created"] == 1, f"Expected one task created, got {bulk_payload}")

            list_res = await client.get(
                f"/api/workspaces/{alice_workspace}/tasks",
                headers=_auth_headers("alice"),
            )
            _assert(list_res.status_code == 200, f"Task list failed: {list_res.text}")
            task_rows = list_res.json()["tasks"]
            _assert(len(task_rows) == 1, f"Expected one saved task, got {task_rows}")
            _assert(
                task_rows[0]["source_message_id"] == next_steps_message.id,
                f"Saved task should keep source_message_id, got {task_rows[0]}",
            )

            edit_res = await client.patch(
                f"/api/workspaces/{alice_workspace}/tasks/{task_rows[0]['id']}",
                headers=_auth_headers("alice"),
                json={
                    "title": "Draft SOP v3",
                    "description": "Incorporate the most recent advisor feedback.",
                    "due_text": "2027-01-20",
                    "assignee_name": "alice",
                },
            )
            _assert(edit_res.status_code == 200, f"Task detail edit failed: {edit_res.text}")
            edited_task = edit_res.json()["task"]
            _assert(edited_task["title"] == "Draft SOP v3", f"Unexpected edited task title: {edited_task}")
            _assert(
                edited_task["description"] == "Incorporate the most recent advisor feedback.",
                f"Unexpected edited task description: {edited_task}",
            )
            _assert(edited_task["due_text"] == "2027-01-20", f"Unexpected edited due_text: {edited_task}")
            _assert(edited_task["assignee_name"] == "alice", f"Unexpected edited assignee: {edited_task}")

            patch_res = await client.patch(
                f"/api/workspaces/{alice_workspace}/tasks/{task_rows[0]['id']}",
                headers=_auth_headers("alice"),
                json={"status": "done"},
            )
            _assert(patch_res.status_code == 200, f"Task status update failed: {patch_res.text}")
            _assert(
                patch_res.json()["task"]["status"] == "done",
                f"Expected task to be marked done, got {patch_res.text}",
            )

            delete_res = await client.delete(
                f"/api/workspaces/{alice_workspace}/tasks/{task_rows[0]['id']}",
                headers=_auth_headers("alice"),
            )
            _assert(delete_res.status_code == 200, f"Task delete failed: {delete_res.text}")
            async with db_module.SessionLocal() as session:
                remaining_tasks = await session.execute(
                    select(WorkspaceTask).where(WorkspaceTask.workspace_id == alice_workspace)
                )
                _assert(
                    remaining_tasks.scalars().all() == [],
                    "Expected task deletion to remove saved workspace tasks",
                )

            print("[13/14] task generation falls back to recent chat when no next-steps summary exists")
            await _insert_message(
                bob_workspace,
                2,
                "We need to revise the SOP and request a recommendation letter before the deadline.",
                is_bot=False,
            )
            await _insert_message(
                bob_workspace,
                2,
                "Let's ask @ai for help after we decide the exact owner.",
                is_bot=False,
            )
            await _insert_message(
                bob_workspace,
                2,
                "The recommendation letter can wait if we do not have a confirmed professor yet.",
                is_bot=False,
            )
            fallback_res = await client.post(
                f"/api/workspaces/{bob_workspace}/tasks/generate",
                headers=_auth_headers("bob"),
            )
            _assert(fallback_res.status_code == 200, f"Chat-context task generate failed: {fallback_res.text}")
            fallback_payload = fallback_res.json()
            _assert(
                fallback_payload["source"] == "chat_context",
                f"Expected chat_context fallback source, got {fallback_payload}",
            )
            _assert(
                len(fallback_payload["tasks"]) >= 1,
                f"Expected fallback chat extraction to return drafts, got {fallback_payload}",
            )

            print("[14/14] web-assisted fallback answers when documents do not contain the answer")
            normalized_query = web_assist_module._normalize_user_query(
                "What is the dead line for 27 fall USC ads project application?"
            )
            _assert(
                "deadline" in normalized_query.lower()
                and "2027" in normalized_query
                and "applied data science" in normalized_query.lower(),
                f"Unexpected normalized query: {normalized_query!r}",
            )

            original_get_or_build = app_module.get_or_build_vectorstore
            original_build_llm = app_module.build_llm
            original_ask_question = app_module.ask_question
            try:
                async def _fake_vectorstore(_workspace_id: int):
                    return object()

                def _fake_build_llm():
                    return {"api_base": "fake", "model": "fake", "timeout": 1}

                def _fake_ask_question(_llm, _vectorstore, _question):
                    return {
                        "answer": "I cannot find the answer in the provided document.",
                        "docs": [],
                    }

                app_module.get_or_build_vectorstore = _fake_vectorstore
                app_module.build_llm = _fake_build_llm
                app_module.ask_question = _fake_ask_question
                app_module.RAG_LLM = None

                await app_module.maybe_answer_with_llm(
                    alice_workspace,
                    "@ai What is the dead line for 27 fall USC ads project application?",
                )
            finally:
                app_module.get_or_build_vectorstore = original_get_or_build
                app_module.build_llm = original_build_llm
                app_module.ask_question = original_ask_question

            async with db_module.SessionLocal() as session:
                result = await session.execute(
                    select(Message)
                    .where(Message.workspace_id == alice_workspace)
                    .where(Message.is_bot == True)
                    .order_by(Message.id.desc())
                    .limit(1)
                )
                latest_bot = result.scalar_one()

            _assert(
                "Jan 15, 2027" in latest_bot.content,
                f"Expected web-assisted answer text in bot message, got {latest_bot.content!r}",
            )
            _assert(
                "Sources" in latest_bot.content and "https://viterbigradadmission.usc.edu/programs/masters/msprograms/applied-data-science/" in latest_bot.content,
                f"Expected source links in web-assisted reply, got {latest_bot.content!r}",
            )

            async with db_module.SessionLocal() as session:
                stored_sources = await session.execute(
                    select(OfficialSource).where(OfficialSource.workspace_id == alice_workspace)
                )
                source_rows = stored_sources.scalars().all()
            _assert(len(source_rows) == 1, f"Expected discovered official source to be persisted, got {len(source_rows)} rows")
            _assert(
                source_rows[0].role in {"program", "admissions"},
                f"Expected inferred role to be program/admissions, got {source_rows[0].role!r}",
            )

        print("All A1 verification scenarios passed.")
    finally:
        await _dispose_environment()


if __name__ == "__main__":
    asyncio.run(main())
