import time
import httpx
from datetime import datetime, timezone
from forge.config import get_settings
from forge.collectors.common import (
    CollectedSignal,
    CollectedPage,
    parse_date,
    clean_text,
)


class StackOverflowCollector:
    API = "https://api.stackexchange.com/2.3/search/advanced"
    PAGE_SIZE = 100
    MAX_PAGES = 25

    def iter_pages(self, config: dict, checkpoints: dict):
        settings = get_settings()

        per_query = min(
            int(config.get("per_query", 1000)),
            self.PAGE_SIZE * self.MAX_PAGES,
        )

        headers = {"User-Agent": settings.user_agent}

        with httpx.Client(
            timeout=settings.request_timeout_seconds,
            headers=headers,
        ) as client:

            for query in config.get("queries", []):
                task_key = query.strip()
                checkpoint = checkpoints.get(task_key, {})

                if checkpoint.get("backfill_complete", False):
                    continue

                page = int(checkpoint.get("page", 1))

                while (
                    (page - 1) * self.PAGE_SIZE < per_query
                    and page <= self.MAX_PAGES
                ):
                    response = client.get(
                        self.API,
                        params={
                            "site": "stackoverflow",
                            "q": query,
                            "page": page,
                            "pagesize": self.PAGE_SIZE,
                            "order": "desc",
                            "sort": "creation",
                            "filter": "withbody",
                        },
                    )

                    response.raise_for_status()
                    payload = response.json()

                    # Respect Stack Exchange API throttling.
                    backoff = int(payload.get("backoff", 0))
                    if backoff > 0:
                        time.sleep(backoff)

                    items = []

                    for question in payload.get("items", []):
                        question_id = question.get("question_id")
                        title = clean_text(question.get("title", ""))
                        body = clean_text(question.get("body", ""))

                        if not question_id or not title:
                            continue

                        question_url = question.get(
                            "link",
                            f"https://stackoverflow.com/questions/{question_id}",
                        )

                        items.append(
                            CollectedSignal(
                                source_kind="stackoverflow_question",
                                source_name="Stack Overflow",
                                source_url="https://stackoverflow.com/",
                                external_id=str(question_id),
                                title=title,
                                body=body[:12000],
                                url=question_url,
                                author=str(
                                    (question.get("owner") or {}).get("display_name", "")
                                ) or None,
                                published_at=datetime.fromtimestamp(
                                int(question["creation_date"]),
                                    tz=timezone.utc,
                                ),
                                raw_metadata={
                                    "query": query,
                                    "tags": question.get("tags", []),
                                    "score": question.get("score", 0),
                                    "view_count": question.get("view_count", 0),
                                    "answer_count": question.get("answer_count", 0),
                                    "accepted_answer_id": question.get(
                                        "accepted_answer_id"
                                    ),
                                    "is_answered": question.get("is_answered", False),
                                    "last_activity_date": question.get(
                                        "last_activity_date"
                                    ),
                                },
                            )
                        )

                    api_has_more = bool(payload.get("has_more", False))
                    next_page = page + 1

                    source_exhausted = not api_has_more

                    has_more = (
                        api_has_more
                        and next_page <= self.MAX_PAGES
                        and next_page * self.PAGE_SIZE < per_query
                    )

                    yield CollectedPage(
                        task_key=task_key,
                        query=query,
                        items=items,
                        next_cursor={"page": next_page},
                        has_more=has_more,
                        source_exhausted=source_exhausted,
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
