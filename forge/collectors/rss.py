
import xml.etree.ElementTree as ET
import httpx

from forge.config import get_settings
from forge.collectors.common import (
    CollectedSignal, CollectedPage, parse_date, clean_text,
)


def _text(node, names):
    if node is None:
        return ""

    for name in names:
        found = node.find(name)
        if found is not None and found.text:
            return found.text.strip()

    for child in node.iter():
        local = child.tag.rsplit("}", 1)[-1]
        if local in names and child.text:
            return child.text.strip()

    return ""


def _link(node, fallback):
    if node is None:
        return fallback

    for child in node:
        if child.tag.rsplit("}", 1)[-1] == "link":
            href = child.attrib.get("href")
            if href:
                return href
            if child.text:
                return child.text.strip()

    return _text(node, ["link"]) or fallback


def _entries(root):
    return [
        node for node in root.iter()
        if node.tag.rsplit("}", 1)[-1] in {"item", "entry"}
    ]


class RSSCollector:
    def iter_pages(self, config: dict, checkpoints: dict):
        settings = get_settings()

        with httpx.Client(
            timeout=settings.request_timeout_seconds,
            headers={"User-Agent": settings.user_agent},
            follow_redirects=True,
        ) as client:
            for feed in config.get("feeds", []):
                feed_url = feed["url"]
                task_key = feed_url
                response = client.get(feed_url)
                response.raise_for_status()

                root = ET.fromstring(response.content)
                entries = _entries(root)[
                    :int(config.get("per_feed", 100))
                ]

                items = []
                for entry in entries:
                    url = _link(entry, feed_url)
                    title = clean_text(_text(entry, ["title"]))
                    body = clean_text(
                        _text(entry, ["summary", "description", "content"])
                    )

                    if not title:
                        continue

                    external_id = _text(entry, ["id", "guid"]) or url
                    author = _text(entry, ["author", "creator"]) or None
                    published = _text(
                        entry,
                        ["published", "pubDate", "updated", "date"],
                    )

                    items.append(CollectedSignal(
                        source_kind="rss",
                        source_name=feed.get("name", "RSS feed"),
                        source_url=feed_url,
                        external_id=str(external_id),
                        title=title,
                        body=body[:12000],
                        url=url,
                        author=author,
                        published_at=parse_date(published),
                        raw_metadata={
                            "feed_name": feed.get("name"),
                        },
                    ))

                
                yield CollectedPage(
                    task_key=task_key,
                    query=feed_url,
                    items=items,
                    next_cursor={"page": 1},
                    has_more=False,
                    source_exhausted=True,
                )


    def collect(self, config: dict) -> list[CollectedSignal]:
        return [
            item
            for page in self.iter_pages(config, {})
            for item in page.items
        ]
