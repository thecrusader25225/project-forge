from dataclasses import dataclass, field
from datetime import datetime, timezone
from dateutil import parser as date_parser
import hashlib
import re
from urllib.parse import urlsplit, urlunsplit


@dataclass
class CollectedSignal:
    source_kind: str
    source_name: str
    source_url: str
    external_id: str
    title: str
    body: str
    url: str
    author: str | None = None
    published_at: datetime | None = None
    raw_metadata: dict = field(default_factory=dict)


def parse_date(value):
    if not value:
        return None
    try:
        dt = date_parser.parse(str(value))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except (ValueError, TypeError, OverflowError):
        return None


def clean_text(value: str | None) -> str:
    value = value or ""
    value = re.sub(r"<[^>]+>", " ", value)
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def canonical_url(url: str) -> str:
    try:
        parts = urlsplit(url)
        return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip("/"), "", ""))
    except Exception:
        return url.strip()


def content_hash(title: str, body: str, url: str) -> str:
    payload = f"{clean_text(title).lower()}|{clean_text(body).lower()}|{canonical_url(url)}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass
class CollectedPage:
    task_key: str
    query: str
    items: list[CollectedSignal]
    next_cursor: dict
    has_more: bool
    source_exhausted: bool = False
