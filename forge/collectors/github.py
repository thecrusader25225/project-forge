import httpx
from forge.config import get_settings
from forge.collectors.common import CollectedSignal, parse_date, clean_text


class GitHubCollector:
    API = "https://api.github.com/search/issues"

    def collect(self, config: dict) -> list[CollectedSignal]:
        settings = get_settings()
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": settings.user_agent,
            "X-GitHub-Api-Version": "2022-11-28",
        }
        token = settings.github_token
        if token:
            headers["Authorization"] = f"Bearer {token}"

        results = []
        queries = config.get("queries", [])
        per_query = min(int(config.get("per_query", settings.max_items_per_query)),
                        settings.max_items_per_query)
        with httpx.Client(timeout=settings.request_timeout_seconds, headers=headers) as client:
            for query in queries:
                response = client.get(self.API, params={
                    "q": query,
                    "sort": config.get("sort", "updated"),
                    "order": config.get("order", "desc"),
                    "per_page": per_query,
                })
                response.raise_for_status()
                payload = response.json()
                for item in payload.get("items", []):
                    repo = item.get("repository_url", "").replace(
                        "https://api.github.com/repos/", ""
                    )
                    title = clean_text(item.get("title"))
                    body = clean_text(item.get("body", ""))[:12000]
                    results.append(CollectedSignal(
                        source_kind="github_issue",
                        source_name=f"GitHub Issues: {repo or 'public'}",
                        source_url=item.get("repository_url", "https://github.com"),
                        external_id=str(item.get("id") or item.get("html_url")),
                        title=title,
                        body=body,
                        url=item.get("html_url", ""),
                        author=(item.get("user") or {}).get("login"),
                        published_at=parse_date(item.get("created_at")),
                        raw_metadata={
                            "repository": repo,
                            "state": item.get("state"),
                            "comments": item.get("comments", 0),
                            "labels": [x.get("name") for x in item.get("labels", [])],
                            "query": query,
                        },
                    ))
        return results
