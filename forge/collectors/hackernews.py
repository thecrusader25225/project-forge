
import httpx

from forge.config import get_settings
from forge.collectors.common import (
    CollectedSignal,
    CollectedPage,
    parse_date,
    clean_text,
)


class HackerNewsCollector:
    API = "https://hn.algolia.com/api/v1/search_by_date"
    PAGE_SIZE = 100
    MAX_RESULTS_PER_QUERY = 1000

    def iter_pages(self, config: dict, checkpoints: dict):
        settings = get_settings()

        per_query = min(
            int(config.get("per_query", self.MAX_RESULTS_PER_QUERY)),
            self.MAX_RESULTS_PER_QUERY,
        )

        with httpx.Client(
            timeout=settings.request_timeout_seconds,
            headers={"User-Agent": settings.user_agent},
        ) as client:
            for query in config.get("queries", []):
                task_key = query.strip()
                checkpoint = checkpoints.get(task_key, {})
                page = int(checkpoint.get("page", 0))

                while page * self.PAGE_SIZE < per_query:
                    response = client.get(
                        self.API,
                        params={
                            "query": query,
                            "tags": "story,comment",
                            "hitsPerPage": self.PAGE_SIZE,
                            "page": page,
                        },
                    )

                    response.raise_for_status()
                    payload = response.json()

                    hits = payload.get("hits", [])
                    items = []

                    for hit in hits:
                        title = clean_text(
                            hit.get("title")
                            or hit.get("story_title")
                            or ""
                        )

                        body = clean_text(
                            hit.get("comment_text")
                            or hit.get("story_text")
                            or ""
                        )

                        object_id = hit.get("objectID")

                        if not title and not body:
                            continue

                        item_url = hit.get("url") or (
                            f"https://news.ycombinator.com/item?id={object_id}"
                        )

                        items.append(
                            CollectedSignal(
                                source_kind="hackernews",
                                source_name="Hacker News",
                                source_url="https://news.ycombinator.com/",
                                external_id=str(object_id),
                                title=title or body[:160],
                                body=body[:12000],
                                url=item_url,
                                author=hit.get("author"),
                                published_at=parse_date(
                                    hit.get("created_at")
                                ),
                                raw_metadata={
                                    "points": hit.get("points"),
                                    "num_comments": hit.get("num_comments"),
                                    "query": query,
                                    "hn_item_url": (
                                        f"https://news.ycombinator.com/item?id={object_id}"
                                    ),
                                },
                            )
                        )

                    next_page = page + 1
                    seen_for_query = next_page * self.PAGE_SIZE

                    nb_pages = min(
                        int(payload.get("nbPages", 0)),
                        self.MAX_RESULTS_PER_QUERY // self.PAGE_SIZE,
                    )

                    has_more = (
                        bool(hits)
                        and seen_for_query < per_query
                        and next_page < nb_pages
                    )

                    yield CollectedPage(
                        task_key=task_key,
                        query=query,
                        items=items,
                        next_cursor={"page": next_page},
                        has_more=has_more,
                    )

                    if not has_more:
                        break

                    page = next_page

    def collect(self, config: dict) -> list[CollectedSignal]:
        return [
            item
            for page in self.iter_pages(config, {})
            for item in page.items
        ]
