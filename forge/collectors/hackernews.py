import httpx
from forge.config import get_settings
from forge.collectors.common import CollectedSignal, parse_date, clean_text


class HackerNewsCollector:
    API = "https://hn.algolia.com/api/v1/search_by_date"

    def collect(self, config: dict) -> list[CollectedSignal]:
        settings = get_settings()
        results = []
        per_query = min(int(config.get("per_query", settings.max_items_per_query)),
                        settings.max_items_per_query)
        with httpx.Client(timeout=settings.request_timeout_seconds,
                          headers={"User-Agent": settings.user_agent}) as client:
            for query in config.get("queries", []):
                response = client.get(self.API, params={
                    "query": query,
                    "tags": "story,comment",
                    "hitsPerPage": per_query,
                })
                response.raise_for_status()
                for hit in response.json().get("hits", []):
                    title = clean_text(hit.get("title") or hit.get("story_title") or "")
                    body = clean_text(hit.get("comment_text") or hit.get("story_text") or "")
                    url = hit.get("url") or (
                        f"https://news.ycombinator.com/item?id={hit.get('objectID')}"
                    )
                    if not title and not body:
                        continue
                    results.append(CollectedSignal(
                        source_kind="hackernews",
                        source_name="Hacker News",
                        source_url="https://news.ycombinator.com/",
                        external_id=str(hit.get("objectID")),
                        title=title or body[:160],
                        body=body[:12000],
                        url=url,
                        author=hit.get("author"),
                        published_at=parse_date(hit.get("created_at")),
                        raw_metadata={
                            "points": hit.get("points"),
                            "num_comments": hit.get("num_comments"),
                            "query": query,
                            "hn_item_url": f"https://news.ycombinator.com/item?id={hit.get('objectID')}",
                        },
                    ))
        return results
