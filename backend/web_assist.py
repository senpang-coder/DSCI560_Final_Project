import asyncio
import base64
import binascii
import os
import re
from html import unescape
from urllib.parse import parse_qs, quote_plus, urlparse

import httpx

SEARCH_TIMEOUT = float(os.getenv("WEB_ASSIST_SEARCH_TIMEOUT", "20"))
FETCH_TIMEOUT = float(os.getenv("WEB_ASSIST_FETCH_TIMEOUT", "25"))
MAX_SEARCH_QUERIES = int(os.getenv("WEB_ASSIST_MAX_QUERIES", "6"))
MAX_REFINEMENT_QUERIES = int(os.getenv("WEB_ASSIST_MAX_REFINEMENT_QUERIES", "3"))
MAX_CANDIDATES = int(os.getenv("WEB_ASSIST_MAX_CANDIDATES", "10"))
MAX_FETCHED_PAGES = int(os.getenv("WEB_ASSIST_MAX_FETCHED_PAGES", "6"))
MAX_DISCOVERED_CANDIDATES = int(os.getenv("WEB_ASSIST_MAX_DISCOVERED_CANDIDATES", "12"))
MAX_DISCOVERED_FETCHES = int(os.getenv("WEB_ASSIST_MAX_DISCOVERED_FETCHES", "4"))
PAGE_TEXT_LIMIT = int(os.getenv("WEB_ASSIST_PAGE_TEXT_LIMIT", "4200"))
MIN_SOURCE_SCORE = float(os.getenv("WEB_ASSIST_MIN_SOURCE_SCORE", "18"))

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
)

COMMON_STOPWORDS = {
    "the",
    "and",
    "for",
    "with",
    "from",
    "what",
    "when",
    "where",
    "which",
    "that",
    "this",
    "into",
    "about",
    "please",
    "could",
    "would",
    "should",
    "application",
    "applications",
    "admission",
    "admissions",
    "program",
    "programme",
    "graduate",
    "school",
    "university",
    "official",
    "site",
}

WEB_QUERY_HINTS = (
    "deadline",
    "due",
    "apply",
    "application",
    "admission",
    "requirement",
    "required",
    "tuition",
    "fee",
    "gre",
    "gmat",
    "toefl",
    "ielts",
    "scholarship",
    "start date",
    "intake",
    "fall",
    "spring",
    "summer",
    "credit",
    "curriculum",
)

LOW_SIGNAL_QUERY_TOKENS = {
    "deadline",
    "deadlines",
    "apply",
    "application",
    "applications",
    "admission",
    "admissions",
    "program",
    "programs",
    "fall",
    "spring",
    "summer",
    "winter",
    "intake",
    "project",
    "official",
    "site",
}

PROGRAM_ACRONYM_EXPANSIONS = {
    "ads": "applied data science",
    "mscs": "computer science",
    "cs": "computer science",
    "ds": "data science",
    "ai": "artificial intelligence",
    "ece": "electrical and computer engineering",
    "ee": "electrical engineering",
}

DOMAIN_GUESS_BLOCKLIST = LOW_SIGNAL_QUERY_TOKENS | {
    "ads",
    "cs",
    "ds",
    "ai",
    "ml",
    "ms",
    "ma",
    "mba",
    "phd",
    "gre",
    "gmat",
    "toefl",
    "ielts",
    "sop",
    "cv",
}

BLOCKED_DOMAIN_HINTS = (
    "reddit.com",
    "quora.com",
    "x.com",
    "twitter.com",
    "facebook.com",
    "instagram.com",
    "youtube.com",
    "linkedin.com",
    "si.com",
)

RESULT_START_RE = re.compile(r"^\d+\.\s+")
RESULT_TITLE_RE = re.compile(r"^##\s+\[(?P<title>.+?)\]\((?P<link>[^)]+)\)")
MARKDOWN_LINK_RE = re.compile(r"\[(?P<label>[^\]]+)\]\((?P<link>https?://[^)]+)\)")
URL_RE = re.compile(r"https?://[^\s)\]]+")
DDG_LITE_RESULT_RE = re.compile(
    r"<a rel=\"nofollow\" href=\"(?P<link>[^\"]+)\" class='result-link'>(?P<title>.*?)</a>.*?"
    r"(?:<td class='result-snippet'>(?P<snippet>.*?)</td>.*?)?"
    r"(?:<span class='link-text'>(?P<link_text>.*?)</span>)?",
    re.IGNORECASE | re.DOTALL,
)
DDG_HTML_RESULT_SPLIT_RE = re.compile(r"<div class=\"result results_links[^>]*\">", re.IGNORECASE)
DDG_HTML_TITLE_RE = re.compile(
    r"<a rel=\"nofollow\" class=\"result__a\" href=\"(?P<link>[^\"]+)\">(?P<title>.*?)</a>",
    re.IGNORECASE | re.DOTALL,
)
DDG_HTML_SNIPPET_RE = re.compile(
    r"<a class=\"result__snippet\"[^>]*>(?P<snippet>.*?)</a>|"
    r"<div class=\"result__snippet\"[^>]*>(?P<snippet_div>.*?)</div>",
    re.IGNORECASE | re.DOTALL,
)


def _normalize_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def _normalize_url(url: str) -> str:
    value = (url or "").strip()
    if not value:
        return ""
    if not re.match(r"^https?://", value, flags=re.IGNORECASE):
        value = "https://" + value.lstrip("/")
    parsed = urlparse(value)
    path = parsed.path or "/"
    normalized = f"{parsed.scheme}://{parsed.netloc}{path}"
    return normalized


def _reader_proxy_url(url: str) -> str:
    return "https://r.jina.ai/http://" + _normalize_url(url)


def _decode_bing_redirect(url: str) -> str:
    try:
        parsed = urlparse(url)
        query = parse_qs(parsed.query)
        encoded = (query.get("u") or [""])[0]
        if encoded.startswith("a1"):
            payload = encoded[2:]
            payload += "=" * (-len(payload) % 4)
            return base64.b64decode(payload).decode("utf-8", errors="ignore")
    except (binascii.Error, ValueError):
        return ""
    return ""


def _decode_duckduckgo_redirect(url: str) -> str:
    normalized = _normalize_url(url)
    parsed = urlparse(normalized)
    query = parse_qs(parsed.query)
    encoded = (query.get("uddg") or [""])[0]
    if encoded:
        return unescape(encoded)
    return normalized


def _host_for_url(url: str) -> str:
    return urlparse(_normalize_url(url)).netloc.lower()


def _effective_domain(url: str) -> str:
    host = _host_for_url(url)
    if host.startswith("www."):
        host = host[4:]
    return host


def _normalized_path(url: str) -> str:
    path = urlparse(_normalize_url(url)).path or "/"
    if not path.startswith("/"):
        path = "/" + path
    return path


def _path_depth(url: str) -> int:
    path = _normalized_path(url).strip("/")
    if not path:
        return 0
    return len([part for part in path.split("/") if part])


def _is_generic_official_page(url: str, title: str = "", snippet: str = "", role: str = "") -> bool:
    path = _normalized_path(url).lower()
    host = _effective_domain(url)
    title_text = (title or "").lower()
    snippet_text = (snippet or "").lower()
    role_text = (role or "").lower()

    if path in {"", "/"}:
        return True

    generic_path_hints = (
        "/majors-minors",
        "/majors",
        "/programs",
        "/academics",
        "/admissions",
        "/graduate-admission",
        "/graduate-admissions",
    )
    if any(path == hint or path.startswith(hint + "/index") for hint in generic_path_hints):
        return True

    generic_title_hints = (
        "university of southern california",
        "majors & minors",
        "graduate admission",
        "graduate admissions",
        "prospective students",
    )
    if any(hint == title_text.strip() for hint in generic_title_hints):
        return True

    if host.endswith(".edu") and _path_depth(url) <= 1 and role_text in {"reference", "program", "admissions"}:
        return True

    if "all degree options" in title_text or "all degree options" in snippet_text:
        return True

    return False


def _candidate_should_be_skipped(url: str) -> bool:
    host = _effective_domain(url)
    if not host:
        return True
    normalized = _normalize_url(url).lower()
    if (
        "duckduckgo.com/y.js" in normalized
        or host in {"r.bing.com", "th.bing.com", "duckduckgo.com"}
        or normalized.endswith(".svg")
    ):
        return True
    return any(host == blocked or host.endswith("." + blocked) for blocked in BLOCKED_DOMAIN_HINTS)


def _clean_inline_markdown(text: str) -> str:
    cleaned = re.sub(r"\*\*", "", text or "")
    cleaned = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return unescape(cleaned)


def _strip_html(text: str) -> str:
    cleaned = re.sub(r"<[^>]+>", " ", text or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return unescape(cleaned)


def _parse_ddg_lite_results(html: str) -> list[dict]:
    results = []
    seen = set()
    for match in DDG_LITE_RESULT_RE.finditer(html or ""):
        raw_url = match.group("link") or ""
        url = _decode_duckduckgo_redirect(raw_url)
        url = _normalize_url(url)
        if not url or url in seen or _candidate_should_be_skipped(url):
            continue
        seen.add(url)
        title = _strip_html(match.group("title") or "") or _effective_domain(url) or url
        snippet = _strip_html(match.group("snippet") or "")
        if not snippet:
            snippet = _strip_html(match.group("link_text") or "")
        results.append(
            {
                "title": title,
                "url": url,
                "snippet": snippet,
                "source": "search",
            }
        )
    return results


def _parse_ddg_html_results(html: str) -> list[dict]:
    results = []
    seen = set()
    blocks = DDG_HTML_RESULT_SPLIT_RE.split(html or "")
    for block in blocks[1:]:
        title_match = DDG_HTML_TITLE_RE.search(block)
        if not title_match:
            continue

        raw_url = title_match.group("link") or ""
        url = _decode_duckduckgo_redirect(raw_url)
        url = _normalize_url(url)
        if not url or url in seen or _candidate_should_be_skipped(url):
            continue

        snippet_match = DDG_HTML_SNIPPET_RE.search(block)
        snippet = ""
        if snippet_match:
            snippet = snippet_match.group("snippet") or snippet_match.group("snippet_div") or ""

        seen.add(url)
        results.append(
            {
                "title": _strip_html(title_match.group("title") or "").strip() or _effective_domain(url) or url,
                "url": url,
                "snippet": _strip_html(snippet).strip(),
                "source": "search",
            }
        )
    return results


def _extract_visible_url(meta_line: str) -> str:
    urls = [
        item
        for item in URL_RE.findall(meta_line or "")
        if "th.bing.com" not in item and "www.bing.com/ck/a" not in item
    ]
    return urls[-1] if urls else ""


def _extract_query_tokens(user_query: str) -> list[str]:
    tokens = []
    seen = set()
    for token in re.findall(r"[A-Za-z0-9][A-Za-z0-9.+-]{2,}", user_query or ""):
        lowered = token.lower()
        if lowered in COMMON_STOPWORDS:
            continue
        if lowered in seen:
            continue
        seen.add(lowered)
        tokens.append(lowered)
    return tokens[:10]


def _normalize_user_query(user_query: str) -> str:
    text = _normalize_whitespace(user_query)
    if not text:
        return ""

    normalized = text
    normalized = re.sub(r"\bdead[\s-]+line\b", "deadline", normalized, flags=re.IGNORECASE)
    normalized = re.sub(r"\bapplicat[a-z]*\b", "application", normalized, flags=re.IGNORECASE)
    normalized = re.sub(r"\badmiss[a-z]*\b", "admissions", normalized, flags=re.IGNORECASE)
    normalized = re.sub(r"\bproject application\b", "program application", normalized, flags=re.IGNORECASE)
    normalized = re.sub(r"\bapplication project\b", "application program", normalized, flags=re.IGNORECASE)
    normalized = re.sub(
        r"\b(?P<yy>\d{2})\s*(?P<term>fall|spring|summer|winter)\b",
        lambda m: f"{m.group('term')} {2000 + int(m.group('yy')) if int(m.group('yy')) < 70 else 1900 + int(m.group('yy'))}",
        normalized,
        flags=re.IGNORECASE,
    )
    normalized = re.sub(
        r"\b(?P<term>fall|spring|summer|winter)\s*(?P<yy>\d{2})\b",
        lambda m: f"{m.group('term')} {2000 + int(m.group('yy')) if int(m.group('yy')) < 70 else 1900 + int(m.group('yy'))}",
        normalized,
        flags=re.IGNORECASE,
    )

    lowered = normalized.lower()
    for acronym, expansion in PROGRAM_ACRONYM_EXPANSIONS.items():
        if re.search(rf"\b{re.escape(acronym)}\b", lowered):
            normalized = re.sub(rf"\b{re.escape(acronym)}\b", expansion, normalized, flags=re.IGNORECASE)
            lowered = normalized.lower()

    return _normalize_whitespace(normalized)


def _extract_high_signal_tokens(query_tokens: list[str]) -> list[str]:
    out = []
    for token in query_tokens:
        if token in LOW_SIGNAL_QUERY_TOKENS:
            continue
        if token in COMMON_STOPWORDS:
            continue
        if re.fullmatch(r"20\d{2}", token):
            continue
        out.append(token)
    return out


def _guess_school_domains(query_tokens: list[str]) -> list[str]:
    out = []
    for token in query_tokens:
        if token in DOMAIN_GUESS_BLOCKLIST:
            continue
        if not token.isalpha():
            continue
        if not (2 <= len(token) <= 5):
            continue
        domain = f"{token}.edu"
        if domain not in out:
            out.append(domain)
    return out[:2]


def _looks_like_official_host(host: str) -> bool:
    host = (host or "").lower()
    if not host:
        return False
    return (
        host.endswith(".edu")
        or host.endswith(".gov")
        or ".edu." in host
        or ".gov." in host
        or re.search(r"\.ac\.[a-z]{2}$", host) is not None
        or re.search(r"\.edu\.[a-z]{2}$", host) is not None
    )


def _count_token_matches(text: str, tokens: list[str]) -> tuple[int, int]:
    haystack = (text or "").lower()
    total = 0
    high_signal = 0
    high_signal_tokens = set(_extract_high_signal_tokens(tokens))
    for token in tokens:
        if token and token in haystack:
            total += 1
            if token in high_signal_tokens:
                high_signal += 1
    return total, high_signal


def _build_topic_phrase(query_tokens: list[str]) -> str:
    high_signal = _extract_high_signal_tokens(query_tokens)
    if high_signal:
        return " ".join(high_signal[:6])
    return " ".join(query_tokens[:6])


def _build_search_queries(
    user_query: str,
    official_sources: list[dict],
    domain_hints: list[str] | None = None,
) -> list[str]:
    query = _normalize_user_query(user_query)
    if not query:
        return []

    query_tokens = _extract_query_tokens(query)
    topic_phrase = _build_topic_phrase(query_tokens) or query
    out = []

    def push(value: str):
        value = _normalize_whitespace(value)
        if not value or value in out:
            return
        out.append(value)

    push(query)
    if topic_phrase and topic_phrase != query:
        push(topic_phrase)
    if topic_phrase:
        push(f"{topic_phrase} admissions deadline")
        push(f"{topic_phrase} graduate admission")
        push(f"{topic_phrase} prospective students")

    official_domains = []
    for source in official_sources or []:
        domain = _effective_domain(source.get("url") or "")
        if domain and domain not in official_domains:
            official_domains.append(domain)

    for domain in domain_hints or []:
        domain = _effective_domain(domain)
        if domain and domain not in official_domains:
            official_domains.append(domain)

    if not official_domains:
        for guess in _guess_school_domains(query_tokens):
            if guess not in official_domains:
                official_domains.append(guess)

    for domain in official_domains[:2]:
        push(f"site:{domain} {query}")
        if topic_phrase:
            push(f"site:{domain} {topic_phrase} admissions")
            push(f"site:{domain} {topic_phrase} deadline")

    if any(hint in query.lower() for hint in WEB_QUERY_HINTS):
        push(f"{query} official site")
        push(f"{query} site:.edu")
        if topic_phrase:
            push(f"{topic_phrase} admissions")

    return out[:MAX_SEARCH_QUERIES]


def _build_official_guess_candidates(query_tokens: list[str], official_domains: list[str]) -> list[dict]:
    domains = []
    for domain in official_domains or []:
        normalized = _effective_domain(domain)
        if normalized and normalized not in domains:
            domains.append(normalized)

    if not domains:
        for guess in _guess_school_domains(query_tokens):
            normalized = _effective_domain(guess)
            if normalized and normalized not in domains:
                domains.append(normalized)

    if not domains:
        return []

    domain_tokens = set()
    for domain in domains:
        domain_tokens.update(part for part in domain.split(".") if part and part != "www")

    topic_tokens = [
        token
        for token in _extract_high_signal_tokens(query_tokens)
        if token not in domain_tokens and not re.fullmatch(r"20\d{2}", token)
    ]
    if not topic_tokens:
        return []

    slug = "-".join(topic_tokens[:4])
    secondary_tokens = topic_tokens[-2:] if len(topic_tokens) >= 2 else topic_tokens[:]
    secondary_slug = "-".join(secondary_tokens)
    secondary_compact = "".join(secondary_tokens)

    out = []
    seen = set()

    def push(url: str, title: str, role: str):
        normalized = _normalize_url(url)
        if not normalized or normalized in seen or _candidate_should_be_skipped(normalized):
            return
        seen.add(normalized)
        candidate = {
            "title": title,
            "url": normalized,
            "snippet": "",
            "source": "guess",
            "role": role,
        }
        score = _score_candidate(candidate, query_tokens, domains)
        if slug and slug in normalized.lower():
            score += 26.0
        if secondary_slug and secondary_slug in normalized.lower():
            score += 18.0
        if secondary_compact and secondary_compact in normalized.lower():
            score += 16.0
        if "/admission" in normalized.lower() or "/apply" in normalized.lower():
            score += 22.0
        candidate["score"] = score
        out.append(candidate)

    for domain in domains[:2]:
        root_host = domain if domain.startswith("www.") else f"www.{domain}"
        topic_label = " ".join(word.title() for word in topic_tokens[:4])
        push(f"https://{root_host}/program/{slug}-ms/", f"{topic_label} Program", "program")
        push(f"https://{root_host}/program/{slug}/", f"{topic_label} Program", "program")
        push(f"https://{root_host}/programs/{slug}/", f"{topic_label} Program", "program")
        push(f"https://{root_host}/{slug}/", f"{topic_label} Program", "program")

        if secondary_compact:
            subtopic_label = " ".join(word.title() for word in secondary_tokens)
            push(f"https://{secondary_compact}.{domain}/admission/", f"{subtopic_label} Admission", "admissions")
            push(f"https://{secondary_compact}.{domain}/admissions/", f"{subtopic_label} Admissions", "admissions")
            push(f"https://{secondary_compact}.{domain}/apply/", f"{subtopic_label} Apply", "admissions")
            push(f"https://{secondary_compact}.{domain}/", f"{subtopic_label} Program", "program")

    out.sort(key=lambda item: item.get("score", 0.0), reverse=True)
    return out[:8]


def _parse_bing_reader_results(markdown: str) -> list[dict]:
    lines = markdown.splitlines()
    results = []
    idx = 0

    while idx < len(lines):
        line = lines[idx].strip()
        if not RESULT_START_RE.match(line):
            idx += 1
            continue

        meta_line = line
        title = ""
        url = _extract_visible_url(meta_line)
        snippet_parts = []
        j = idx + 1

        while j < len(lines):
            current = lines[j].strip()
            if RESULT_START_RE.match(current):
                break

            if current:
                match = RESULT_TITLE_RE.match(current)
                if match:
                    title = _clean_inline_markdown(match.group("title"))
                    resolved = _decode_bing_redirect(match.group("link"))
                    if resolved:
                        url = resolved
                elif not current.startswith("[") and not current.startswith("*   ["):
                    snippet_parts.append(_clean_inline_markdown(current))

            j += 1

        url = _normalize_url(url)
        if url and not _candidate_should_be_skipped(url):
            results.append(
                {
                    "title": title or _effective_domain(url) or url,
                    "url": url,
                    "snippet": " ".join(snippet_parts).strip(),
                    "source": "search",
                }
            )

        idx = j

    return results


def _score_candidate(candidate: dict, query_tokens: list[str], official_domains: list[str]) -> float:
    url = candidate.get("url") or ""
    host = _effective_domain(url)
    path = _normalized_path(url)
    haystack = " ".join(
        [
            candidate.get("title") or "",
            candidate.get("snippet") or "",
            candidate.get("url") or "",
            candidate.get("role") or "",
        ]
    ).lower()
    match_count, high_signal_match_count = _count_token_matches(haystack, query_tokens)

    score = 0.0
    if candidate.get("source") == "official_source":
        score += 18.0
    if _looks_like_official_host(host):
        score += 28.0
    else:
        score -= 18.0
    if "admission" in haystack or "admissions" in haystack:
        score += 14.0
    if any(term in haystack for term in ("deadline", "apply", "application", "requirement", "tuition")):
        score += 12.0
    if any(term in host for term in ("admission", "admissions", "apply", "graduate", "program")):
        score += 10.0
    if any(term in path for term in ("/admission", "/admissions", "/apply", "/program", "/degree", "/graduate")):
        score += 18.0
    if any(term in path for term in ("/deadline", "/deadlines", "/tuition", "/funding", "/faq")):
        score += 12.0
    if _path_depth(url) >= 3:
        score += 8.0

    for domain in official_domains:
        if host == domain or host.endswith("." + domain):
            score += 52.0
            break

    score += match_count * 4.0
    score += high_signal_match_count * 8.0

    if high_signal_match_count == 0 and candidate.get("source") != "official_source":
        score -= 32.0
    if high_signal_match_count == 0 and candidate.get("source") == "official_source":
        score -= 48.0
    if high_signal_match_count <= 1 and _is_generic_official_page(
        url,
        candidate.get("title") or "",
        candidate.get("snippet") or "",
        candidate.get("role") or "",
    ):
        score -= 120.0

    if _candidate_should_be_skipped(url):
        score -= 60.0

    return score


def _infer_refinement_domains(candidates: list[dict], query_tokens: list[str], known_domains: list[str]) -> list[str]:
    out = []
    for domain in known_domains:
        normalized = _effective_domain(domain)
        if normalized and normalized not in out:
            out.append(normalized)

    for candidate in candidates:
        url = candidate.get("url") or ""
        domain = _effective_domain(url)
        if not domain or domain in out:
            continue
        if not _looks_like_official_host(domain):
            continue

        haystack = " ".join(
            [
                candidate.get("title") or "",
                candidate.get("snippet") or "",
                candidate.get("url") or "",
            ]
        )
        _, high_signal_matches = _count_token_matches(haystack, query_tokens)
        if high_signal_matches >= 1:
            out.append(domain)
        if len(out) >= MAX_REFINEMENT_QUERIES:
            break

    return out[:MAX_REFINEMENT_QUERIES]


def _rank_fetched_source(source: dict, query_tokens: list[str], official_domains: list[str]) -> float:
    haystack = " ".join(
        [
            source.get("title") or "",
            source.get("snippet") or "",
            source.get("content") or "",
            source.get("url") or "",
            source.get("role") or "",
        ]
    )
    base = _score_candidate(source, query_tokens, official_domains)
    match_count, high_signal_matches = _count_token_matches(haystack, query_tokens)
    base += match_count * 2.0
    base += high_signal_matches * 10.0
    if len(source.get("content") or "") > 400:
        base += 4.0
    return base


def _extract_page_text(reader_text: str) -> str:
    text = reader_text or ""
    if "Markdown Content:" in text:
        text = text.split("Markdown Content:", 1)[1]

    lines = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith(("Title:", "URL Source:", "Published Time:", "Warning:")):
            continue
        if line.startswith("![]("):
            continue
        if line.startswith("[") and "](" in line and len(line) < 120:
            continue
        line = _clean_inline_markdown(line)
        if not line:
            continue
        lines.append(line)

    cleaned = re.sub(r"\s+", " ", " ".join(lines)).strip()
    return cleaned[:PAGE_TEXT_LIMIT]


def _allowed_for_official_domains(url: str, official_domains: list[str]) -> bool:
    if not official_domains:
        return _looks_like_official_host(_effective_domain(url))
    host = _effective_domain(url)
    return any(host == domain or host.endswith("." + domain) for domain in official_domains)


def _discover_related_candidates(page: dict, query_tokens: list[str], official_domains: list[str]) -> list[dict]:
    raw_markdown = page.get("raw_markdown") or ""
    if not raw_markdown:
        return []

    discovered = []
    seen = set()
    for match in MARKDOWN_LINK_RE.finditer(raw_markdown):
        label = _strip_html(match.group("label") or "")
        url = _normalize_url(match.group("link") or "")
        if not url or url in seen or _candidate_should_be_skipped(url):
            continue
        seen.add(url)
        if not _allowed_for_official_domains(url, official_domains):
            continue
        if _is_generic_official_page(url, label, "", page.get("role") or "") and _path_depth(url) <= 1:
            continue

        candidate = {
            "title": label or _effective_domain(url) or url,
            "url": url,
            "snippet": "",
            "source": "discovered",
            "role": page.get("role") or "",
        }
        candidate["score"] = _score_candidate(candidate, query_tokens, official_domains)
        if any(term in url.lower() for term in ("apply", "admission", "admissions", "program", "degree", "deadline", "deadlines")):
            candidate["score"] += 18.0
        if any(token in url.lower() for token in _extract_high_signal_tokens(query_tokens)):
            candidate["score"] += 14.0
        if candidate["score"] < 40.0:
            continue
        discovered.append(candidate)

    discovered.sort(key=lambda item: item.get("score", 0.0), reverse=True)
    return discovered[:MAX_DISCOVERED_CANDIDATES]


async def _fetch_search_results(client: httpx.AsyncClient, query: str) -> list[dict]:
    out = []
    seen = set()

    try:
        ddg_html_response = await client.get(
            "https://html.duckduckgo.com/html/",
            params={"q": query, "kl": "us-en"},
        )
        ddg_html_response.raise_for_status()
        for candidate in _parse_ddg_html_results(ddg_html_response.text):
            url = candidate.get("url") or ""
            if not url or url in seen or _candidate_should_be_skipped(url):
                continue
            seen.add(url)
            out.append(candidate)
    except Exception:
        pass

    try:
        ddg_response = await client.get(
            "https://lite.duckduckgo.com/lite/",
            params={"q": query, "kl": "us-en"},
        )
        ddg_response.raise_for_status()
        for candidate in _parse_ddg_lite_results(ddg_response.text):
            url = candidate.get("url") or ""
            if not url or url in seen or _candidate_should_be_skipped(url):
                continue
            seen.add(url)
            out.append(candidate)
    except Exception:
        pass

    try:
        search_url = "https://r.jina.ai/http://https://www.bing.com/search?q=" + quote_plus(query)
        response = await client.get(search_url)
        response.raise_for_status()
        for candidate in _parse_bing_reader_results(response.text):
            url = candidate.get("url") or ""
            if not url or url in seen:
                continue
            seen.add(url)
            out.append(candidate)
    except Exception:
        pass

    return out


async def _fetch_page_content(client: httpx.AsyncClient, candidate: dict) -> dict | None:
    url = _normalize_url(candidate.get("url") or "")
    if not url:
        return None

    try:
        response = await client.get(_reader_proxy_url(url))
        response.raise_for_status()
    except Exception:
        return None

    content = _extract_page_text(response.text)
    if len(content) < 120:
        return None

    return {
        "title": candidate.get("title") or _effective_domain(url) or url,
        "url": url,
        "snippet": candidate.get("snippet") or "",
        "content": content,
        "source": candidate.get("source") or "search",
        "role": candidate.get("role") or "",
        "score": candidate.get("score", 0.0),
        "raw_markdown": response.text,
    }


async def _fetch_pages_in_order(
    client: httpx.AsyncClient,
    candidates: list[dict],
    limit: int,
    query_tokens: list[str],
    official_domains: list[str],
) -> list[dict]:
    out = []
    seen = set()
    for candidate in candidates:
        if len(out) >= limit:
            break
        item = await _fetch_page_content(client, candidate)
        if not item:
            continue
        url = item.get("url") or ""
        if not url or url in seen:
            continue
        seen.add(url)
        item["score"] = _rank_fetched_source(item, query_tokens, official_domains)
        if item.get("score", 0.0) < MIN_SOURCE_SCORE and item.get("source") != "official_source":
            continue
        out.append(item)
    return out


async def search_and_fetch_web_sources(user_query: str, official_sources: list[dict] | None = None) -> list[dict]:
    official_sources = official_sources or []
    normalized_query = _normalize_user_query(user_query)
    query_tokens = _extract_query_tokens(normalized_query)
    official_candidates = []
    official_domains = []

    for source in official_sources:
        url = _normalize_url(source.get("url") or "")
        if not url:
            continue
        domain = _effective_domain(url)
        if domain and domain not in official_domains:
            official_domains.append(domain)
        official_candidates.append(
            {
                "title": (source.get("title") or "").strip() or domain or url,
                "url": url,
                "snippet": "",
                "source": "official_source",
                "role": (source.get("role") or "").strip(),
            }
        )

    headers = {"User-Agent": USER_AGENT}
    search_client = httpx.AsyncClient(timeout=SEARCH_TIMEOUT, headers=headers, follow_redirects=True)
    fetch_client = httpx.AsyncClient(timeout=FETCH_TIMEOUT, headers=headers, follow_redirects=True)

    try:
        initial_queries = _build_search_queries(normalized_query, official_sources)
        search_batches = await asyncio.gather(
            *[_fetch_search_results(search_client, query) for query in initial_queries],
            return_exceptions=True,
        )

        search_results = []
        for batch in search_batches:
            if isinstance(batch, Exception):
                continue
            search_results.extend(batch)

        refinement_domains = _infer_refinement_domains(search_results, query_tokens, official_domains)
        refinement_queries = _build_search_queries(
            normalized_query,
            official_sources,
            domain_hints=refinement_domains,
        )
        extra_queries = [query for query in refinement_queries if query not in initial_queries][:MAX_REFINEMENT_QUERIES]

        extra_batches = await asyncio.gather(
            *[_fetch_search_results(search_client, query) for query in extra_queries],
            return_exceptions=True,
        )
        for batch in extra_batches:
            if isinstance(batch, Exception):
                continue
            search_results.extend(batch)

        guessed_candidates = _build_official_guess_candidates(
            query_tokens,
            official_domains + refinement_domains,
        )
        search_results.extend(guessed_candidates)

        deduped = {}
        for candidate in official_candidates:
            deduped[candidate["url"]] = candidate

        for candidate in search_results:
            url = candidate.get("url") or ""
            if not url:
                continue
            current = deduped.get(url)
            if current is None or len(candidate.get("snippet") or "") > len(current.get("snippet") or ""):
                deduped[url] = candidate

        ranked = []
        combined_domains = official_domains[:]
        for domain in refinement_domains:
            if domain not in combined_domains:
                combined_domains.append(domain)

        for candidate in deduped.values():
            candidate["score"] = _score_candidate(candidate, query_tokens, combined_domains)
            ranked.append(candidate)

        ranked.sort(key=lambda item: item.get("score", 0.0), reverse=True)
        top_candidates = [
            item
            for item in ranked
            if item.get("score", 0.0) >= MIN_SOURCE_SCORE or item.get("source") == "official_source"
        ][:MAX_CANDIDATES]

        out = await _fetch_pages_in_order(
            fetch_client,
            top_candidates[:MAX_FETCHED_PAGES * 2],
            MAX_FETCHED_PAGES,
            query_tokens,
            combined_domains,
        )

        discovered_candidates = []
        discovered_seen = {item.get("url") for item in out}
        for page in out:
            for candidate in _discover_related_candidates(page, query_tokens, combined_domains):
                url = candidate.get("url") or ""
                if not url or url in discovered_seen:
                    continue
                discovered_seen.add(url)
                discovered_candidates.append(candidate)

        discovered_candidates.sort(key=lambda item: item.get("score", 0.0), reverse=True)
        if discovered_candidates:
            extra_fetched = await _fetch_pages_in_order(
                fetch_client,
                discovered_candidates[:MAX_DISCOVERED_FETCHES * 2],
                MAX_DISCOVERED_FETCHES,
                query_tokens,
                combined_domains,
            )
            out.extend(extra_fetched)

        out.sort(key=lambda item: item.get("score", 0.0), reverse=True)
        return out[:MAX_FETCHED_PAGES]
    finally:
        await search_client.aclose()
        await fetch_client.aclose()
