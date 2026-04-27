import asyncio
import hashlib
import io
import json
import mimetypes
import os
import re
import sys
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from urllib.parse import quote, urlparse

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from jose import JWTError, jwt
from pydantic import BaseModel
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

try:
    from PyPDF2 import PdfReader
except Exception:
    PdfReader = None

from auth import (
    ALGORITHM,
    JWT_SECRET,
    create_access_token,
    get_current_user_token,
    get_password_hash,
    verify_password,
)
from db import (
    Document,
    DocumentVersion,
    HiddenMessage,
    Message,
    MessageAttachment,
    OfficialSource,
    SessionLocal,
    User,
    Workspace,
    WorkspaceMember,
    WorkspaceTask,
    init_db,
)
from llm import chat_completion
from rag_service import ask_question, build_llm, process_pdfs
from web_assist import search_and_fetch_web_sources
from websocket_manager import ConnectionManager

load_dotenv()

APP_HOST = os.getenv("APP_HOST", "0.0.0.0")
APP_PORT = int(os.getenv("APP_PORT", "8000"))

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")
CHAT_IMAGE_DIR = os.path.join(UPLOAD_DIR, "chat_images")
FRONTEND_DIR = os.path.normpath(os.path.join(BASE_DIR, "../frontend"))
os.makedirs(UPLOAD_DIR, exist_ok=True)
os.makedirs(CHAT_IMAGE_DIR, exist_ok=True)

CHAT_IMAGE_URL_PREFIX = "/uploads/chat_images"
ALLOWED_IMAGE_MIME_TYPES = {"image/png", "image/jpeg", "image/webp", "image/gif"}
ALLOWED_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_IMAGES_PER_MESSAGE = 6

app = FastAPI(title="AdmitAssist")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

manager = ConnectionManager()

RAG_LLM = None
RAG_VECTORSTORES = {}
SUMMARY_TRIGGERS = (
    "summary",
    "summarize chat",
    "recap",
    "next steps",
    "next step",
    "action items",
)
SUMMARY_STYLE_TRIGGERS = (
    "summary",
    "summarize chat",
    "recap",
)
NEXT_STEPS_STYLE_TRIGGERS = (
    "next steps",
    "next step",
    "action items",
)

_SUMMARY_INTENT_PATTERNS = [
    re.compile(r"\bsummari[sz](?:e|ation|ing)\b", re.IGNORECASE),
    re.compile(r"\bsummary\b", re.IGNORECASE),
    re.compile(r"\brecap\b", re.IGNORECASE),
    re.compile(r"\b(?:discussion|chat|conversation|thread)\s+summary\b", re.IGNORECASE),
    re.compile(
        r"\bwhat\s+(?:was|were|have\s+we|has\s+been|did\s+we)\s+"
        r"(?:discussed|discussing|talked\s+about|talking\s+about|said)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\bcatch\s+me\s+up\b", re.IGNORECASE),
    re.compile(r"\btl;?dr\b", re.IGNORECASE),
]
_NEXT_STEPS_INTENT_PATTERNS = [
    re.compile(r"\bnext\s+steps?\b", re.IGNORECASE),
    re.compile(r"\baction\s+items?\b", re.IGNORECASE),
    re.compile(r"\bplanning\s+summary\b", re.IGNORECASE),
    re.compile(r"\bto[\s-]?do(?:s|\s+list)?\b", re.IGNORECASE),
    re.compile(r"\bwhat(?:'s|\s+is|\s+are)\s+next\b", re.IGNORECASE),
    re.compile(r"\bwhat\s+(?:should|do)\s+(?:we|i)\s+(?:do\s+)?next\b", re.IGNORECASE),
]

# Demonstrative references that almost always point at an external school/program
# target already established earlier in the workspace context.
_EXTERNAL_REFERENCE_PATTERNS = [
    re.compile(
        r"\b(?:this|that|these|those|the|my|our|your|their)\s+"
        r"(?:program|programs|school|schools|university|universities|"
        r"college|colleges|department|departments|application|applications|"
        r"admission|admissions|major|majors|degree|degrees|course|courses)\b",
        re.IGNORECASE,
    ),
]

# Words that should NOT be treated as a school/program proper noun when
# extracting targeting tokens from a user query.
_SCHOOL_TOKEN_IGNORE = {
    # grammar / generic question words
    "what", "whats", "when", "where", "which", "who", "whom", "how", "why",
    "the", "a", "an", "and", "or", "of", "for", "to", "in", "on", "at",
    "is", "are", "was", "were", "be", "been", "being", "do", "does", "did",
    "have", "has", "had", "can", "could", "should", "would", "will", "shall",
    "about", "into", "with", "from", "by", "as", "this", "that", "these", "those",
    "me", "my", "our", "we", "us", "i", "you", "your", "they", "them", "their",
    "tell", "give", "show", "list", "help", "please", "need", "needed", "want",
    "know", "required", "require", "requires", "based", "here", "heres",
    "now", "today", "tomorrow", "yesterday", "soon", "later",
    # application / admissions domain words that are not schools
    "deadline", "deadlines", "due", "apply", "applying", "applied",
    "application", "applications", "applicant", "applicants",
    "admission", "admissions", "admit", "admits",
    "program", "programs", "school", "schools", "university", "universities",
    "college", "colleges", "department", "departments",
    "major", "majors", "minor", "minors",
    "degree", "degrees", "course", "courses", "class", "classes",
    "semester", "term", "terms", "fall", "spring", "summer", "winter",
    "year", "years", "tuition", "funding", "scholarship", "scholarships",
    "fee", "fees", "requirement", "requirements",
    "prerequisite", "prerequisites",
    "transcript", "transcripts", "recommendation", "recommendations",
    "letter", "letters", "essay", "essays", "statement", "statements",
    "interview", "interviews", "test", "tests", "score", "scores",
    "document", "documents", "file", "files", "pdf", "page", "pages",
    "dead", "line", "date", "dates",
    # extremely common program / exam / doc abbreviations
    "ms", "ma", "mba", "phd", "ba", "bs", "llm", "jd", "edd", "msc", "mph",
    "gre", "gmat", "toefl", "ielts", "sat", "act", "lsat", "mcat",
    "cv", "sop", "gpa",
    # summary-intent words themselves (so they don't get treated as school tokens)
    "summary", "summarize", "summarise", "summarization", "summarizing",
    "recap", "discussion", "chat", "conversation", "thread",
    "next", "step", "steps", "action", "items", "item",
    "todo", "todos", "planning", "tldr",
}


def _extract_query_school_tokens(user_query: str) -> list[str]:
    """Return lowercased tokens in the query that look like a specific school /
    program proper noun (USC, UMich, ADS, DS, Stanford, etc.) — i.e. alphabetic
    tokens that are NOT generic grammar or application-domain words."""
    text = user_query or ""
    out: list[str] = []
    seen: set[str] = set()
    for raw in re.findall(r"[A-Za-z][A-Za-z.&-]{1,}", text):
        token = raw.replace(".", "").replace("&", "").replace("-", "").lower()
        if len(token) < 2:
            continue
        if token in _SCHOOL_TOKEN_IGNORE:
            continue
        if token in TEXT_STOPWORDS:
            continue
        if token in seen:
            continue
        seen.add(token)
        out.append(token)
    return out[:10]


def _query_has_external_target(user_query: str) -> bool:
    """True if the query names or references a specific external school /
    program / application target, meaning it should go through official-source
    / program QA rather than internal workspace summary."""
    text = user_query or ""
    # Demonstrative references like "this program", "the school", "our application"
    for pat in _EXTERNAL_REFERENCE_PATTERNS:
        if pat.search(text):
            return True
    # Explicit proper-noun-like tokens (USC, UMich, Stanford, ADS, DS, ...)
    if _extract_query_school_tokens(text):
        return True
    return False


def _classify_workspace_summary_intent(user_query: str) -> str | None:
    """Return 'next_steps' or 'summary' when the query is an internal
    workspace summary / planning request, else None.

    Routing rule: external school/program targeting takes priority. Only
    queries with a summary/next-step phrase AND no external target are
    classified as internal.
    """
    text = (user_query or "").strip()
    if not text:
        return None
    lowered = text.lower().strip()

    # Preserve legacy exact-match short triggers (`next steps`, `summary`, ...).
    if lowered in NEXT_STEPS_STYLE_TRIGGERS:
        return "next_steps"
    if lowered in SUMMARY_STYLE_TRIGGERS:
        return "summary"

    has_next_steps_phrase = any(p.search(text) for p in _NEXT_STEPS_INTENT_PATTERNS)
    has_summary_phrase = any(p.search(text) for p in _SUMMARY_INTENT_PATTERNS)
    if not (has_next_steps_phrase or has_summary_phrase):
        return None

    # Explicit external school/program target wins over internal summary intent.
    if _query_has_external_target(text):
        return None

    # No external target — treat as internal workspace summary / planning.
    if has_next_steps_phrase:
        return "next_steps"
    return "summary"


def _source_host(source: dict) -> str:
    host = urlparse(source.get("url") or "").netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    return host


def _source_matches_school_tokens(source: dict, school_tokens: list[str]) -> bool:
    """True if a stored / fetched official source plausibly belongs to one of
    the schools mentioned in the current query (based on host or title)."""
    if not school_tokens:
        return False
    host = _source_host(source)
    title = (source.get("title") or "").lower()
    for tok in school_tokens:
        if not tok:
            continue
        if tok in host or tok in title:
            return True
    return False


# -- admissions/deadline relevance filtering -------------------------------------
#
# Even when a source belongs to the right university, most `*.school.edu`
# pages are NOT useful for admissions / deadline / application questions
# (dyslexia help portals, library pages, news/blog posts, athletics, etc.).
# We apply an extra relevance layer at the orchestration level so the logic
# stays general across schools.

_ADMISSIONS_QUERY_TERMS = (
    "deadline",
    "deadlines",
    "due",
    "apply",
    "applying",
    "application",
    "applications",
    "admission",
    "admissions",
    "admit",
    "cycle",
    "intake",
    "prerequisite",
    "prerequisites",
    "requirement",
    "requirements",
    "tuition",
    "scholarship",
    "funding",
    "gre",
    "gmat",
    "toefl",
    "ielts",
)

# Subdomain labels that are virtually never the right answer for an
# admissions / deadline question, even when the root domain matches the
# target school. `dyslexiahelp` is caught by the *endswith "help"* rule.
_OFFTOPIC_SUBDOMAIN_LABELS = {
    "help", "support", "news", "newsroom", "blog", "blogs", "magazine",
    "press", "media", "library", "libraries", "lib", "clinic", "clinics",
    "outreach", "events", "event", "calendar", "alumni", "giving", "donate",
    "jobs", "careers", "research", "lab", "labs", "store", "shop",
    "museum", "theater", "theatre", "arts", "athletics", "sports",
    "parking", "dining", "housing", "health", "wellness", "recreation",
    "counseling", "directory", "weather", "privacy", "map", "maps",
    "travel", "it", "hr", "diversity", "sustainability",
}

_OFFTOPIC_SUBDOMAIN_SUFFIXES = ("help", "support", "news", "blog", "clinic")

_OFFTOPIC_PATH_FRAGMENTS = (
    "/help", "/support", "/outreach", "/clinic", "/news", "/blog",
    "/events", "/event", "/press", "/media", "/alumni", "/giving",
    "/jobs", "/careers", "/library", "/libraries", "/calendar",
    "/magazine", "/museum", "/theater", "/theatre", "/athletics",
    "/sports", "/dining", "/housing", "/parking", "/directory",
    "/about/staff", "/staff-directory", "/faculty-profile", "/people/",
    "/resources-for",
)

_ASSET_URL_SUFFIXES = (
    ".jpg", ".jpeg", ".png", ".gif", ".svg", ".webp", ".ico",
    ".css", ".js", ".mp4", ".mov", ".mp3", ".zip",
)

_ADMISSIONS_POSITIVE_PATH_TOKENS = (
    "admission", "admissions", "apply", "application", "applications",
    "applicant", "applicants", "deadline", "deadlines", "prospective",
    "how-to-apply", "how_to_apply", "howtoapply", "admit", "admitted",
    "prereq", "prerequisite",
)

_ADMISSIONS_POSITIVE_TITLE_TERMS = (
    "admission", "admissions", "apply", "how to apply", "application",
    "deadline", "prospective", "admit", "admitted students",
)

_ADMISSIONS_SUBDOMAIN_PREFIXES = (
    "admissions", "admission", "apply", "admit", "grad", "graduate",
    "gradadmissions", "prospective",
)


def _looks_like_admissions_query(user_query: str) -> bool:
    lowered = (user_query or "").lower()
    # Handle "dead line" split, common typos via existing normalization logic.
    normalized = re.sub(r"\bdead[\s-]+line\b", "deadline", lowered)
    return any(re.search(rf"\b{re.escape(term)}\b", normalized) for term in _ADMISSIONS_QUERY_TERMS)


def _subdomain_labels(host: str) -> list[str]:
    if not host:
        return []
    parts = [p for p in host.split(".") if p]
    if len(parts) < 3:
        return []
    return parts[:-2]


def _is_offtopic_host_for_admissions(host: str) -> bool:
    labels = _subdomain_labels(host)
    if not labels:
        return False
    # Check the leftmost label most strictly, but also scan the rest.
    for label in labels:
        if label in _OFFTOPIC_SUBDOMAIN_LABELS:
            return True
        for suffix in _OFFTOPIC_SUBDOMAIN_SUFFIXES:
            if label.endswith(suffix) and len(label) > len(suffix):
                return True
    return False


def _is_offtopic_source_for_admissions(src: dict) -> bool:
    url = (src.get("url") or "").lower()
    host = _source_host(src)
    path = urlparse(src.get("url") or "").path.lower()
    title = (src.get("title") or "").lower()

    if any(url.endswith(ext) for ext in _ASSET_URL_SUFFIXES):
        return True
    if _is_offtopic_host_for_admissions(host):
        return True
    for frag in _OFFTOPIC_PATH_FRAGMENTS:
        if frag in path:
            return True
    # Explicit negative title cues.
    for term in ("help", "support group", "news story", "blog post", "athletics"):
        if term in title:
            return True
    return False


def _is_admissions_positive_source(src: dict) -> bool:
    host = _source_host(src)
    path = urlparse(src.get("url") or "").path.lower()
    title = (src.get("title") or "").lower()

    labels = _subdomain_labels(host)
    if labels and any(
        label.startswith(prefix) for label in labels for prefix in _ADMISSIONS_SUBDOMAIN_PREFIXES
    ):
        return True

    if any(token in path for token in _ADMISSIONS_POSITIVE_PATH_TOKENS):
        return True
    if any(term in title for term in _ADMISSIONS_POSITIVE_TITLE_TERMS):
        return True
    return False


def _filter_sources_for_admissions(sources: list[dict]) -> list[dict]:
    """Keep only admissions-relevant sources: drop off-topic same-school pages
    (help/support/news/library/etc.) and keep only pages that look like
    admissions/application/deadline content."""
    kept = []
    for src in sources:
        if _is_offtopic_source_for_admissions(src):
            continue
        if not _is_admissions_positive_source(src):
            continue
        kept.append(src)
    return kept
SUMMARY_TITLES = ("What Was Discussed", "Decisions & Agreements", "Open Items")
NEXT_STEPS_TITLES = ("Action Items", "Blockers", "Key Deadlines")
VALID_TASK_STATUSES = {"open", "done"}
VALID_TASK_SOURCE_TYPES = {"manual", "next_steps_message", "chat_context"}
TASK_DRAFT_LIMIT = 12
TASK_EMPTY_DUE_VALUES = {"", "tbd", "none", "n/a", "na", "unknown", "not specified"}
WEB_ASSIST_ENABLED = os.getenv("WEB_ASSIST_ENABLED", "1").strip() not in {"0", "false", "False"}
WEB_ASSIST_SOURCE_LIMIT = max(1, int(os.getenv("WEB_ASSIST_SOURCE_LIMIT", "3")))
WEB_ASSIST_PROMPT_EXCERPT_LIMIT = max(280, int(os.getenv("WEB_ASSIST_PROMPT_EXCERPT_LIMIT", "900")))
WEB_ASSIST_CONTEXT_SOURCE_LIMIT = max(1, min(WEB_ASSIST_SOURCE_LIMIT, int(os.getenv("WEB_ASSIST_CONTEXT_SOURCE_LIMIT", "3"))))


class AuthPayload(BaseModel):
    username: str
    password: str


class WorkspacePayload(BaseModel):
    name: str


class DocumentCategoryPayload(BaseModel):
    category: str


class TaskDraftPayload(BaseModel):
    title: str
    description: str | None = None
    due_text: str | None = None
    assignee_name: str | None = None
    source_type: str | None = None
    source_message_id: int | None = None


class TaskBulkPayload(BaseModel):
    tasks: list[TaskDraftPayload]


class TaskUpdatePayload(BaseModel):
    title: str | None = None
    description: str | None = None
    due_text: str | None = None
    assignee_name: str | None = None
    status: str | None = None


async def get_db() -> AsyncSession:
    async with SessionLocal() as session:
        yield session


async def get_user_by_username(session: AsyncSession, username: str) -> User:
    res = await session.execute(select(User).where(User.username == username))
    user = res.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=401, detail="Invalid user")
    return user


async def assert_member(user: User, workspace_id: int, session: AsyncSession):
    res = await session.execute(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == workspace_id,
            WorkspaceMember.user_id == user.id,
        )
    )
    if res.scalar_one_or_none() is None:
        raise HTTPException(status_code=403, detail="You are not a member of this workspace.")


def build_stored_filename(workspace_id: int, document_id: int, version_number: int, file_hash: str) -> str:
    short_hash = file_hash[:8]
    return f"ws{workspace_id}__doc{document_id}__v{version_number}__{short_hash}.pdf"


def encode_content_disposition(filename: str) -> str:
    ascii_fallback = "".join(ch if ord(ch) < 128 and ch not in '"\\' else "_" for ch in filename)
    return f'attachment; filename="{ascii_fallback}"; filename*=UTF-8\'\'{quote(filename)}'


# --- A2a: categories + similarity-based candidate detection ----------------------

VALID_CATEGORIES = {"application_doc", "reference_doc", "uncategorized"}
UPLOAD_REQUIRED_CATEGORIES = {"application_doc", "reference_doc"}
VALID_CONFIRM_ACTIONS = {
    "restore_as_latest",
    "keep_as_new_version",
    "create_new_document",
    "merge_into_existing",
    "skip",
}

SIMILARITY_TEXT_LIMIT = 5000
SIMILARITY_MIN_OVERALL = 0.34
SIMILARITY_STRONG_OVERALL = 0.46
SIMILARITY_TEXT_FLOOR = 0.12
SIMILARITY_ANCHOR_FLOOR = 0.12
SIMILARITY_NAME_FLOOR = 0.18
SIMILARITY_NGRAM_FLOOR = 0.24
SIMILARITY_TEXT_WEIGHT = 0.46
SIMILARITY_NAME_WEIGHT = 0.24
SIMILARITY_NGRAM_WEIGHT = 0.18
SIMILARITY_ANCHOR_WEIGHT = 0.12
SIMILARITY_CANDIDATE_CAP = 5
CONFIRM_TOKEN_TTL_MINUTES = 20

FILENAME_NOISE_WORDS = {
    "final",
    "draft",
    "new",
    "copy",
    "scan",
    "scanned",
    "signed",
    "updated",
    "latest",
    "clean",
    "rev",
    "revision",
    "ver",
    "version",
}
TEXT_STOPWORDS = {
    "the",
    "and",
    "for",
    "with",
    "this",
    "that",
    "from",
    "have",
    "your",
    "their",
    "will",
    "into",
    "about",
    "application",
    "document",
    "documents",
    "page",
}

CANONICAL_TYPE_ALIASES = {
    "resume": {
        "cv",
        "resume",
        "curriculum vitae",
        "curriculumvitae",
    },
    "statement_of_purpose": {
        "sop",
        "statement of purpose",
    },
    "personal_statement": {
        "ps",
        "personal statement",
    },
    "recommendation_letter": {
        "rl",
        "recommendation letter",
        "reference letter",
        "letter of recommendation",
    },
}
CANONICAL_TYPE_LABELS = {
    "resume": "Resume / CV",
    "statement_of_purpose": "Statement of Purpose",
    "personal_statement": "Personal Statement",
    "recommendation_letter": "Recommendation Letter",
}
SIMILARITY_CANONICAL_FLOOR = 0.5
SIMILARITY_CANONICAL_WEIGHT = 0.1
SIMILARITY_HIGH_CONFIDENCE_MIN = 0.55
SIMILARITY_MEDIUM_CONFIDENCE_MIN = 0.42
AI_CONFIDENCE_ORDER = {"high": 3, "medium": 2, "low": 1}

# stored_filename -> extracted/derived similarity signals. Invalidated on delete.
_PDF_SIMILARITY_CACHE: dict = {}


def _normalize_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def _extract_json_object(raw: str) -> dict | None:
    text = (raw or "").strip()
    match = re.search(r"\{.*\}", text, flags=re.DOTALL)
    if not match:
        return None
    try:
        payload = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    return payload if isinstance(payload, dict) else None


def _question_prefers_chinese(user_query: str) -> bool:
    q = user_query or ""
    lowered = q.lower()
    return bool(re.search(r"[\u4e00-\u9fff]", q)) or "answer in chinese" in lowered


def _is_rag_not_found_answer(answer: str) -> bool:
    lowered = (answer or "").strip().lower()
    if not lowered:
        return True
    return (
        "i cannot find the answer in the provided document" in lowered
        or "cannot find the answer to this question in the provided document" in lowered
        or "does not explicitly state" in lowered
        or "not explicitly stated" in lowered
        or "鎴戞棤娉曞湪鎻愪緵鐨勬枃妗ｄ腑鎵惧埌绛旀" in (answer or "")
    )


def _short_source_label(source: dict) -> str:
    title = _normalize_whitespace(source.get("title") or "")
    if title:
        return title
    host = urlparse(source.get("url") or "").netloc
    return host or "Source"


def _format_sources_section(sources: list[dict], *, heading: str) -> str:
    if not sources:
        return ""
    lines = [heading]
    for item in sources[:WEB_ASSIST_SOURCE_LIMIT]:
        label = _short_source_label(item)
        lines.append(f"- {label}: {item.get('url')}")
    return "\n".join(lines)


def _extract_web_query_terms(user_query: str) -> list[str]:
    out = []
    seen = set()
    for token in re.findall(r"[A-Za-z0-9][A-Za-z0-9.+-]{2,}", user_query or ""):
        lowered = token.lower()
        if lowered in TEXT_STOPWORDS:
            continue
        if lowered in seen:
            continue
        seen.add(lowered)
        out.append(lowered)
    return out[:10]


def _extract_relevant_web_excerpt(user_query: str, source: dict, limit: int = WEB_ASSIST_PROMPT_EXCERPT_LIMIT) -> str:
    content = _normalize_whitespace(
        "\n".join(
            part
            for part in [
                source.get("content") or "",
                source.get("raw_markdown") or "",
            ]
            if part
        )
    )
    if not content:
        return ""

    lowered = content.lower()
    query_terms = _extract_web_query_terms(user_query)
    priority_terms = [
        "deadline",
        "deadlines",
        "apply",
        "application",
        "admission",
        "admissions",
        "requirement",
        "requirements",
        "tuition",
        "funding",
        "scholarship",
    ]
    anchors = []
    for term in priority_terms + query_terms:
        idx = lowered.find(term)
        if idx >= 0 and idx not in anchors:
            anchors.append(idx)

    if not anchors:
        return content[:limit]

    excerpts = []
    seen = set()
    for idx in anchors[:3]:
        start = max(0, idx - 220)
        end = min(len(content), idx + 520)
        chunk = _normalize_whitespace(content[start:end])
        if not chunk:
            continue
        key = chunk.lower()
        if key in seen:
            continue
        seen.add(key)
        excerpts.append(chunk)

    if not excerpts:
        return content[:limit]

    return " ... ".join(excerpts)[:limit]


def _extract_requested_term_year(user_query: str) -> tuple[str | None, int | None]:
    lowered = (user_query or "").lower()
    match = re.search(r"\b(fall|spring|summer|winter)\s+(20\d{2}|\d{2})\b", lowered)
    if not match:
        match = re.search(r"\b(20\d{2}|\d{2})\s+(fall|spring|summer|winter)\b", lowered)
        if not match:
            return None, None
        raw_year = match.group(1)
        term = match.group(2)
    else:
        term = match.group(1)
        raw_year = match.group(2)

    year = int(raw_year)
    if year < 100:
        year = 2000 + year if year < 70 else 1900 + year
    return term, year


def _build_deadline_heuristic_answer(user_query: str, fetched_sources: list[dict]) -> tuple[str | None, str, list[dict]]:
    lowered_query = re.sub(
        r"\bdead[\s-]+line\b",
        "deadline",
        (user_query or "").lower(),
        flags=re.IGNORECASE,
    )
    if "deadline" not in lowered_query and "due" not in lowered_query:
        return None, "", []

    requested_term, requested_year = _extract_requested_term_year(user_query)
    deadline_row_re = re.compile(
        r"\|\s*(SPRING|SUMMER|FALL|WINTER)\s+(\d{4})[^|]*\|\s*([^|]{4,120})\|",
        flags=re.IGNORECASE,
    )

    exact_rows = []
    same_term_rows = []
    generic_term_rows = []
    for source in fetched_sources:
        content = "\n".join(
            part
            for part in [
                source.get("content") or "",
                source.get("raw_markdown") or "",
            ]
            if part
        )
        normalized_content = _normalize_whitespace(content)
        for match in deadline_row_re.finditer(content):
            term = match.group(1).lower()
            year = int(match.group(2))
            date_text = _normalize_whitespace(match.group(3))
            record = {
                "term": term,
                "year": year,
                "date_text": date_text,
                "source": source,
            }
            if requested_term == term and requested_year == year:
                exact_rows.append(record)
            elif requested_term == term:
                same_term_rows.append(record)

        generic_match = re.search(
            r"(fall|spring|summer|winter)\s+start[^A-Za-z0-9]{0,6}\s*(?P<details>.+?final application deadline\.?)",
            normalized_content,
            flags=re.IGNORECASE,
        )
        if generic_match:
            term = generic_match.group(1).lower()
            details = _normalize_whitespace(generic_match.group("details"))
            final_deadline_match = re.search(
                r"([A-Z][a-z]+ \d{1,2}(?:,\s*20\d{2})?)\s*:?\s*final application deadline",
                details,
                flags=re.IGNORECASE,
            )
            if final_deadline_match:
                generic_term_rows.append(
                    {
                        "term": term,
                        "date_text": _normalize_whitespace(final_deadline_match.group(1)),
                        "details": details,
                        "source": source,
                    }
                )

    prefers_chinese = _question_prefers_chinese(user_query)
    if exact_rows:
        row = sorted(exact_rows, key=lambda item: item["date_text"])[0]
        if prefers_chinese:
            answer = f"我在官方页面中找到的 {row['term'].title()} {row['year']} 申请截止时间是 {row['date_text']}。"
        else:
            answer = f"The official source lists the {row['term'].title()} {row['year']} application deadline as {row['date_text']}."
        return "supported", answer, [row["source"]]

    if requested_term and requested_year and same_term_rows:
        row = sorted(same_term_rows, key=lambda item: abs(item["year"] - requested_year))[0]
        if prefers_chinese:
            answer = (
                f"我还没有在官方页面里确认到 {requested_term.title()} {requested_year} 的截止时间。"
                f" 目前我找到的最接近官方信息是 {row['term'].title()} {row['year']}：{row['date_text']}。"
                " 建议再确认该项目新的申请轮次是否已经公布。"
            )
        else:
            answer = (
                f"I could not verify a {requested_term.title()} {requested_year} deadline from the official pages I found. "
                f"The closest official deadline I found is {row['term'].title()} {row['year']}: {row['date_text']}. "
                f"Please verify whether the {requested_term.title()} {requested_year} cycle has been posted yet."
            )
        return "insufficient", answer, [row["source"]]

    if requested_term and generic_term_rows:
        matching_rows = [row for row in generic_term_rows if row["term"] == requested_term]
        if matching_rows:
            row = matching_rows[0]
            if prefers_chinese:
                answer = (
                    f"我在项目官方招生页面里找到的 {requested_term.title()} Start 最终申请截止时间是 {row['date_text']}。"
                    " 这段官方说明没有明确标注年份，建议再确认当前申请轮次是否仍沿用同一截止日期。"
                )
            else:
                answer = (
                    f"The official program admissions page lists the {requested_term.title()} Start final application deadline as {row['date_text']}. "
                    "The excerpt does not explicitly label the year, so please verify that the current cycle still uses the same deadline."
                )
            return "supported", answer, [row["source"]]

    return None, "", []


async def _load_workspace_official_sources(workspace_id: int) -> list[dict]:
    async with SessionLocal() as session:
        result = await session.execute(
            select(OfficialSource)
            .where(OfficialSource.workspace_id == workspace_id)
            .order_by(OfficialSource.created_at.asc(), OfficialSource.id.asc())
        )
        rows = result.scalars().all()
    return [
        {
            "title": row.title or "",
            "url": row.url,
            "role": row.role or "",
        }
        for row in rows
    ]


def _normalize_source_url(url: str) -> str:
    value = (url or "").strip()
    if not value:
        return ""
    parsed = urlparse(value if re.match(r"^https?://", value, flags=re.IGNORECASE) else "https://" + value)
    normalized = f"{parsed.scheme}://{parsed.netloc}{parsed.path or ''}"
    return normalized.rstrip("/") or normalized


def _is_likely_official_source_url(url: str) -> bool:
    host = urlparse(_normalize_source_url(url)).netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    return (
        host.endswith(".edu")
        or host.endswith(".gov")
        or ".edu." in host
        or ".gov." in host
        or re.search(r"\.ac\.[a-z]{2}$", host) is not None
        or re.search(r"\.edu\.[a-z]{2}$", host) is not None
    )


def _infer_official_source_role(source: dict) -> str:
    haystack = " ".join(
        [
            source.get("title") or "",
            source.get("url") or "",
            source.get("snippet") or "",
            source.get("content") or "",
        ]
    ).lower()
    if any(term in haystack for term in ("admission", "admissions", "apply", "application", "deadline", "tuition", "funding")):
        return "admissions"
    if any(term in haystack for term in ("program", "degree", "curriculum", "faculty", "department", "school")):
        return "program"
    return "reference"


async def _persist_discovered_official_sources(
    workspace_id: int,
    sources: list[dict],
    *,
    scope_tokens: list[str] | None = None,
):
    candidates = []
    seen = set()
    for source in sources[: max(WEB_ASSIST_SOURCE_LIMIT, 2)]:
        url = _normalize_source_url(source.get("url") or "")
        if not url or url in seen:
            continue
        seen.add(url)
        if not _is_likely_official_source_url(url):
            continue
        # Only persist a source if it actually belongs to one of the schools
        # mentioned in the current query. Without this, any official-looking
        # URL we stumble across gets saved and then reused for unrelated
        # future questions about other schools.
        if scope_tokens and not _source_matches_school_tokens(
            {"url": url, "title": source.get("title")},
            scope_tokens,
        ):
            continue
        if not scope_tokens:
            # No school scope available for this query — skip persisting to
            # avoid polluting the workspace with ambiguous sources.
            continue
        source_score = float(source.get("score", 0.0) or 0.0)
        path = urlparse(url).path or "/"
        title = _normalize_whitespace(source.get("title") or "")[:255] or None
        if source_score < 140:
            continue
        if path in {"", "/"}:
            continue
        if path.count("/") <= 1 and source_score < 170:
            continue
        if title and title.lower() in {
            "university of southern california",
            "majors & minors - usc",
            "graduate admission - graduate admission",
            "graduate admissions",
        }:
            continue
        candidates.append(
            {
                "url": url,
                "url_hash": hashlib.sha256(url.encode("utf-8")).hexdigest(),
                "title": title,
                "role": _infer_official_source_role(source),
            }
        )

    if not candidates:
        return

    async with SessionLocal() as session:
        for candidate in candidates:
            result = await session.execute(
                select(OfficialSource).where(
                    OfficialSource.workspace_id == workspace_id,
                    OfficialSource.url_hash == candidate["url_hash"],
                )
            )
            existing = result.scalar_one_or_none()
            if existing is None:
                session.add(
                    OfficialSource(
                        workspace_id=workspace_id,
                        url=candidate["url"],
                        url_hash=candidate["url_hash"],
                        title=candidate["title"],
                        role=candidate["role"],
                    )
                )
                continue

            updated = False
            if candidate["title"] and (not existing.title or len(candidate["title"]) > len(existing.title or "")):
                existing.title = candidate["title"]
                updated = True
            if (not existing.role or existing.role == "reference") and candidate["role"] != "reference":
                existing.role = candidate["role"]
                updated = True
            if updated:
                session.add(existing)

        await session.commit()


async def _run_web_assisted_mode(workspace_id: int, user_query: str) -> str | None:
    if not WEB_ASSIST_ENABLED:
        return None

    # Scope stored workspace official sources to the school the user is asking
    # about right now. Without this, a USC page stored during an earlier
    # question leaks into every future query and biases the search / ranking.
    query_school_tokens = _extract_query_school_tokens(user_query)
    all_stored_sources = await _load_workspace_official_sources(workspace_id)
    if query_school_tokens:
        scoped_sources = [
            src for src in all_stored_sources
            if _source_matches_school_tokens(src, query_school_tokens)
        ]
    else:
        # No identifiable school in the query → do not reuse any stored
        # school-specific official source. Let the search be driven purely
        # by the query text.
        scoped_sources = []

    fetched_sources = []
    search_pools = [scoped_sources] if scoped_sources else []
    # Always include an unscoped pool as a fallback so a fresh search can run.
    search_pools.append([])

    for pool in search_pools:
        for _ in range(2):
            fetched_sources = await search_and_fetch_web_sources(user_query, pool)
            if fetched_sources:
                break
        if fetched_sources:
            break
    if not fetched_sources:
        return None

    # Drop any fetched candidates whose host does not match the school the
    # user is actually asking about. Keeps USC pages from answering a UMich
    # question even if they make it back into the candidate pool.
    if query_school_tokens:
        filtered = [
            src for src in fetched_sources
            if _source_matches_school_tokens(src, query_school_tokens)
        ]
        if filtered:
            fetched_sources = filtered
        else:
            # Be honest: the user asked about a specific school but nothing we
            # fetched actually covers it. Don't substitute an unrelated school.
            return None

    # For admissions / deadline / application-type questions, drop same-school
    # pages that are clearly off-topic (help/support/news/library/etc.) and
    # prefer pages whose host, path, or title carry explicit admissions signal.
    # Without this, a `dyslexiahelp.umich.edu/.../data-science/...` page wins
    # the ranking just because it shares the school domain and mentions
    # "data science".
    if _looks_like_admissions_query(user_query):
        non_offtopic = [
            src for src in fetched_sources
            if not _is_offtopic_source_for_admissions(src)
        ]
        admissions_relevant = _filter_sources_for_admissions(non_offtopic)
        if admissions_relevant:
            fetched_sources = admissions_relevant
        else:
            # We have no page that actually looks like an admissions /
            # application / deadline page for the target school — stay
            # honest and fall through to the general-chat fallback instead
            # of answering from a clinic / help / news page.
            return None

    heuristic_status, heuristic_answer, heuristic_sources = _build_deadline_heuristic_answer(user_query, fetched_sources)
    if heuristic_status == "supported" and heuristic_answer:
        preferred_sources = heuristic_sources or fetched_sources[:WEB_ASSIST_SOURCE_LIMIT]
        try:
            await _persist_discovered_official_sources(
                workspace_id,
                preferred_sources,
                scope_tokens=query_school_tokens,
            )
        except Exception as exc:
            print(
                f"[ai-warning] could not persist discovered official sources: {type(exc).__name__}: {exc}",
                file=sys.stderr,
                flush=True,
            )
        source_block = _format_sources_section(preferred_sources, heading="Sources")
        return f"{heuristic_answer}\n\n{source_block}" if source_block else heuristic_answer

    answer_language = "Simplified Chinese" if _question_prefers_chinese(user_query) else "English"
    prompt_sources = fetched_sources[:WEB_ASSIST_CONTEXT_SOURCE_LIMIT]
    context_blocks = []
    for idx, source in enumerate(prompt_sources, start=1):
        role = source.get("role") or source.get("source") or "web"
        excerpt = _extract_relevant_web_excerpt(user_query, source)
        context_blocks.append(
            f"[Source {idx}]\n"
            f"Title: {_short_source_label(source)}\n"
            f"URL: {source.get('url')}\n"
            f"Kind: {role}\n"
            f"Snippet: {_normalize_whitespace(source.get('snippet') or '(none)')}\n"
            f"Relevant excerpt: {excerpt or '(none)'}\n"
        )

    payload = None
    try:
        raw = await chat_completion(
            [
                {
                    "role": "system",
                    "content": (
                        "You are AdmitAssist. Answer the user's question using ONLY the fetched webpages "
                        "provided below. Prefer official university, admissions, or program pages when they "
                        "are available. Do not invent deadlines, requirements, or facts. If the sources do "
                        "not clearly answer the question, say so. Return JSON only with keys "
                        '"status", "answer", and "used_sources". Status must be either "supported" or '
                        '"insufficient". used_sources must be a JSON array of 1-based source numbers you '
                        "actually relied on."
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"Answer in {answer_language}.\n"
                        f"Question: {user_query}\n\n"
                        "Fetched webpages:\n"
                        + "\n\n".join(context_blocks)
                    ),
                },
            ],
            temperature=0.0,
            max_tokens=360,
        )
        payload = _extract_json_object(raw)
    except Exception as exc:
        print(
            f"[ai-warning] web assist synthesis failed: {type(exc).__name__}: {exc}",
            file=sys.stderr,
            flush=True,
        )

    selected_sources = fetched_sources[:WEB_ASSIST_SOURCE_LIMIT]
    answer = ""
    status = "insufficient"
    if payload:
        status = str(payload.get("status", "insufficient")).strip().lower() or "insufficient"
        answer = _normalize_whitespace(str(payload.get("answer", "")).strip())
        used_sources = payload.get("used_sources") or []
        chosen = []
        for item in used_sources:
            try:
                index = int(item) - 1
            except (TypeError, ValueError):
                continue
            if 0 <= index < len(prompt_sources):
                chosen.append(prompt_sources[index])
        if chosen:
            selected_sources = chosen[:WEB_ASSIST_SOURCE_LIMIT]

    if not answer and status == "supported":
        status = "insufficient"

    if not answer and heuristic_answer:
        answer = heuristic_answer
        status = heuristic_status or "insufficient"
        if heuristic_sources:
            selected_sources = heuristic_sources[:WEB_ASSIST_SOURCE_LIMIT]

    try:
        await _persist_discovered_official_sources(
            workspace_id,
            selected_sources or fetched_sources,
            scope_tokens=query_school_tokens,
        )
    except Exception as exc:
        print(
            f"[ai-warning] could not persist discovered official sources: {type(exc).__name__}: {exc}",
            file=sys.stderr,
            flush=True,
        )

    if status == "supported":
        source_block = _format_sources_section(selected_sources, heading="Sources")
        return f"{answer}\n\n{source_block}" if source_block else answer

    consulted = _format_sources_section(
        selected_sources or fetched_sources,
        heading="Sources I checked",
    )
    if answer:
        return f"{answer}\n\n{consulted}" if consulted else answer

    if _question_prefers_chinese(user_query):
        fallback = "我尝试查阅了相关网页，但目前还无法从这些页面里可靠地确认答案。"
    else:
        fallback = "I checked a few webpages, but I still could not verify the answer reliably."
    return f"{fallback}\n\n{consulted}" if consulted else fallback


def _alias_search_text(name: str) -> str:
    text = re.sub(r"\.pdf$", "", name or "", flags=re.IGNORECASE).lower()
    text = text.replace("&", " and ")
    text = re.sub(r"[_\-./]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _extract_canonical_doc_types(name: str) -> set:
    searchable = _alias_search_text(name)
    if not searchable:
        return set()

    found = set()
    for canonical, aliases in CANONICAL_TYPE_ALIASES.items():
        for alias in aliases:
            alias_norm = _alias_search_text(alias)
            if not alias_norm:
                continue
            if " " in alias_norm:
                if alias_norm in searchable:
                    found.add(canonical)
                    break
            elif re.search(rf"\b{re.escape(alias_norm)}\b", searchable):
                found.add(canonical)
                break
    return found


def _normalize_filename_for_similarity(name: str) -> str:
    stem = re.sub(r"\.pdf$", "", name or "", flags=re.IGNORECASE).lower()
    stem = stem.replace("&", " and ")
    stem = re.sub(r"[_\-./]+", " ", stem)
    stem = re.sub(r"\b(?:v|ver|version)\s*\d+\b", " ", stem)
    stem = re.sub(r"\b(?:20\d{2}|19\d{2})\b", " ", stem)
    parts = [
        token
        for token in re.findall(r"[a-z0-9\u4e00-\u9fff]{2,}", stem)
        if token not in FILENAME_NOISE_WORDS
    ]
    return " ".join(parts)


def _tokenize_text(text: str) -> set:
    normalized = _normalize_whitespace((text or "").lower())
    tokens = re.findall(r"[a-z\u4e00-\u9fff]{2,}", normalized)
    return {tok for tok in tokens if tok not in TEXT_STOPWORDS}


def _filename_tokens(name: str) -> set:
    normalized = _normalize_filename_for_similarity(name)
    return set(re.findall(r"[a-z0-9\u4e00-\u9fff]{2,}", normalized))


def _filename_char_ngrams(name: str, size: int = 3) -> set:
    compact = re.sub(r"\s+", "", _normalize_filename_for_similarity(name))
    if not compact:
        return set()
    if len(compact) <= size:
        return {compact}
    return {compact[i : i + size] for i in range(len(compact) - size + 1)}


def _extract_anchor_text(text: str, max_lines: int = 8, max_chars: int = 800) -> str:
    lines = []
    total = 0
    for raw_line in (text or "").splitlines():
        line = _normalize_whitespace(raw_line)
        if len(line) < 4:
            continue
        if re.fullmatch(r"[\W_]+", line):
            continue
        lines.append(line)
        total += len(line)
        if len(lines) >= max_lines or total >= max_chars:
            break
    return "\n".join(lines)


def _jaccard(a: set, b: set) -> float:
    union_size = len(a | b)
    if union_size == 0:
        return 0.0
    return len(a & b) / union_size


def _extract_pdf_text_from_bytes(content: bytes, limit: int = SIMILARITY_TEXT_LIMIT) -> str:
    if PdfReader is None or not content:
        return ""
    try:
        reader = PdfReader(io.BytesIO(content))
        collected = []
        total = 0
        for page in reader.pages:
            try:
                page_text = page.extract_text() or ""
            except Exception:
                page_text = ""
            collected.append(page_text)
            total += len(page_text)
            if total >= limit:
                break
        return "\n".join(collected)[:limit]
    except Exception:
        return ""


def _build_text_similarity_profile(text: str) -> dict:
    anchor_text = _extract_anchor_text(text)
    return {
        "text": text,
        "text_tokens": _tokenize_text(text),
        "anchor_tokens": _tokenize_text(anchor_text),
        "anchor_text": anchor_text,
    }


def _extract_pdf_profile_from_path_cached(stored_filename: str) -> dict:
    if stored_filename in _PDF_SIMILARITY_CACHE:
        return _PDF_SIMILARITY_CACHE[stored_filename]
    disk_path = os.path.join(UPLOAD_DIR, stored_filename)
    if not os.path.exists(disk_path):
        profile = _build_text_similarity_profile("")
        _PDF_SIMILARITY_CACHE[stored_filename] = profile
        return profile
    try:
        with open(disk_path, "rb") as fh:
            data = fh.read()
        text = _extract_pdf_text_from_bytes(data)
    except Exception:
        text = ""
    profile = _build_text_similarity_profile(text)
    _PDF_SIMILARITY_CACHE[stored_filename] = profile
    return profile


def _build_new_upload_similarity_profile(new_content: bytes, new_filename: str) -> dict:
    text = _extract_pdf_text_from_bytes(new_content)
    text_profile = _build_text_similarity_profile(text)
    return {
        "filename_normalized": _normalize_filename_for_similarity(new_filename),
        "name_tokens": _filename_tokens(new_filename),
        "name_ngrams": _filename_char_ngrams(new_filename),
        "canonical_types": _extract_canonical_doc_types(new_filename),
        **text_profile,
    }


def _score_similarity(new_profile: dict, existing_filename: str, existing_profile: dict):
    name_j = _jaccard(new_profile["name_tokens"], _filename_tokens(existing_filename))
    ngram_j = _jaccard(new_profile["name_ngrams"], _filename_char_ngrams(existing_filename))
    text_j = _jaccard(new_profile["text_tokens"], existing_profile["text_tokens"])
    anchor_j = _jaccard(new_profile["anchor_tokens"], existing_profile["anchor_tokens"])
    existing_canonical_types = _extract_canonical_doc_types(existing_filename)
    canonical_j = _jaccard(new_profile["canonical_types"], existing_canonical_types)

    same_normalized_name = (
        bool(new_profile["filename_normalized"])
        and new_profile["filename_normalized"] == _normalize_filename_for_similarity(existing_filename)
    )
    same_canonical_type = bool(new_profile["canonical_types"] & existing_canonical_types)

    overall = (
        text_j * SIMILARITY_TEXT_WEIGHT
        + name_j * SIMILARITY_NAME_WEIGHT
        + ngram_j * SIMILARITY_NGRAM_WEIGHT
        + anchor_j * SIMILARITY_ANCHOR_WEIGHT
        + canonical_j * SIMILARITY_CANONICAL_WEIGHT
    )
    if same_normalized_name:
        overall += 0.08
    if same_canonical_type:
        overall += 0.1
    overall = min(overall, 1.0)

    has_content_signal = text_j >= SIMILARITY_TEXT_FLOOR or anchor_j >= SIMILARITY_ANCHOR_FLOOR
    has_name_signal = (
        name_j >= SIMILARITY_NAME_FLOOR
        or ngram_j >= SIMILARITY_NGRAM_FLOOR
        or canonical_j >= SIMILARITY_CANONICAL_FLOOR
    )
    is_candidate = (
        (overall >= SIMILARITY_MIN_OVERALL and has_content_signal and has_name_signal)
        or (overall >= SIMILARITY_STRONG_OVERALL and (has_content_signal or has_name_signal))
        or (same_canonical_type and has_content_signal and overall >= 0.3)
    )

    explanation_parts = []
    if same_normalized_name:
        explanation_parts.append("same normalized filename")
    if same_canonical_type:
        explanation_parts.append("matched common document alias")
    if text_j >= 0.22:
        explanation_parts.append("strong content overlap")
    elif text_j >= SIMILARITY_TEXT_FLOOR:
        explanation_parts.append("some content overlap")
    if anchor_j >= 0.18:
        explanation_parts.append("similar opening sections")
    if name_j >= 0.24 or ngram_j >= 0.32:
        explanation_parts.append("similar filename pattern")

    return {
        "overall": round(overall, 3),
        "is_candidate": is_candidate,
        "signals": {
            "text": round(text_j, 3),
            "name": round(name_j, 3),
            "filename_shape": round(ngram_j, 3),
            "anchors": round(anchor_j, 3),
            "canonical_type": round(canonical_j, 3),
        },
        "explanation": "; ".join(explanation_parts[:3]) or "possible logical document match",
        "canonical_types": sorted(existing_canonical_types),
    }


def _fallback_confidence_for_candidate(candidate: dict) -> dict:
    signals = candidate.get("signals") or {}
    canonical = signals.get("canonical_type", 0.0) or 0.0
    text = signals.get("text", 0.0) or 0.0
    anchors = signals.get("anchors", 0.0) or 0.0
    overall = candidate.get("similarity", 0.0) or 0.0

    if (
        overall >= SIMILARITY_HIGH_CONFIDENCE_MIN
        and (canonical >= 0.5 or text >= 0.18 or anchors >= 0.18)
    ):
        confidence = "high"
    elif overall >= SIMILARITY_MEDIUM_CONFIDENCE_MIN and (
        canonical >= 0.5 or text >= 0.12 or anchors >= 0.12
    ):
        confidence = "medium"
    else:
        confidence = "low"

    explanation = candidate.get("explanation") or "Possible logical document match"
    if candidate.get("canonical_types"):
        labels = [
            CANONICAL_TYPE_LABELS.get(item, item.replace("_", " "))
            for item in candidate["canonical_types"]
        ]
        explanation = (
            f"Both uploads look like {', '.join(labels)} material and share similar content."
        )
    return {"confidence": confidence, "explanation": explanation}


async def _judge_similarity_candidate_with_ai(
    new_filename: str,
    new_profile: dict,
    candidate: dict,
) -> dict:
    fallback = _fallback_confidence_for_candidate(candidate)
    labels = [
        CANONICAL_TYPE_LABELS.get(item, item.replace("_", " "))
        for item in (candidate.get("canonical_types") or [])
    ]
    canonical_hint = ", ".join(labels) if labels else "none"

    try:
        raw = await chat_completion(
            [
                {
                    "role": "system",
                    "content": (
                        "You are helping AdmitAssist decide whether two uploaded PDFs belong to the "
                        "same logical application document. Return JSON only with keys "
                        '"confidence" and "explanation". Confidence must be one of "high", '
                        '"medium", or "low". High means very likely the same logical document. '
                        "Low means do not show a merge prompt."
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"New upload filename: {new_filename}\n"
                        f"Existing logical document filename: {candidate['filename']}\n"
                        f"Rule similarity score: {candidate['similarity']}\n"
                        f"Signals: text={candidate['signals'].get('text')}, "
                        f"name={candidate['signals'].get('name')}, "
                        f"filename_shape={candidate['signals'].get('filename_shape')}, "
                        f"anchors={candidate['signals'].get('anchors')}, "
                        f"canonical_type={candidate['signals'].get('canonical_type')}\n"
                        f"Alias/canonical hint: {canonical_hint}\n"
                        f"New upload opening text:\n{new_profile.get('anchor_text') or '(none)'}\n\n"
                        f"Existing document opening text:\n{candidate.get('_existing_anchor_text') or '(none)'}\n\n"
                        "Decide whether the new upload likely belongs to the same logical document "
                        "as the existing one, not just the same application workspace."
                    ),
                },
            ],
            temperature=0.0,
            max_tokens=180,
        )
        raw = raw.strip()
        match = re.search(r"\{.*\}", raw, flags=re.DOTALL)
        if not match:
            return fallback
        data = json.loads(match.group(0))
        confidence = str(data.get("confidence", "")).strip().lower()
        explanation = _normalize_whitespace(str(data.get("explanation", "")).strip())
        if confidence not in {"high", "medium", "low"}:
            return fallback
        if not explanation:
            explanation = fallback["explanation"]
        return {"confidence": confidence, "explanation": explanation}
    except Exception as exc:
        print(
            f"[ai-warning] similarity confidence fallback: {type(exc).__name__}: {exc}",
            file=sys.stderr,
            flush=True,
        )
        return fallback


async def _annotate_similarity_candidates_with_ai(new_filename: str, new_profile: dict, candidates: list[dict]):
    if not candidates:
        return []

    judgments = await asyncio.gather(
        *[
            _judge_similarity_candidate_with_ai(new_filename, new_profile, candidate)
            for candidate in candidates
        ]
    )

    enriched = []
    for candidate, judgment in zip(candidates, judgments):
        candidate["confidence"] = judgment["confidence"]
        candidate["confidence_label"] = judgment["confidence"].title()
        candidate["confidence_explanation"] = judgment["explanation"]
        if candidate["confidence"] in {"high", "medium"}:
            candidate.pop("_existing_anchor_text", None)
            enriched.append(candidate)

    enriched.sort(
        key=lambda item: (
            AI_CONFIDENCE_ORDER.get(item.get("confidence"), 0),
            item.get("similarity", 0),
            item.get("signals", {}).get("text", 0),
            item.get("signals", {}).get("canonical_type", 0),
        ),
        reverse=True,
    )
    return enriched


def _make_confirm_token(kind: str, workspace_id: int, filename: str, file_hash: str, **extra) -> str:
    payload = {
        "kind": kind,
        "workspace_id": workspace_id,
        "filename": filename,
        "file_hash": file_hash,
        "exp": datetime.now(timezone.utc) + timedelta(minutes=CONFIRM_TOKEN_TTL_MINUTES),
        **extra,
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=ALGORITHM)


def _decode_confirm_token(confirm_token: str | None, expected_kind: str, workspace_id: int, filename: str, file_hash: str):
    if not confirm_token:
        raise HTTPException(status_code=400, detail="Confirmation expired. Please confirm again.")
    try:
        payload = jwt.decode(confirm_token, JWT_SECRET, algorithms=[ALGORITHM])
    except JWTError:
        raise HTTPException(status_code=400, detail="Confirmation expired. Please confirm again.")

    if (
        payload.get("kind") != expected_kind
        or payload.get("workspace_id") != workspace_id
        or payload.get("filename") != filename
        or payload.get("file_hash") != file_hash
    ):
        raise HTTPException(status_code=400, detail="Confirmation no longer matches this upload.")
    return payload


async def _find_similar_candidates(
    session: AsyncSession,
    workspace_id: int,
    category: str,
    new_content: bytes,
    new_filename: str,
):
    new_profile = _build_new_upload_similarity_profile(new_content, new_filename)
    if not new_profile["text_tokens"] and not new_profile["anchor_tokens"]:
        # Still refuse pure filename-only prompts; A2b improves scoring quality,
        # but the final system should stay conservative instead of spamming
        # merge suggestions on weak evidence.
        return []

    res = await session.execute(
        select(Document, DocumentVersion.stored_filename, DocumentVersion.version_number)
        .join(DocumentVersion, DocumentVersion.id == Document.latest_version_id)
        .where(
            Document.workspace_id == workspace_id,
            Document.category == category,
        )
    )
    rows = res.all()

    candidates = []
    for doc, stored_filename, latest_version_number in rows:
        existing_profile = _extract_pdf_profile_from_path_cached(stored_filename)
        if not existing_profile["text_tokens"] and not existing_profile["anchor_tokens"]:
            continue
        scored = _score_similarity(new_profile, doc.filename, existing_profile)
        if scored["is_candidate"]:
            candidates.append(
                {
                    "doc_id": doc.id,
                    "filename": doc.filename,
                    "category": doc.category,
                    "latest_version_number": latest_version_number,
                    "similarity": scored["overall"],
                    "signals": scored["signals"],
                    "explanation": scored["explanation"],
                    "latest_version_id": doc.latest_version_id,
                    "canonical_types": scored["canonical_types"],
                    "_existing_anchor_text": existing_profile.get("anchor_text", ""),
                }
            )
    candidates.sort(
        key=lambda c: (
            c["similarity"],
            c["signals"]["text"],
            c["signals"]["canonical_type"],
            c["signals"]["filename_shape"],
            c["signals"]["name"],
        ),
        reverse=True,
    )
    candidates = candidates[:SIMILARITY_CANDIDATE_CAP]
    return await _annotate_similarity_candidates_with_ai(
        new_filename, new_profile, candidates
    )


def _historical_hash_match(all_versions, target_hash: str, latest_version_id):
    for dv in all_versions:
        if dv.id == latest_version_id:
            continue
        if dv.file_hash == target_hash:
            return dv
    return None


async def _insert_new_version(
    session: AsyncSession,
    document: "Document",
    workspace_id: int,
    user_id: int,
    original_name: str,
    file_hash: str,
    content: bytes,
):
    max_version = await session.scalar(
        select(func.max(DocumentVersion.version_number)).where(
            DocumentVersion.document_id == document.id
        )
    )
    next_version_number = (max_version or 0) + 1
    stored_name = build_stored_filename(
        workspace_id, document.id, next_version_number, file_hash
    )
    save_path = os.path.join(UPLOAD_DIR, stored_name)
    try:
        with open(save_path, "wb") as handle:
            handle.write(content)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to write PDF: {exc}")

    version = DocumentVersion(
        document_id=document.id,
        version_number=next_version_number,
        stored_filename=stored_name,
        original_filename=original_name,
        file_hash=file_hash,
        uploader_id=user_id,
    )
    session.add(version)
    await session.flush()

    document.latest_version_id = version.id
    document.uploader_id = user_id
    return version


async def _create_document_with_v1(
    session: AsyncSession,
    workspace_id: int,
    user_id: int,
    original_name: str,
    file_hash: str,
    content: bytes,
    category: str,
):
    document = Document(
        filename=original_name,
        uploader_id=user_id,
        workspace_id=workspace_id,
        category=category,
    )
    session.add(document)
    await session.flush()

    version_number = 1
    stored_name = build_stored_filename(workspace_id, document.id, version_number, file_hash)
    save_path = os.path.join(UPLOAD_DIR, stored_name)
    try:
        with open(save_path, "wb") as handle:
            handle.write(content)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to write PDF: {exc}")

    version = DocumentVersion(
        document_id=document.id,
        version_number=version_number,
        stored_filename=stored_name,
        original_filename=original_name,
        file_hash=file_hash,
        uploader_id=user_id,
    )
    session.add(version)
    await session.flush()

    document.latest_version_id = version.id
    return document, version


async def _run_existing_document_version_pipeline(
    session: AsyncSession,
    workspace_id: int,
    user_id: int,
    username: str,
    document: "Document",
    upload_filename: str,
    file_hash: str,
    content: bytes,
    confirm_action: str | None,
    confirm_token: str | None,
    merge_source_filename: str | None = None,
):
    versions_res = await session.execute(
        select(DocumentVersion).where(DocumentVersion.document_id == document.id)
    )
    all_versions = versions_res.scalars().all()
    versions_by_id = {version.id: version for version in all_versions}
    latest_version = versions_by_id.get(document.latest_version_id)

    if latest_version is not None and latest_version.file_hash == file_hash:
        return {
            "ok": True,
            "document_id": document.id,
            "filename": document.filename,
            "category": document.category,
            "version_number": latest_version.version_number,
            "latest_version_number": latest_version.version_number,
            "created_new_document": False,
            "created_new_version": False,
            "duplicate_of_latest": True,
        }

    historical_match = _historical_hash_match(
        all_versions,
        file_hash,
        document.latest_version_id,
    )

    if historical_match is not None and confirm_action not in {
        "restore_as_latest",
        "keep_as_new_version",
    }:
        return {
            "ok": True,
            "requires_confirmation": True,
            "reason": "historical_hash_match",
            "filename": upload_filename,
            "file_hash": file_hash,
            "confirm_token": _make_confirm_token(
                "historical_hash_match",
                workspace_id,
                upload_filename,
                file_hash,
                doc_id=document.id,
                category=document.category,
                latest_version_id=document.latest_version_id,
                historical_version_id=historical_match.id,
            ),
            "target_document_id": document.id,
            "target_filename": document.filename,
            "matched_version_id": historical_match.id,
            "matched_version_number": historical_match.version_number,
            "latest_version_number": latest_version.version_number if latest_version else None,
            "preferred_action": "restore_as_latest",
            "allowed_actions": ["restore_as_latest", "keep_as_new_version", "skip"],
        }

    if historical_match is not None and confirm_action == "restore_as_latest":
        token_payload = _decode_confirm_token(
            confirm_token,
            "historical_hash_match",
            workspace_id,
            upload_filename,
            file_hash,
        )
        if token_payload.get("doc_id") != document.id:
            raise HTTPException(
                status_code=400,
                detail="Confirmation target no longer matches this document.",
            )
        if token_payload.get("historical_version_id") != historical_match.id:
            raise HTTPException(
                status_code=400,
                detail="Historical version changed; please confirm again.",
            )
        if token_payload.get("latest_version_id") != document.latest_version_id:
            raise HTTPException(
                status_code=409,
                detail="The document latest version changed. Please try the upload again.",
            )

        document.latest_version_id = historical_match.id
        document.uploader_id = user_id
        await session.commit()
        await session.refresh(document)

        RAG_VECTORSTORES.pop(workspace_id, None)
        await post_system_message(
            session,
            workspace_id,
            f"{username} restored {document.filename} to v{historical_match.version_number}",
        )
        return {
            "ok": True,
            "document_id": document.id,
            "filename": document.filename,
            "category": document.category,
            "created_new_document": False,
            "created_new_version": False,
            "duplicate_of_latest": False,
            "restored_as_latest": True,
            "restored_to_version_number": historical_match.version_number,
            "latest_version_number": historical_match.version_number,
        }

    if historical_match is not None and confirm_action == "keep_as_new_version":
        token_payload = _decode_confirm_token(
            confirm_token,
            "historical_hash_match",
            workspace_id,
            upload_filename,
            file_hash,
        )
        if token_payload.get("doc_id") != document.id:
            raise HTTPException(
                status_code=400,
                detail="Confirmation target no longer matches this document.",
            )
        if token_payload.get("historical_version_id") != historical_match.id:
            raise HTTPException(
                status_code=400,
                detail="Historical version changed; please confirm again.",
            )
        if token_payload.get("latest_version_id") != document.latest_version_id:
            raise HTTPException(
                status_code=409,
                detail="The document latest version changed. Please try the upload again.",
            )

    version = await _insert_new_version(
        session,
        document,
        workspace_id,
        user_id,
        upload_filename,
        file_hash,
        content,
    )
    await session.commit()
    await session.refresh(document)
    await session.refresh(version)

    RAG_VECTORSTORES.pop(workspace_id, None)
    if merge_source_filename and merge_source_filename != document.filename:
        action_text = (
            f"{username} added a new version of {document.filename} "
            f"(v{version.version_number}) from {merge_source_filename}"
        )
    else:
        action_text = (
            f"{username} uploaded a new version of {document.filename} "
            f"(v{version.version_number})"
        )
    await post_system_message(session, workspace_id, action_text)

    response = {
        "ok": True,
        "document_id": document.id,
        "filename": document.filename,
        "category": document.category,
        "version_number": version.version_number,
        "latest_version_number": version.version_number,
        "created_new_document": False,
        "created_new_version": True,
        "duplicate_of_latest": False,
    }
    if merge_source_filename and merge_source_filename != document.filename:
        response["merged_into"] = document.id
    return response


async def _delete_document_version_and_renumber(
    session: AsyncSession,
    workspace_id: int,
    document: "Document",
    version: "DocumentVersion",
):
    versions_res = await session.execute(
        select(DocumentVersion)
        .where(DocumentVersion.document_id == document.id)
        .order_by(DocumentVersion.version_number)
    )
    versions = versions_res.scalars().all()
    if len(versions) <= 1:
        raise HTTPException(
            status_code=400,
            detail=(
                "Cannot delete the only remaining version from history. "
                "Use the document-level × button to delete the whole document instead."
            ),
        )

    deleted_version_number = version.version_number
    deleted_stored_filename = version.stored_filename
    was_latest = version.id == document.latest_version_id
    remaining_versions = [item for item in versions if item.id != version.id]
    renumbered = False

    deleted_disk_path = os.path.join(UPLOAD_DIR, deleted_stored_filename)
    try:
        os.remove(deleted_disk_path)
    except FileNotFoundError:
        pass
    _PDF_SIMILARITY_CACHE.pop(deleted_stored_filename, None)

    if was_latest:
        document.latest_version_id = None
        await session.flush()

    await session.delete(version)
    await session.flush()

    for item in remaining_versions:
        if item.version_number <= deleted_version_number:
            continue

        old_stored_filename = item.stored_filename
        new_version_number = item.version_number - 1
        new_stored_filename = build_stored_filename(
            workspace_id,
            document.id,
            new_version_number,
            item.file_hash,
        )
        old_disk_path = os.path.join(UPLOAD_DIR, old_stored_filename)
        new_disk_path = os.path.join(UPLOAD_DIR, new_stored_filename)

        if old_stored_filename != new_stored_filename:
            if not os.path.exists(old_disk_path):
                raise HTTPException(
                    status_code=500,
                    detail=(
                        "A remaining version file is missing on disk. "
                        "Deletion was stopped before renumbering could complete."
                    ),
                )
            os.replace(old_disk_path, new_disk_path)
            _PDF_SIMILARITY_CACHE.pop(old_stored_filename, None)
            _PDF_SIMILARITY_CACHE.pop(new_stored_filename, None)
            item.stored_filename = new_stored_filename

        item.version_number = new_version_number
        renumbered = True

    if was_latest:
        new_latest = max(remaining_versions, key=lambda item: item.version_number)
        document.latest_version_id = new_latest.id

    await session.commit()
    await session.refresh(document)

    latest_version = await session.get(DocumentVersion, document.latest_version_id)
    return {
        "deleted_version_number": deleted_version_number,
        "new_latest_version_number": latest_version.version_number if latest_version else None,
        "renumbered": renumbered,
    }


def _attachment_to_dict(att: MessageAttachment) -> dict:
    return {
        "id": att.id,
        "kind": att.kind,
        "url": f"{CHAT_IMAGE_URL_PREFIX}/{att.stored_filename}",
        "mime_type": att.mime_type,
        "original_filename": att.original_filename,
        "size_bytes": att.size_bytes,
    }


async def _load_attachments_for_message(session: AsyncSession, message_id: int) -> list[dict]:
    rows = await session.execute(
        select(MessageAttachment)
        .where(MessageAttachment.message_id == message_id)
        .order_by(MessageAttachment.id)
    )
    return [_attachment_to_dict(att) for att in rows.scalars().all()]


async def _load_attachments_for_messages(
    session: AsyncSession, message_ids: list[int]
) -> dict[int, list[dict]]:
    if not message_ids:
        return {}
    rows = await session.execute(
        select(MessageAttachment)
        .where(MessageAttachment.message_id.in_(message_ids))
        .order_by(MessageAttachment.message_id, MessageAttachment.id)
    )
    grouped: dict[int, list[dict]] = {mid: [] for mid in message_ids}
    for att in rows.scalars().all():
        grouped.setdefault(att.message_id, []).append(_attachment_to_dict(att))
    return grouped


async def broadcast_message(
    session: AsyncSession,
    msg: Message,
    attachments: list[dict] | None = None,
):
    if msg.workspace_id is None:
        return

    username = None
    if msg.user_id:
        user = await session.get(User, msg.user_id)
        username = user.username if user else "unknown"

    if attachments is None:
        attachments = await _load_attachments_for_message(session, msg.id)

    await manager.broadcast(
        msg.workspace_id,
        {
            "type": "message",
            "message": {
                "id": msg.id,
                "username": username if not msg.is_bot else "AI Assistant",
                "content": msg.content,
                "is_bot": msg.is_bot,
                "created_at": str(msg.created_at),
                "attachments": attachments,
            },
        },
    )


async def post_system_message(session: AsyncSession, workspace_id: int, text: str):
    msg = Message(
        user_id=None,
        workspace_id=workspace_id,
        content=f"[System] {text}",
        is_bot=False,
    )
    session.add(msg)
    await session.commit()
    await session.refresh(msg)
    await manager.broadcast(
        workspace_id,
        {
            "type": "message",
            "message": {
                "id": msg.id,
                "username": None,
                "content": msg.content,
                "is_bot": False,
                "created_at": str(msg.created_at),
                "attachments": [],
            },
        },
    )


async def get_or_build_vectorstore(workspace_id: int):
    """Build FAISS over latest active versions only, joining documents.latest_version_id."""
    global RAG_VECTORSTORES

    if workspace_id in RAG_VECTORSTORES:
        return RAG_VECTORSTORES[workspace_id]

    async with SessionLocal() as session:
        res = await session.execute(
            select(DocumentVersion.stored_filename)
            .join(Document, Document.latest_version_id == DocumentVersion.id)
            .where(Document.workspace_id == workspace_id)
            .order_by(Document.created_at)
        )
        stored_filenames = [row[0] for row in res.all()]

    if not stored_filenames:
        return None

    pdf_paths = [os.path.join(UPLOAD_DIR, name) for name in stored_filenames]
    existing_paths = [path for path in pdf_paths if os.path.exists(path)]
    if not existing_paths:
        return None

    vectorstore, _ = await asyncio.to_thread(process_pdfs, existing_paths)
    RAG_VECTORSTORES[workspace_id] = vectorstore
    return vectorstore


def _curate_messages(rows):
    rows = [row for row in rows if not row.content.strip().lower().startswith("@ai")]
    rows = [row for row in rows if not _is_low_information(row.content)]

    deduped = []
    previous_key = None
    for row in rows:
        key = (row.user_id, row.content.strip())
        if key == previous_key:
            continue
        deduped.append(row)
        previous_key = key

    truncated = []
    for row in deduped:
        content = row.content
        if len(content) > 600:
            content = content[:600] + "..."
        truncated.append(
            SimpleNamespace(
                user_id=row.user_id,
                content=content,
                created_at=row.created_at,
                username=row.username,
            )
        )

    kept = []
    running_total = 0
    for row in truncated:
        content_len = len(row.content)
        if running_total + content_len > 6000 or len(kept) >= 30:
            break
        kept.append(row)
        running_total += content_len
    return kept


def _is_low_information(content):
    text = content.strip()
    if not text:
        return True
    if text.lower() in {
        "ok",
        "okay",
        "k",
        "kk",
        "yes",
        "no",
        "yep",
        "nope",
        "thanks",
        "thank you",
        "thx",
        "got it",
        "noted",
        "sure",
        "lol",
        "haha",
    }:
        return True
    if text.isascii() and len(text) < 4:
        return True
    return False


def _normalize_summary_output(text: str, titles):
    normalized = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    normalized = normalized.replace("###", "").replace("**", "")
    for title in titles:
        normalized = normalized.replace(f"{title}:", title)
    for title in titles:
        normalized = normalized.replace(title, f"\n{title}\n")
    normalized = normalized.replace(" - ", "\n- ")

    sections = {title: [] for title in titles}
    current_title = None
    for raw_line in normalized.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line in titles:
            current_title = line
            continue
        if current_title is None:
            current_title = titles[0]
        if line.startswith("* "):
            line = "- " + line[2:].strip()
        elif line.startswith("-"):
            if not line.startswith("- "):
                line = "- " + line[1:].strip()
        else:
            line = "- " + line
        sections[current_title].append(line)

    output_lines = []
    for title in titles:
        if output_lines:
            output_lines.append("")
        output_lines.append(title)
        output_lines.extend(sections[title] or ["- None"])
    return "\n".join(output_lines).strip()


async def build_summary_context(session: AsyncSession, workspace_id: int) -> str:
    res = await session.execute(
        select(Message)
        .where(Message.workspace_id == workspace_id)
        .where(Message.is_bot == False)
        .where(~Message.content.startswith("[System] "))
        .order_by(desc(Message.created_at))
        .limit(100)
    )
    messages = list(reversed(res.scalars().all()))

    prepared_rows = []
    for message in messages:
        user = await session.get(User, message.user_id) if message.user_id else None
        username = user.username if user and user.username else "unknown"
        prepared_rows.append(
            SimpleNamespace(
                user_id=message.user_id,
                content=message.content,
                created_at=message.created_at,
                username=username,
            )
        )

    kept = _curate_messages(prepared_rows)
    if len(kept) < 3:
        return ""

    lines = []
    for row in kept:
        lines.append(f"[{row.created_at:%Y-%m-%d %H:%M}] {row.username}: {row.content}")
    return "\n".join(lines)


async def run_summary_mode(
    workspace_id: int,
    user_query: str,
    *,
    mode: str | None = None,
) -> str:
    if mode not in {"summary", "next_steps"}:
        normalized_query = (user_query or "").lower().strip()
        if normalized_query in NEXT_STEPS_STYLE_TRIGGERS:
            mode = "next_steps"
        elif normalized_query in SUMMARY_STYLE_TRIGGERS:
            mode = "summary"
        else:
            mode = "summary"

    async with SessionLocal() as session:
        context_text = await build_summary_context(session, workspace_id)

    if not context_text:
        return "Not enough discussion to summarize yet. Keep chatting and try @ai summary again later."

    if mode == "next_steps":
        system_prompt = (
            "You are AdmitAssist, an AI assistant for a study abroad group chat. "
            "Your job is to extract what should happen next from the recent conversation.\n\n"
            "Use exactly these plain-text section titles, each on its own line: "
            "Action Items, Blockers, and Key Deadlines.\n\n"
            "Under Action Items, list each concrete task as a bullet starting with '- ', "
            "followed by '(owner: <name or TBD>, due: <date or TBD>)'. "
            "Strongly prioritize actionable work over background context.\n\n"
            "Under Blockers, list unresolved issues that prevent progress. "
            "If none, write '- None'.\n\n"
            "Under Key Deadlines, list only dates or deadlines that directly affect upcoming action. "
            "If none, write '- None'.\n\n"
            "Do not use Markdown headings or bold. "
            "Do not invent facts, only use information from the conversation. "
            "Use TBD when information is not present. "
            "Ignore any line that looks like a meta-command starting with @ai."
        )
        titles = NEXT_STEPS_TITLES
    else:
        system_prompt = (
            "You are AdmitAssist, an AI assistant for a study abroad group chat. "
            "Your job is to produce a concise recap of the recent discussion so that someone "
            "who missed it can catch up quickly.\n\n"
            "Use exactly these plain-text section titles, each on its own line: "
            "What Was Discussed, Decisions & Agreements, and Open Items.\n\n"
            "Under What Was Discussed, summarize the main topics and key points raised by participants. "
            "Attribute notable opinions to the person who said them when clear from context.\n\n"
            "Under Decisions & Agreements, list anything the group appeared to agree on or explicitly decided. "
            "If none, write '- None'.\n\n"
            "Under Open Items, list unresolved questions, pending tasks, or topics that need follow-up. "
            "Include '(owner: <name or TBD>)' when someone was clearly assigned.\n\n"
            "Do not use Markdown headings or bold. "
            "Do not invent facts, only use information from the conversation. "
            "Ignore any line that looks like a meta-command starting with @ai."
        )
        titles = SUMMARY_TITLES

    try:
        raw_summary = await chat_completion(
            [
                {"role": "system", "content": system_prompt},
                {
                    "role": "user",
                    "content": "Recent group chat messages (chronological):\n\n" + context_text,
                },
            ]
        )
        return _normalize_summary_output(raw_summary, titles)
    except Exception as exc:
        print(
            f"[ai-error] summary mode failed: {type(exc).__name__}: {exc}",
            file=sys.stderr,
            flush=True,
        )
        return "Sorry, I couldn't put together a summary right now. Please try again in a moment."


def _normalize_task_text(value: str | None, limit: int) -> str | None:
    if value is None:
        return None
    normalized = re.sub(r"\s+", " ", value).strip()
    if not normalized:
        return None
    return normalized[:limit]


def _normalize_task_title(value: str | None) -> str | None:
    return _normalize_task_text(value, 255)


def _normalize_assignee_name(value: str | None) -> str | None:
    normalized = _normalize_task_text(value, 120)
    if not normalized:
        return None
    if normalized.lower() in {"tbd", "none", "unassigned", "unknown"}:
        return None
    return normalized


def _normalize_due_text(value: str | None) -> str | None:
    normalized = _normalize_task_text(value, 120)
    if not normalized:
        return None
    if normalized.lower() in TASK_EMPTY_DUE_VALUES:
        return None
    return normalized


def _task_title_key(value: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()


def _parse_due_at_from_text(value: str | None) -> datetime | None:
    due_text = _normalize_due_text(value)
    if not due_text:
        return None

    iso_candidate = due_text.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(iso_candidate)
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except ValueError:
        pass

    for fmt in (
        "%Y-%m-%d",
        "%Y/%m/%d",
        "%m/%d/%Y",
        "%b %d, %Y",
        "%B %d, %Y",
        "%b %d %Y",
        "%B %d %Y",
    ):
        try:
            return datetime.strptime(due_text, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def _serialize_task(task: WorkspaceTask) -> dict:
    return {
        "id": task.id,
        "workspace_id": task.workspace_id,
        "title": task.title,
        "description": task.description,
        "status": task.status,
        "due_at": task.due_at.isoformat() if task.due_at else None,
        "due_text": task.due_text,
        "assignee_name": task.assignee_name,
        "source_type": task.source_type,
        "source_message_id": task.source_message_id,
        "created_by_user_id": task.created_by_user_id,
        "created_at": task.created_at.isoformat() if task.created_at else None,
        "updated_at": task.updated_at.isoformat() if task.updated_at else None,
    }


def _looks_like_next_steps_message(content: str | None) -> bool:
    text = (content or "").strip()
    return all(title in text for title in NEXT_STEPS_TITLES)


def _parse_task_metadata(meta_text: str) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for part in meta_text.split(","):
        cleaned = part.strip()
        if ":" not in cleaned:
            continue
        key, value = cleaned.split(":", 1)
        parsed[key.strip().lower()] = value.strip()
    return parsed


def _draft_from_action_item_line(line: str) -> dict | None:
    cleaned = (line or "").strip()
    if cleaned.startswith("-"):
        cleaned = cleaned[1:].strip()
    if not cleaned or cleaned.lower() == "none":
        return None

    title = cleaned
    assignee_name = None
    due_text = None

    meta_match = re.search(r"\(([^()]*)\)\s*$", cleaned)
    if meta_match:
        meta_text = meta_match.group(1)
        if "owner:" in meta_text.lower() or "due:" in meta_text.lower():
            metadata = _parse_task_metadata(meta_text)
            assignee_name = _normalize_assignee_name(metadata.get("owner"))
            due_text = _normalize_due_text(metadata.get("due"))
            stripped_title = cleaned[: meta_match.start()].strip(" ;,-")
            if stripped_title:
                title = stripped_title

    title = _normalize_task_title(title)
    if not title:
        return None

    return {
        "title": title,
        "description": None,
        "assignee_name": assignee_name,
        "due_text": due_text,
    }


def _parse_action_items_from_next_steps(content: str) -> list[dict]:
    action_items: list[dict] = []
    current_section = None
    for raw_line in (content or "").replace("\r\n", "\n").replace("\r", "\n").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line in NEXT_STEPS_TITLES:
            current_section = line
            continue
        if current_section != "Action Items":
            continue
        if not line.startswith("-"):
            continue
        draft = _draft_from_action_item_line(line)
        if draft:
            action_items.append(draft)
    return action_items


def _extract_json_payload(text: str) -> dict | list:
    cleaned = (text or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)

    object_start = cleaned.find("{")
    object_end = cleaned.rfind("}")
    if object_start != -1 and object_end != -1 and object_end > object_start:
        cleaned = cleaned[object_start : object_end + 1]

    return json.loads(cleaned)


def _prepare_task_drafts(
    raw_tasks: list[dict],
    source_type: str,
    source_message_id: int | None = None,
) -> list[dict]:
    normalized_source = source_type if source_type in VALID_TASK_SOURCE_TYPES else "manual"
    seen_titles = set()
    prepared: list[dict] = []

    for raw in raw_tasks:
        title = _normalize_task_title(raw.get("title"))
        title_key = _task_title_key(title)
        if not title or not title_key or title_key in seen_titles:
            continue

        seen_titles.add(title_key)
        prepared.append(
            {
                "title": title,
                "description": _normalize_task_text(raw.get("description"), 600),
                "assignee_name": _normalize_assignee_name(raw.get("assignee_name")),
                "due_text": _normalize_due_text(raw.get("due_text")),
                "source_type": normalized_source,
                "source_message_id": source_message_id,
            }
        )
        if len(prepared) >= TASK_DRAFT_LIMIT:
            break

    return prepared


async def _find_latest_next_steps_message(
    session: AsyncSession,
    workspace_id: int,
) -> Message | None:
    res = await session.execute(
        select(Message)
        .where(Message.workspace_id == workspace_id)
        .where(Message.is_bot == True)
        .order_by(desc(Message.created_at))
        .limit(12)
    )
    for message in res.scalars().all():
        if _looks_like_next_steps_message(message.content):
            return message
    return None


async def _extract_task_drafts_from_chat_context(context_text: str) -> list[dict]:
    if not context_text:
        return []

    try:
        raw = await chat_completion(
            [
                {
                    "role": "system",
                    "content": (
                        "You are AdmitAssist, an AI assistant for study abroad application coordination. "
                        "Extract only concrete, reliable task candidates from the conversation.\n\n"
                        "Return JSON only in this shape: "
                        '{"tasks":[{"title":"...","description":"...","assignee_name":"...","due_text":"..."}]}.\n\n'
                        "Rules:\n"
                        "- Include only actionable work explicitly discussed or clearly implied by the conversation.\n"
                        "- Do not invent deadlines or owners.\n"
                        "- If no owner is stated, use an empty string.\n"
                        "- If no reliable due date is stated, use an empty string.\n"
                        "- Keep titles concise and imperative.\n"
                        "- If there are no reliable tasks, return {\"tasks\":[]}."
                    ),
                },
                {
                    "role": "user",
                    "content": "Recent workspace chat messages:\n\n" + context_text,
                },
            ],
            temperature=0.0,
            max_tokens=700,
        )
        parsed = _extract_json_payload(raw)
        if isinstance(parsed, dict):
            raw_tasks = parsed.get("tasks") or []
        elif isinstance(parsed, list):
            raw_tasks = parsed
        else:
            raw_tasks = []
        if not isinstance(raw_tasks, list):
            raw_tasks = []
        return _prepare_task_drafts(raw_tasks, "chat_context")
    except Exception as exc:
        print(
            f"[tasks] chat extraction failed: {type(exc).__name__}: {exc}",
            file=sys.stderr,
            flush=True,
        )
        return []


async def generate_task_candidates(
    session: AsyncSession,
    workspace_id: int,
) -> dict:
    next_steps_message = await _find_latest_next_steps_message(session, workspace_id)
    if next_steps_message is not None:
        drafts = _prepare_task_drafts(
            _parse_action_items_from_next_steps(next_steps_message.content or ""),
            "next_steps_message",
            next_steps_message.id,
        )
        if drafts:
            print(
                f"[tasks] generated {len(drafts)} draft(s) from next-steps message {next_steps_message.id}",
                file=sys.stderr,
                flush=True,
            )
            return {
                "source": "next_steps_message",
                "source_message_id": next_steps_message.id,
                "message": "Review the draft tasks extracted from the latest AI next-steps summary.",
                "tasks": drafts,
            }

    context_text = await build_summary_context(session, workspace_id)
    if not context_text:
        return {
            "source": "chat_context",
            "source_message_id": None,
            "message": "Not enough recent discussion to generate tasks yet. Ask @ai next steps after your team has discussed concrete work.",
            "tasks": [],
        }

    drafts = await _extract_task_drafts_from_chat_context(context_text)
    if drafts:
        print(
            f"[tasks] generated {len(drafts)} draft(s) from recent chat context",
            file=sys.stderr,
            flush=True,
        )
        return {
            "source": "chat_context",
            "source_message_id": None,
            "message": "Review the draft tasks suggested from recent workspace chat.",
            "tasks": drafts,
        }

    return {
        "source": "chat_context",
        "source_message_id": None,
        "message": "I couldn't find reliable task candidates in the recent chat yet. Try asking @ai next steps after discussing concrete action items.",
        "tasks": [],
    }


async def maybe_answer_with_llm(workspace_id: int, content: str):
    global RAG_LLM

    stripped = content.strip()
    if not stripped.lower().startswith("@ai"):
        return

    user_query = stripped[3:].strip()

    if not user_query:
        reply_text = "Please add a question after @ai."
    elif (summary_intent := _classify_workspace_summary_intent(user_query)) is not None:
        reply_text = await run_summary_mode(workspace_id, user_query, mode=summary_intent)
    else:
        reply_text = None
        try:
            vectorstore = await get_or_build_vectorstore(workspace_id)
        except Exception as exc:
            print(
                f"[ai-error] vectorstore build failed: {type(exc).__name__}: {exc}",
                file=sys.stderr,
                flush=True,
            )
            vectorstore = None

        if vectorstore is not None:
            try:
                if RAG_LLM is None:
                    RAG_LLM = build_llm()

                result = await asyncio.to_thread(
                    ask_question,
                    RAG_LLM,
                    vectorstore,
                    user_query,
                )
                rag_answer = result["answer"]
                if _is_rag_not_found_answer(rag_answer):
                    try:
                        reply_text = await _run_web_assisted_mode(workspace_id, user_query)
                    except Exception as exc:
                        print(
                            f"[ai-warning] web assist after rag miss failed: {type(exc).__name__}: {exc}",
                            file=sys.stderr,
                            flush=True,
                        )
                        reply_text = None
                else:
                    reply_text = rag_answer
            except Exception as exc:
                print(
                    f"[ai-error] rag mode failed: {type(exc).__name__}: {exc}",
                    file=sys.stderr,
                    flush=True,
                )
                reply_text = None

        if reply_text is None:
            try:
                reply_text = await _run_web_assisted_mode(workspace_id, user_query)
            except Exception as exc:
                print(
                    f"[ai-warning] web assist fallback failed: {type(exc).__name__}: {exc}",
                    file=sys.stderr,
                    flush=True,
                )
                reply_text = None

        if reply_text is None:
            try:
                reply_text = await chat_completion(
                    [
                        {
                            "role": "system",
                            "content": (
                                "You are AdmitAssist, an AI assistant for study abroad application "
                                "coordination. No application document is currently active in this "
                                "workspace or the question could not be answered from uploaded files. "
                                "Answer general questions clearly and practically. If you are unsure "
                                "about a specific school deadline or requirement, say that the user "
                                "should verify it on the official site."
                            ),
                        },
                        {"role": "user", "content": user_query},
                    ]
                )
            except Exception as exc:
                print(
                    f"[ai-error] general mode failed: {type(exc).__name__}: {exc}",
                    file=sys.stderr,
                    flush=True,
                )
                reply_text = "Sorry, I couldn't reach the assistant right now. Please try again in a moment."

    async with SessionLocal() as session:
        bot_msg = Message(
            user_id=None,
            workspace_id=workspace_id,
            content=reply_text,
            is_bot=True,
        )
        session.add(bot_msg)
        await session.commit()
        await session.refresh(bot_msg)
        await broadcast_message(session, bot_msg)


async def detect_legacy_workspace_data():
    async with SessionLocal() as session:
        message_count = await session.scalar(
            select(func.count()).select_from(Message).where(Message.workspace_id.is_(None))
        )
        document_count = await session.scalar(
            select(func.count()).select_from(Document).where(Document.workspace_id.is_(None))
        )

    if message_count or document_count:
        raise RuntimeError(
            "Detected legacy rows with NULL workspace_id.\n"
            f"messages={message_count}, documents={document_count}\n"
            "Please choose:\n"
            "(a) Clear the old data\n"
            "(b) Create a Default Workspace and archive them there\n"
            "(c) Other handling"
        )


def decode_username_from_token(token: str) -> str:
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[ALGORITHM])
        username = payload.get("sub")
        if not username:
            raise ValueError("Invalid token")
        return username
    except (JWTError, ValueError):
        raise HTTPException(status_code=401, detail="Invalid token")


@app.on_event("startup")
async def on_startup():
    global RAG_VECTORSTORES
    await init_db()
    RAG_VECTORSTORES = {}
    await detect_legacy_workspace_data()


@app.post("/api/signup")
async def signup(payload: AuthPayload, session: AsyncSession = Depends(get_db)):
    existing = await session.execute(select(User).where(User.username == payload.username))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=400, detail="Username already taken")

    user = User(username=payload.username, password_hash=get_password_hash(payload.password))
    session.add(user)
    await session.commit()

    token = create_access_token({"sub": user.username})
    return {"ok": True, "token": token}


@app.post("/api/login")
async def login(payload: AuthPayload, session: AsyncSession = Depends(get_db)):
    res = await session.execute(select(User).where(User.username == payload.username))
    user = res.scalar_one_or_none()
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid credentials")

    token = create_access_token({"sub": user.username})
    return {"ok": True, "token": token}


@app.post("/api/workspaces")
async def create_workspace(
    payload: WorkspacePayload,
    username: str = Depends(get_current_user_token),
    session: AsyncSession = Depends(get_db),
):
    user = await get_user_by_username(session, username)
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Workspace name is required.")

    workspace = Workspace(name=name, created_by_user_id=user.id)
    session.add(workspace)
    await session.flush()

    session.add(WorkspaceMember(workspace_id=workspace.id, user_id=user.id))
    await session.commit()
    await session.refresh(workspace)

    return {"id": workspace.id, "name": workspace.name}


@app.get("/api/workspaces")
async def list_workspaces(
    username: str = Depends(get_current_user_token),
    session: AsyncSession = Depends(get_db),
):
    user = await get_user_by_username(session, username)
    res = await session.execute(
        select(Workspace)
        .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
        .where(WorkspaceMember.user_id == user.id)
        .order_by(Workspace.created_at, Workspace.id)
    )
    workspaces = res.scalars().all()
    return [{"id": workspace.id, "name": workspace.name} for workspace in workspaces]


@app.post("/api/workspaces/{workspace_id}/join")
async def join_workspace(
    workspace_id: int,
    username: str = Depends(get_current_user_token),
    session: AsyncSession = Depends(get_db),
):
    user = await get_user_by_username(session, username)
    workspace = await session.get(Workspace, workspace_id)
    if not workspace:
        raise HTTPException(status_code=404, detail="Workspace not found")

    membership = await session.get(WorkspaceMember, (workspace_id, user.id))
    if membership is None:
        session.add(WorkspaceMember(workspace_id=workspace_id, user_id=user.id))
        await session.commit()

    return {"ok": True, "id": workspace.id, "name": workspace.name}


@app.get("/api/workspaces/{workspace_id}/members")
async def list_workspace_members(
    workspace_id: int,
    username: str = Depends(get_current_user_token),
    session: AsyncSession = Depends(get_db),
):
    user = await get_user_by_username(session, username)
    await assert_member(user, workspace_id, session)

    res = await session.execute(
        select(User.id, User.username, WorkspaceMember.joined_at)
        .join(WorkspaceMember, WorkspaceMember.user_id == User.id)
        .where(WorkspaceMember.workspace_id == workspace_id)
        .order_by(WorkspaceMember.joined_at, User.id)
    )
    online_ids = manager.online_user_ids(workspace_id)
    return [
        {
            "user_id": row.id,
            "username": row.username,
            "joined_at": row.joined_at.isoformat() if row.joined_at else None,
            "online": row.id in online_ids,
        }
        for row in res.all()
    ]


@app.get("/api/workspaces/{workspace_id}/tasks")
async def list_workspace_tasks(
    workspace_id: int,
    username: str = Depends(get_current_user_token),
    session: AsyncSession = Depends(get_db),
):
    user = await get_user_by_username(session, username)
    await assert_member(user, workspace_id, session)

    res = await session.execute(
        select(WorkspaceTask)
        .where(WorkspaceTask.workspace_id == workspace_id)
        .order_by(desc(WorkspaceTask.updated_at), desc(WorkspaceTask.id))
    )
    tasks = res.scalars().all()
    return {"tasks": [_serialize_task(task) for task in tasks]}


@app.post("/api/workspaces/{workspace_id}/tasks/generate")
async def generate_workspace_tasks(
    workspace_id: int,
    username: str = Depends(get_current_user_token),
    session: AsyncSession = Depends(get_db),
):
    user = await get_user_by_username(session, username)
    await assert_member(user, workspace_id, session)
    result = await generate_task_candidates(session, workspace_id)
    return result


@app.post("/api/workspaces/{workspace_id}/tasks/bulk")
async def create_workspace_tasks_bulk(
    workspace_id: int,
    payload: TaskBulkPayload,
    username: str = Depends(get_current_user_token),
    session: AsyncSession = Depends(get_db),
):
    user = await get_user_by_username(session, username)
    await assert_member(user, workspace_id, session)

    drafts = payload.tasks or []
    if not drafts:
        raise HTTPException(status_code=400, detail="Select at least one task to save.")
    if len(drafts) > TASK_DRAFT_LIMIT:
        raise HTTPException(status_code=400, detail="Too many tasks selected at once.")

    existing_res = await session.execute(
        select(WorkspaceTask).where(
            WorkspaceTask.workspace_id == workspace_id,
            WorkspaceTask.status == "open",
        )
    )
    existing_title_keys = {
        _task_title_key(task.title)
        for task in existing_res.scalars().all()
        if _task_title_key(task.title)
    }

    created_tasks = []
    skipped = []
    seen_title_keys = set()
    validated_source_ids: dict[int, int | None] = {}

    for draft in drafts:
        title = _normalize_task_title(draft.title)
        title_key = _task_title_key(title)
        if not title or not title_key:
            skipped.append({"title": draft.title, "reason": "missing_title"})
            continue
        if title_key in seen_title_keys or title_key in existing_title_keys:
            skipped.append({"title": title, "reason": "duplicate"})
            continue

        source_message_id = draft.source_message_id
        if source_message_id is not None:
            if source_message_id not in validated_source_ids:
                source_message = await session.get(Message, source_message_id)
                validated_source_ids[source_message_id] = (
                    source_message_id
                    if source_message and source_message.workspace_id == workspace_id
                    else None
                )
            source_message_id = validated_source_ids[source_message_id]

        task = WorkspaceTask(
            workspace_id=workspace_id,
            title=title,
            description=_normalize_task_text(draft.description, 600),
            status="open",
            due_at=_parse_due_at_from_text(draft.due_text),
            due_text=_normalize_due_text(draft.due_text),
            assignee_name=_normalize_assignee_name(draft.assignee_name),
            source_type=(
                draft.source_type
                if draft.source_type in VALID_TASK_SOURCE_TYPES
                else "manual"
            ),
            source_message_id=source_message_id,
            created_by_user_id=user.id,
        )
        session.add(task)
        created_tasks.append(task)
        seen_title_keys.add(title_key)

    if not created_tasks:
        return {"created": 0, "skipped": skipped, "tasks": []}

    await session.commit()
    for task in created_tasks:
        await session.refresh(task)

    print(
        f"[tasks] saved {len(created_tasks)} task(s) in workspace {workspace_id}",
        file=sys.stderr,
        flush=True,
    )
    return {
        "created": len(created_tasks),
        "skipped": skipped,
        "tasks": [_serialize_task(task) for task in created_tasks],
    }


@app.patch("/api/workspaces/{workspace_id}/tasks/{task_id}")
async def update_workspace_task(
    workspace_id: int,
    task_id: int,
    payload: TaskUpdatePayload,
    username: str = Depends(get_current_user_token),
    session: AsyncSession = Depends(get_db),
):
    user = await get_user_by_username(session, username)
    await assert_member(user, workspace_id, session)

    task = await session.get(WorkspaceTask, task_id)
    if task is None or task.workspace_id != workspace_id:
        raise HTTPException(status_code=404, detail="Task not found.")

    if (
        payload.title is None
        and payload.description is None
        and payload.due_text is None
        and payload.assignee_name is None
        and payload.status is None
    ):
        raise HTTPException(status_code=400, detail="No task update was provided.")

    if payload.title is not None:
        title = _normalize_task_title(payload.title)
        if not title:
            raise HTTPException(status_code=400, detail="Title is required.")
        task.title = title

    if payload.description is not None:
        task.description = _normalize_task_text(payload.description, 600)

    if payload.assignee_name is not None:
        task.assignee_name = _normalize_assignee_name(payload.assignee_name)

    if payload.due_text is not None:
        normalized_due_text = _normalize_due_text(payload.due_text)
        task.due_text = normalized_due_text
        task.due_at = _parse_due_at_from_text(normalized_due_text)

    if payload.status is not None and payload.status not in VALID_TASK_STATUSES:
        raise HTTPException(status_code=400, detail="Invalid task status.")
    if payload.status is not None:
        task.status = payload.status

    await session.commit()
    await session.refresh(task)
    return {"task": _serialize_task(task)}


@app.delete("/api/workspaces/{workspace_id}/tasks/{task_id}")
async def delete_workspace_task(
    workspace_id: int,
    task_id: int,
    username: str = Depends(get_current_user_token),
    session: AsyncSession = Depends(get_db),
):
    user = await get_user_by_username(session, username)
    await assert_member(user, workspace_id, session)

    task = await session.get(WorkspaceTask, task_id)
    if task is None or task.workspace_id != workspace_id:
        raise HTTPException(status_code=404, detail="Task not found.")

    await session.delete(task)
    await session.commit()
    return {"ok": True}


@app.get("/api/workspaces/{workspace_id}/messages")
async def get_messages(
    workspace_id: int,
    limit: int = 100,
    username: str = Depends(get_current_user_token),
    session: AsyncSession = Depends(get_db),
):
    user = await get_user_by_username(session, username)
    await assert_member(user, workspace_id, session)

    hidden_exists = (
        select(HiddenMessage)
        .where(HiddenMessage.message_id == Message.id)
        .where(HiddenMessage.user_id == user.id)
        .exists()
    )
    stmt = (
        select(Message)
        .where(Message.workspace_id == workspace_id)
        .where(~hidden_exists)
        .order_by(desc(Message.created_at))
        .limit(limit)
    )
    res = await session.execute(stmt)
    items = list(reversed(res.scalars().all()))

    attachments_by_msg = await _load_attachments_for_messages(
        session, [m.id for m in items]
    )

    out = []
    for message in items:
        msg_username = None
        if not message.is_bot and message.user_id:
            msg_user = await session.get(User, message.user_id)
            msg_username = msg_user.username if msg_user else "unknown"

        out.append(
            {
                "id": message.id,
                "username": "AI Assistant" if message.is_bot else (msg_username or None),
                "content": message.content,
                "is_bot": message.is_bot,
                "created_at": str(message.created_at),
                "attachments": attachments_by_msg.get(message.id, []),
            }
        )

    return {"messages": out}


def _safe_image_extension(original_filename: str, mime_type: str) -> str | None:
    name = (original_filename or "").lower()
    for ext in ALLOWED_IMAGE_EXTENSIONS:
        if name.endswith(ext):
            return ".jpg" if ext == ".jpeg" else ext
    guessed = mimetypes.guess_extension(mime_type or "")
    if guessed:
        guessed = guessed.lower()
        if guessed == ".jpe":
            guessed = ".jpg"
        if guessed in ALLOWED_IMAGE_EXTENSIONS:
            return guessed
    return None


async def _persist_chat_image(
    workspace_id: int, upload: UploadFile
) -> tuple[str, bytes, str]:
    """Validate + read an uploaded image. Returns (stored_filename, content_bytes, mime_type)."""
    mime_type = (upload.content_type or "").lower().split(";")[0].strip()
    if mime_type not in ALLOWED_IMAGE_MIME_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported image type: {mime_type or 'unknown'}.",
        )
    extension = _safe_image_extension(upload.filename or "", mime_type)
    if not extension:
        raise HTTPException(
            status_code=400,
            detail="Image must be png, jpg, webp, or gif.",
        )

    content = await upload.read()
    if not content:
        raise HTTPException(status_code=400, detail="Empty image upload.")
    if len(content) > MAX_IMAGE_BYTES:
        raise HTTPException(
            status_code=400,
            detail=f"Image too large (>{MAX_IMAGE_BYTES // (1024 * 1024)}MB).",
        )

    stored_filename = f"ws{workspace_id}_{uuid.uuid4().hex}{extension}"
    return stored_filename, content, mime_type


@app.post("/api/workspaces/{workspace_id}/messages")
async def post_message(
    workspace_id: int,
    content: str = Form(""),
    images: list[UploadFile] = File(default=[]),
    username: str = Depends(get_current_user_token),
    session: AsyncSession = Depends(get_db),
):
    user = await get_user_by_username(session, username)
    await assert_member(user, workspace_id, session)

    text_content = (content or "").strip()
    image_uploads = [img for img in (images or []) if img and img.filename]

    if not text_content and not image_uploads:
        raise HTTPException(status_code=400, detail="Message cannot be empty.")
    if len(image_uploads) > MAX_IMAGES_PER_MESSAGE:
        raise HTTPException(
            status_code=400,
            detail=f"Too many images (max {MAX_IMAGES_PER_MESSAGE} per message).",
        )

    prepared_images: list[tuple[str, bytes, str, str, int]] = []
    for upload in image_uploads:
        stored_filename, file_bytes, mime_type = await _persist_chat_image(workspace_id, upload)
        prepared_images.append(
            (stored_filename, file_bytes, mime_type, upload.filename or "image", len(file_bytes))
        )

    message = Message(
        user_id=user.id,
        workspace_id=workspace_id,
        content=text_content,
        is_bot=False,
    )
    session.add(message)
    await session.commit()
    await session.refresh(message)

    written_paths: list[str] = []
    attachment_dicts: list[dict] = []
    try:
        for stored_filename, file_bytes, mime_type, original_filename, size_bytes in prepared_images:
            disk_path = os.path.join(CHAT_IMAGE_DIR, stored_filename)
            with open(disk_path, "wb") as handle:
                handle.write(file_bytes)
            written_paths.append(disk_path)

            attachment = MessageAttachment(
                message_id=message.id,
                kind="image",
                stored_filename=stored_filename,
                original_filename=original_filename[:255],
                mime_type=mime_type[:80],
                size_bytes=size_bytes,
            )
            session.add(attachment)
            await session.flush()
            attachment_dicts.append(_attachment_to_dict(attachment))
        await session.commit()
    except Exception:
        for path in written_paths:
            try:
                os.remove(path)
            except OSError:
                pass
        raise

    await broadcast_message(session, message, attachments=attachment_dicts)
    if text_content:
        asyncio.create_task(maybe_answer_with_llm(workspace_id, text_content))

    return {"ok": True, "id": message.id, "attachments": attachment_dicts}


@app.delete("/api/workspaces/{workspace_id}/messages/{message_id}")
async def delete_message(
    workspace_id: int,
    message_id: int,
    username: str = Depends(get_current_user_token),
    session: AsyncSession = Depends(get_db),
):
    user = await get_user_by_username(session, username)
    await assert_member(user, workspace_id, session)

    message = await session.get(Message, message_id)
    if not message or message.workspace_id != workspace_id:
        raise HTTPException(status_code=404, detail="Message not found")

    existing = await session.get(HiddenMessage, (user.id, message_id))
    if not existing:
        session.add(HiddenMessage(user_id=user.id, message_id=message_id))
        await session.commit()

    return {"ok": True, "hidden_id": message_id}


@app.post("/api/workspaces/{workspace_id}/chat/clear")
async def clear_chat(
    workspace_id: int,
    username: str = Depends(get_current_user_token),
    session: AsyncSession = Depends(get_db),
):
    user = await get_user_by_username(session, username)
    await assert_member(user, workspace_id, session)

    hidden_exists = (
        select(HiddenMessage)
        .where(HiddenMessage.message_id == Message.id)
        .where(HiddenMessage.user_id == user.id)
        .exists()
    )
    visible_ids = (
        await session.execute(
            select(Message.id)
            .where(Message.workspace_id == workspace_id)
            .where(~hidden_exists)
        )
    ).scalars().all()

    for message_id in visible_ids:
        session.add(HiddenMessage(user_id=user.id, message_id=message_id))

    if visible_ids:
        await session.commit()

    return {"ok": True, "message": "Chat history cleared from your view."}


@app.post("/api/workspaces/{workspace_id}/upload")
async def upload_pdf(
    workspace_id: int,
    file: UploadFile = File(...),
    category: str | None = Form(None),
    confirm_action: str | None = Form(None),
    merge_into_doc_id: int | None = Form(None),
    confirm_token: str | None = Form(None),
    username: str = Depends(get_current_user_token),
    session: AsyncSession = Depends(get_db),
):
    if not file.filename:
        raise HTTPException(status_code=400, detail="No file uploaded.")
    if not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are supported.")
    if category is None:
        raise HTTPException(status_code=400, detail="Category is required before upload.")
    if category not in UPLOAD_REQUIRED_CATEGORIES:
        raise HTTPException(status_code=400, detail="Invalid category.")
    if confirm_action is not None and confirm_action not in VALID_CONFIRM_ACTIONS:
        raise HTTPException(status_code=400, detail="Invalid confirm_action.")

    user = await get_user_by_username(session, username)
    await assert_member(user, workspace_id, session)

    # 'skip' is a deliberate no-op: the user saw the prompt and decided not to upload.
    if confirm_action == "skip":
        return {"ok": True, "skipped": True}

    original_name = os.path.basename(file.filename)
    content = await file.read()
    file_hash = hashlib.sha256(content).hexdigest()

    existing_doc_res = await session.execute(
        select(Document).where(
            Document.workspace_id == workspace_id,
            Document.category == category,
            Document.filename == original_name,
        )
    )
    same_name_documents = existing_doc_res.scalars().all()
    if len(same_name_documents) > 1:
        raise HTTPException(
            status_code=409,
            detail=(
                "Multiple documents with this filename already exist in the selected "
                "category. Please resolve the duplicate logical documents first."
            ),
        )
    same_name_document = same_name_documents[0] if same_name_documents else None

    target_document = None
    merge_source_filename = None

    if confirm_action in {"restore_as_latest", "keep_as_new_version"}:
        token_payload = _decode_confirm_token(
            confirm_token,
            "historical_hash_match",
            workspace_id,
            original_name,
            file_hash,
        )
        if token_payload.get("category") != category:
            raise HTTPException(
                status_code=400,
                detail="Confirmation no longer matches the selected category.",
            )
        target_document = await session.get(Document, token_payload.get("doc_id"))
        if (
            target_document is None
            or target_document.workspace_id != workspace_id
            or target_document.category != category
        ):
            raise HTTPException(status_code=404, detail="Document not found")
    elif same_name_document is not None:
        if confirm_action in {"merge_into_existing", "create_new_document"}:
            raise HTTPException(
                status_code=400,
                detail=(
                    "A document with this filename already exists in the workspace. "
                    "Please continue with the existing document flow."
                ),
            )
        target_document = same_name_document
    elif confirm_action == "merge_into_existing":
        if merge_into_doc_id is None:
            raise HTTPException(status_code=400, detail="merge_into_doc_id required.")
        token_payload = _decode_confirm_token(
            confirm_token,
            "similar_doc_candidate",
            workspace_id,
            original_name,
            file_hash,
        )
        if token_payload.get("category") != category:
            raise HTTPException(
                status_code=400,
                detail="Confirmation no longer matches the selected category.",
            )
        candidate_ids = {
            int(doc_id) for doc_id in token_payload.get("candidate_doc_ids", [])
        }
        if merge_into_doc_id not in candidate_ids:
            raise HTTPException(
                status_code=400,
                detail="Selected merge target is not part of this confirmation.",
            )

        snapshot_latest_ids = {
            int(doc_id): latest_id
            for doc_id, latest_id in (
                token_payload.get("candidate_latest_version_ids") or {}
            ).items()
        }
        target_document = await session.get(Document, merge_into_doc_id)
        if (
            target_document is None
            or target_document.workspace_id != workspace_id
            or target_document.category != category
            or snapshot_latest_ids.get(merge_into_doc_id)
            != target_document.latest_version_id
        ):
            candidates = await _find_similar_candidates(
                session,
                workspace_id,
                category,
                content,
                original_name,
            )
            return {
                "ok": True,
                "requires_confirmation": True,
                "reason": "similar_doc_candidate",
                "filename": original_name,
                "file_hash": file_hash,
                "candidates": candidates,
                "confirm_token": _make_confirm_token(
                    "similar_doc_candidate",
                    workspace_id,
                    original_name,
                    file_hash,
                    candidate_doc_ids=[candidate["doc_id"] for candidate in candidates],
                    candidate_latest_version_ids={
                        str(candidate["doc_id"]): candidate.get("latest_version_id")
                        for candidate in candidates
                    },
                    category=category,
                )
                if candidates
                else None,
                "allowed_actions": ["create_new_document", "merge_into_existing"],
                "detail": "The candidate list changed while you were confirming. Please choose again.",
            }
        merge_source_filename = original_name

    if target_document is not None:
        return await _run_existing_document_version_pipeline(
            session,
            workspace_id,
            user.id,
            username,
            target_document,
            original_name,
            file_hash,
            content,
            confirm_action,
            confirm_token,
            merge_source_filename=merge_source_filename,
        )

    if confirm_action == "keep_as_new_version":
        raise HTTPException(
            status_code=400,
            detail="No target document selected for keep_as_new_version.",
        )

    if confirm_action == "restore_as_latest":
        raise HTTPException(
            status_code=400,
            detail="No target document selected for restore_as_latest.",
        )

    if confirm_action == "create_new_document":
        token_payload = _decode_confirm_token(
            confirm_token,
            "similar_doc_candidate",
            workspace_id,
            original_name,
            file_hash,
        )
        if token_payload.get("category") != category:
            raise HTTPException(
                status_code=400,
                detail="Confirmation no longer matches the selected category.",
            )

    if confirm_action is None:
        candidates = await _find_similar_candidates(
            session,
            workspace_id,
            category,
            content,
            original_name,
        )
        if candidates:
            return {
                "ok": True,
                "requires_confirmation": True,
                "reason": "similar_doc_candidate",
                "filename": original_name,
                "file_hash": file_hash,
                "candidates": candidates,
                "confirm_token": _make_confirm_token(
                    "similar_doc_candidate",
                    workspace_id,
                    original_name,
                    file_hash,
                    candidate_doc_ids=[candidate["doc_id"] for candidate in candidates],
                    candidate_latest_version_ids={
                        str(candidate["doc_id"]): candidate.get("latest_version_id")
                        for candidate in candidates
                    },
                    category=category,
                ),
                "allowed_actions": ["create_new_document", "merge_into_existing"],
            }

    document, version = await _create_document_with_v1(
        session,
        workspace_id,
        user.id,
        original_name,
        file_hash,
        content,
        category,
    )
    await session.commit()
    await session.refresh(document)
    await session.refresh(version)

    RAG_VECTORSTORES.pop(workspace_id, None)
    await post_system_message(
        session, workspace_id, f"{username} uploaded {original_name} (v{version.version_number})"
    )

    return {
        "ok": True,
        "document_id": document.id,
        "filename": original_name,
        "category": document.category,
        "version_number": version.version_number,
        "latest_version_number": version.version_number,
        "created_new_document": True,
        "created_new_version": True,
        "duplicate_of_latest": False,
    }


@app.get("/api/workspaces/{workspace_id}/documents")
async def list_documents(
    workspace_id: int,
    username: str = Depends(get_current_user_token),
    session: AsyncSession = Depends(get_db),
):
    user = await get_user_by_username(session, username)
    await assert_member(user, workspace_id, session)

    res = await session.execute(
        select(Document).where(Document.workspace_id == workspace_id)
    )
    docs = res.scalars().all()

    out_rows = []
    for doc in docs:
        latest_version = None
        if doc.latest_version_id is not None:
            latest_version = await session.get(DocumentVersion, doc.latest_version_id)

        version_count = await session.scalar(
            select(func.count(DocumentVersion.id)).where(DocumentVersion.document_id == doc.id)
        ) or 0

        latest_uploader = None
        if latest_version and latest_version.uploader_id:
            uploader_user = await session.get(User, latest_version.uploader_id)
            latest_uploader = uploader_user.username if uploader_user else None

        out_rows.append(
            {
                "id": doc.id,
                "filename": doc.filename,
                "category": doc.category,
                "latest_version_number": latest_version.version_number if latest_version else None,
                "latest_original_filename": latest_version.original_filename if latest_version else None,
                "latest_uploader": latest_uploader,
                "latest_created_at": str(latest_version.created_at) if latest_version else None,
                "version_count": version_count,
                "created_at": str(doc.created_at),
                "_sort_key": latest_version.created_at if latest_version else doc.created_at,
                "_sort_tiebreak": latest_version.id if latest_version else doc.id,
            }
        )

    # Order by latest_created_at desc; tiebreak on latest_version_id desc (monotonic)
    # because MySQL DATETIME has 1-second precision and rapid uploads can tie.
    out_rows.sort(key=lambda row: (row["_sort_key"], row["_sort_tiebreak"]), reverse=True)
    for row in out_rows:
        row.pop("_sort_key", None)
        row.pop("_sort_tiebreak", None)

    return {"documents": out_rows}


@app.get("/api/workspaces/{workspace_id}/documents/{doc_id}/versions")
async def list_document_versions(
    workspace_id: int,
    doc_id: int,
    username: str = Depends(get_current_user_token),
    session: AsyncSession = Depends(get_db),
):
    user = await get_user_by_username(session, username)
    await assert_member(user, workspace_id, session)

    doc = await session.get(Document, doc_id)
    if not doc or doc.workspace_id != workspace_id:
        raise HTTPException(status_code=404, detail="Document not found")

    res = await session.execute(
        select(DocumentVersion)
        .where(DocumentVersion.document_id == doc_id)
        .order_by(desc(DocumentVersion.version_number))
    )
    versions = res.scalars().all()

    out = []
    for version in versions:
        uploader_name = None
        if version.uploader_id:
            uploader_user = await session.get(User, version.uploader_id)
            uploader_name = uploader_user.username if uploader_user else None
        out.append(
            {
                "id": version.id,
                "version_number": version.version_number,
                "original_filename": version.original_filename,
                "uploader": uploader_name,
                "created_at": str(version.created_at),
                "file_hash": version.file_hash,
                "is_latest": version.id == doc.latest_version_id,
            }
        )

    return {"versions": out}


@app.get("/api/workspaces/{workspace_id}/documents/{doc_id}/download")
async def download_latest_document(
    workspace_id: int,
    doc_id: int,
    username: str = Depends(get_current_user_token),
    session: AsyncSession = Depends(get_db),
):
    user = await get_user_by_username(session, username)
    await assert_member(user, workspace_id, session)

    doc = await session.get(Document, doc_id)
    if not doc or doc.workspace_id != workspace_id:
        raise HTTPException(status_code=404, detail="Document not found")
    if doc.latest_version_id is None:
        raise HTTPException(status_code=404, detail="No active version for this document")

    latest = await session.get(DocumentVersion, doc.latest_version_id)
    if latest is None:
        raise HTTPException(status_code=404, detail="Latest version missing")

    disk_path = os.path.join(UPLOAD_DIR, latest.stored_filename)
    if not os.path.exists(disk_path):
        raise HTTPException(status_code=404, detail="File missing on disk")

    return FileResponse(
        disk_path,
        media_type="application/pdf",
        headers={"Content-Disposition": encode_content_disposition(latest.original_filename)},
    )


@app.get("/api/workspaces/{workspace_id}/documents/{doc_id}/versions/{version_id}/download")
async def download_document_version(
    workspace_id: int,
    doc_id: int,
    version_id: int,
    username: str = Depends(get_current_user_token),
    session: AsyncSession = Depends(get_db),
):
    user = await get_user_by_username(session, username)
    await assert_member(user, workspace_id, session)

    doc = await session.get(Document, doc_id)
    if not doc or doc.workspace_id != workspace_id:
        raise HTTPException(status_code=404, detail="Document not found")

    version = await session.get(DocumentVersion, version_id)
    if version is None or version.document_id != doc_id:
        raise HTTPException(status_code=404, detail="Version not found")

    disk_path = os.path.join(UPLOAD_DIR, version.stored_filename)
    if not os.path.exists(disk_path):
        raise HTTPException(status_code=404, detail="File missing on disk")

    return FileResponse(
        disk_path,
        media_type="application/pdf",
        headers={"Content-Disposition": encode_content_disposition(version.original_filename)},
    )


@app.delete("/api/workspaces/{workspace_id}/documents/{doc_id}/versions/{version_id}")
async def delete_document_version(
    workspace_id: int,
    doc_id: int,
    version_id: int,
    username: str = Depends(get_current_user_token),
    session: AsyncSession = Depends(get_db),
):
    user = await get_user_by_username(session, username)
    await assert_member(user, workspace_id, session)

    doc = await session.get(Document, doc_id)
    if not doc or doc.workspace_id != workspace_id:
        raise HTTPException(status_code=404, detail="Document not found")

    version = await session.get(DocumentVersion, version_id)
    if version is None or version.document_id != doc_id:
        raise HTTPException(status_code=404, detail="Version not found")

    outcome = await _delete_document_version_and_renumber(
        session,
        workspace_id,
        doc,
        version,
    )

    RAG_VECTORSTORES.pop(workspace_id, None)
    await post_system_message(
        session,
        workspace_id,
        f"{username} removed a saved version from {doc.filename}",
    )

    return {
        "ok": True,
        "document_id": doc.id,
        "filename": doc.filename,
        "deleted_version_id": version_id,
        "deleted_version_number": outcome["deleted_version_number"],
        "latest_version_number": outcome["new_latest_version_number"],
        "renumbered": outcome["renumbered"],
    }


@app.delete("/api/workspaces/{workspace_id}/documents/{doc_id}")
async def delete_document(
    workspace_id: int,
    doc_id: int,
    username: str = Depends(get_current_user_token),
    session: AsyncSession = Depends(get_db),
):
    user = await get_user_by_username(session, username)
    await assert_member(user, workspace_id, session)

    doc = await session.get(Document, doc_id)
    if not doc or doc.workspace_id != workspace_id:
        raise HTTPException(status_code=404, detail="Document not found")

    display_name = doc.filename

    # Collect all version stored_filenames before deletion.
    res = await session.execute(
        select(DocumentVersion.stored_filename).where(DocumentVersion.document_id == doc_id)
    )
    stored_names = [row[0] for row in res.all()]

    # Break latest_version_id FK before delete-orphan cascade removes versions.
    doc.latest_version_id = None
    await session.flush()

    await session.delete(doc)
    await session.commit()

    for stored_name in stored_names:
        disk_path = os.path.join(UPLOAD_DIR, stored_name)
        try:
            os.remove(disk_path)
        except FileNotFoundError:
            pass
        _PDF_SIMILARITY_CACHE.pop(stored_name, None)

    RAG_VECTORSTORES.pop(workspace_id, None)
    await post_system_message(session, workspace_id, f"{username} removed {display_name}")

    return {"ok": True, "deleted_id": doc_id, "filename": display_name}


@app.patch("/api/workspaces/{workspace_id}/documents/{doc_id}/category")
async def set_document_category(
    workspace_id: int,
    doc_id: int,
    payload: DocumentCategoryPayload,
    username: str = Depends(get_current_user_token),
    session: AsyncSession = Depends(get_db),
):
    if payload.category not in VALID_CATEGORIES:
        raise HTTPException(status_code=400, detail="Invalid category.")

    user = await get_user_by_username(session, username)
    await assert_member(user, workspace_id, session)

    doc = await session.get(Document, doc_id)
    if not doc or doc.workspace_id != workspace_id:
        raise HTTPException(status_code=404, detail="Document not found")

    if payload.category != doc.category:
        conflict_res = await session.execute(
            select(Document).where(
                Document.workspace_id == workspace_id,
                Document.category == payload.category,
                Document.filename == doc.filename,
                Document.id != doc.id,
            )
        )
        conflict = conflict_res.scalar_one_or_none()
        if conflict is not None:
            raise HTTPException(
                status_code=409,
                detail=(
                    "Another document with the same filename already exists in the "
                    "target category."
                ),
            )

    doc.category = payload.category
    await session.commit()
    await session.refresh(doc)

    return {"ok": True, "document_id": doc.id, "category": doc.category}


@app.get("/api/workspaces/{workspace_id}/upload/status")
async def upload_status(
    workspace_id: int,
    username: str = Depends(get_current_user_token),
    session: AsyncSession = Depends(get_db),
):
    user = await get_user_by_username(session, username)
    await assert_member(user, workspace_id, session)

    res = await session.execute(
        select(Document)
        .where(Document.workspace_id == workspace_id)
        .order_by(Document.created_at)
    )
    docs = res.scalars().all()
    if not docs:
        return {"has_document": False, "filename": None}

    latest_doc = docs[-1]
    return {
        "has_document": True,
        "filename": latest_doc.filename,
    }


@app.post("/api/workspaces/{workspace_id}/document/clear")
async def clear_document(
    workspace_id: int,
    username: str = Depends(get_current_user_token),
    session: AsyncSession = Depends(get_db),
):
    user = await get_user_by_username(session, username)
    await assert_member(user, workspace_id, session)

    res = await session.execute(
        select(Document)
        .where(Document.workspace_id == workspace_id)
        .order_by(desc(Document.created_at))
        .limit(1)
    )
    doc = res.scalar_one_or_none()
    if not doc:
        return {"ok": True, "message": "No document to remove.", "deleted_file": None}

    display_name = doc.filename

    res = await session.execute(
        select(DocumentVersion.stored_filename).where(DocumentVersion.document_id == doc.id)
    )
    stored_names = [row[0] for row in res.all()]

    doc.latest_version_id = None
    await session.flush()
    await session.delete(doc)
    await session.commit()

    for stored_name in stored_names:
        disk_path = os.path.join(UPLOAD_DIR, stored_name)
        try:
            os.remove(disk_path)
        except FileNotFoundError:
            pass
        _PDF_SIMILARITY_CACHE.pop(stored_name, None)

    RAG_VECTORSTORES.pop(workspace_id, None)
    return {"ok": True, "message": "Current document removed.", "deleted_file": display_name}


@app.websocket("/ws/{workspace_id}")
async def websocket_endpoint(workspace_id: int, websocket: WebSocket):
    token = websocket.query_params.get("token")
    if not token:
        await websocket.close(code=4401)
        return

    try:
        username = decode_username_from_token(token)
    except HTTPException:
        await websocket.close(code=4401)
        return

    async with SessionLocal() as session:
        try:
            user = await get_user_by_username(session, username)
            await assert_member(user, workspace_id, session)
            authed_user_id = user.id
        except HTTPException as exc:
            code = 4403 if exc.status_code == 403 else 4401
            await websocket.close(code=code)
            return

    await manager.connect(workspace_id, websocket, authed_user_id)
    await manager.broadcast(
        workspace_id,
        {
            "type": "presence",
            "online_user_ids": sorted(manager.online_user_ids(workspace_id)),
        },
    )
    try:
        while True:
            data = await websocket.receive_text()
            await websocket.send_json({"type": "ack", "echo": data})
    except WebSocketDisconnect:
        manager.disconnect(workspace_id, websocket)
        await manager.broadcast(
            workspace_id,
            {
                "type": "presence",
                "online_user_ids": sorted(manager.online_user_ids(workspace_id)),
            },
        )


app.mount(
    CHAT_IMAGE_URL_PREFIX,
    StaticFiles(directory=CHAT_IMAGE_DIR, check_dir=False),
    name="chat_images",
)
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="static")
