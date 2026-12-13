
import httpx

from forge.config import get_settings
from forge.collectors.common import (
    CollectedSignal,
    CollectedPage,
    parse_date,
    clean_text,
)


class GitHubCollector:
    API = "https://api.github.com/search/issues"
    PAGE_SIZE = 100
    MAX_RESULTS_PER_QUERY = 1000

    def iter_pages(self, config: dict, checkpoints: dict):
        settings = get_settings()

        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": settings.user_agent,
            "X-GitHub-Api-Version": "2022-11-28",
        }

        if settings.github_token:
            headers["Authorization"] = f"Bearer {settings.github_token}"

        per_query = min(
            int(config.get("per_query", self.MAX_RESULTS_PER_QUERY)),
            self.MAX_RESULTS_PER_QUERY,
        )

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

                while (page - 1) * self.PAGE_SIZE < per_query:
                    response = client.get(
                        self.API,
                        params={
                            "q": query,
                            "sort": config.get("sort", "updated"),
                            "order": config.get("order", "desc"),
                            "per_page": self.PAGE_SIZE,
                            "page": page,
                        },
                    )
                    response.raise_for_status()
                    payload = response.json()

                    items = []

                    for item in payload.get("items", []):
                        repo_url = item.get("repository_url", "")
                        repo = repo_url.replace(
                            "https://api.github.com/repos/", ""
                        )

                        html_url = item.get("html_url", "")
                        title = clean_text(item.get("title"))
                        body = clean_text(item.get("body", ""))[:12000]

                        items.append(
                            CollectedSignal(
                                source_kind="github_issue",
                                source_name=f"GitHub Issues: {repo or 'public'}",
                                source_url=repo_url or "https://github.com",
                                external_id=str(item.get("id") or html_url),
                                title=title,
                                body=body,
                                url=html_url,
                                author=(item.get("user") or {}).get("login"),
                                published_at=parse_date(item.get("created_at")),
                                raw_metadata={
                                    "repository": repo,
                                    "state": item.get("state"),
                                    "comments": item.get("comments", 0),
                                    "labels": [
                                        x.get("name")
                                        for x in item.get("labels", [])
                                    ],
                                    "query": query,
                                },
                            )
                        )

                    total_count = int(payload.get("total_count", 0))
                    incomplete = bool(payload.get("incomplete_results", False))

                    accessible_count = min(
                        total_count,
                        self.MAX_RESULTS_PER_QUERY,
                    )
                    accessible_pages = (
                        accessible_count + self.PAGE_SIZE - 1
                    ) // self.PAGE_SIZE

                    next_page = page + 1

                    source_exhausted = (
                        not incomplete
                        and (
                            total_count == 0
                            or (
                                total_count <= self.MAX_RESULTS_PER_QUERY
                                and next_page > accessible_pages
                            )
                        )
                    )

                    has_more = (
                        not source_exhausted
                        and bool(items)
                        and next_page <= accessible_pages
                        and page * self.PAGE_SIZE < per_query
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
