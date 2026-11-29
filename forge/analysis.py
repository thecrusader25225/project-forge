import json
import re
from collections import Counter
import httpx
from forge.config import get_settings

CATEGORIES = {
    "Developer Tools", "DevOps", "Networking", "Data", "Security",
    "Productivity", "Computer Vision", "Robotics", "Desktop Software", "Other",
}


QUALIFICATION_VERSION = 1

SYSTEM_PROMPT = """You are Project Forge's software-problem qualification engine.

Your task is to determine whether each public signal contains evidence of a
problem that could justify building an independent software product.

Analyse every signal independently. Do not assume that a GitHub issue represents
market demand. Do not infer recurring demand from a single report.

Classify each signal using exactly one of:
- actionable_complaint: a concrete problem experienced by a user
- feature_request: a clearly expressed unmet software capability
- security_issue: a concrete security vulnerability or security-related need
- technical_discussion: technical discussion without a sufficiently clear product need
- product_announcement: announcement or release of a product or capability
- general_technology_news: general technology news or editorial content
- internal_project_coordination: project-specific task boards, agent coordination,
  work queues, planning threads, execution logs or internal workflow discussions
- irrelevant: spam, unrelated content, unusable or insufficient information

A signal is a product opportunity candidate only if:
1. It describes a concrete software problem or unmet need.
2. There is a plausible affected user.
3. An independent application or tool could reasonably address the problem.
4. The signal contains enough information to formulate the problem.

Do not mark internal coordination, project-specific agent logs, announcements,
general news or vague technical discussions as product opportunity candidates.

A security vulnerability report is not automatically a product opportunity.
Assess whether it describes a broader unmet need rather than merely reporting
one vulnerable dependency.

Return ONLY valid JSON in this exact shape:
{
  "analyses": [
    {
      "signal_id": 1,
      "classification": "actionable_complaint",
      "is_product_opportunity_candidate": true,
      "problem_statement": "A concise, normalized description of the underlying problem.",
      "opportunity_title": "Short product opportunity title",
      "affected_user": "The user affected by the problem",
      "target_user": "The likely target user",
      "category": "Developer Tools",
      "proposed_solution": "A plausible independent software solution",
      "severity": 3,
      "pain_level": "medium",
      "evidence_strength": "medium",
      "keywords": ["keyword1", "keyword2"],
      "rejection_reason": null
    }
  ]
}

Use these categories:
Developer Tools, DevOps, Networking, Data, Security, Productivity,
Computer Vision, Robotics, Desktop Software, Other.

Severity must be an integer from 1 to 5.
pain_level must be low, medium, high or unknown.
evidence_strength must be low, medium or high.

If the signal is not a candidate, set is_product_opportunity_candidate to false
and explain why in rejection_reason.

Keep problem statements concise and describe the underlying user problem,
not merely a restatement of the issue title.

Include exactly one result for every supplied signal_id.
Do not invent users, demand, market size, competitors or facts.
"""


def heuristic_analysis(title: str, body: str) -> dict:
    """Conservative fallback used only when local model analysis fails."""
    text = f"{title} {body}".lower()

    coordination_markers = [
        "coordination hub", "team board", "work queue",
        "standing cloud lanes", "agent coordination",
        "coordination channel", "continued from #",
        "execution log", "decision log", "builder account",
    ]

    announcement_markers = [
        "announcing", "introducing", "released", "launches",
        "release notes", "new product", "now available",
    ]

    news_markers = [
        "industry trends", "market trends", "the future of",
        "state of the", "age of ai", "company news",
    ]

    security_markers = [
        "vulnerability", "cve-", "security advisory",
        "remote code execution", "sql injection",
    ]

    feature_markers = [
        "feature request", "would be nice", "wish there was",
        "missing feature", "please add", "support for",
    ]

    complaint_markers = [
        "crashes", "crash", "broken", "fails", "failure",
        "cannot", "can't", "unable to", "does not work",
        "doesn't work", "memory leak", "workaround",
    ]

    if any(marker in text for marker in coordination_markers):
        classification = "internal_project_coordination"
    elif any(marker in text for marker in announcement_markers):
        classification = "product_announcement"
    elif any(marker in text for marker in news_markers):
        classification = "general_technology_news"
    elif any(marker in text for marker in security_markers):
        classification = "security_issue"
    elif any(marker in text for marker in feature_markers):
        classification = "feature_request"
    elif any(marker in text for marker in complaint_markers):
        classification = "actionable_complaint"
    else:
        classification = "irrelevant"

    candidate = (
        classification in {
            "actionable_complaint",
            "feature_request",
            "security_issue",
        }
        and len(text) > 80
    )

    categories = {
        "Developer Tools": ["ide", "debug", "git", "code", "api", "cli"],
        "DevOps": ["docker", "kubernetes", "deploy", "pipeline", "container"],
        "Networking": ["network", "ssh", "dns", "vpn", "latency"],
        "Data": ["dataset", "csv", "database", "analytics"],
        "Security": ["security", "vulnerability", "auth", "permission"],
        "Computer Vision": ["image", "opencv", "vision", "annotation"],
        "Robotics": ["drone", "robot", "sensor", "telemetry", "flight"],
        "Desktop Software": ["desktop", "windows", "linux", "offline", "gui"],
        "Productivity": ["workflow", "task", "manage", "productivity"],
    }

    scores = {
        category: sum(1 for word in words if word in text)
        for category, words in categories.items()
    }

    category = (
        max(scores, key=scores.get)
        if max(scores.values(), default=0)
        else "Other"
    )

    problem = title.strip() if candidate else ""

    return {
        "classification": classification,
        "is_product_opportunity_candidate": candidate,
        "is_actionable": candidate,
        "problem_statement": problem,
        "opportunity_title": title[:120],
        "affected_user": "Not established",
        "target_user": "Not established",
        "category": category,
        "proposed_solution": "",
        "severity": 2 if candidate else 1,
        "pain_level": "unknown",
        "evidence_strength": "low",
        "keywords": [],
        "rejection_reason": (
            None if candidate
            else "Conservative heuristic could not establish a product opportunity."
        ),
        "qualification_version": QUALIFICATION_VERSION,
        "analysis_mode": "heuristic_fallback",
    }


def _normalise(parsed: dict, title: str) -> dict:
    """Validate and normalize model output before it reaches the database."""
    classifications = {
        "actionable_complaint",
        "feature_request",
        "security_issue",
        "technical_discussion",
        "product_announcement",
        "general_technology_news",
        "internal_project_coordination",
        "irrelevant",
    }

    categories = {
        "Developer Tools", "DevOps", "Networking", "Data", "Security",
        "Productivity", "Computer Vision", "Robotics", "Desktop Software", "Other",
    }

    classification = parsed.get("classification", "irrelevant")
    if classification not in classifications:
        classification = "irrelevant"

    category = parsed.get("category", "Other")
    if category not in categories:
        category = "Other"

    pain = parsed.get("pain_level", "unknown")
    if pain not in {"low", "medium", "high", "unknown"}:
        pain = "unknown"

    evidence = parsed.get("evidence_strength", "low")
    if evidence not in {"low", "medium", "high"}:
        evidence = "low"

    try:
        severity = int(parsed.get("severity", 1))
    except (TypeError, ValueError):
        severity = 1
    severity = max(1, min(5, severity))

    problem = str(parsed.get("problem_statement") or "").strip()
    title_value = str(parsed.get("opportunity_title") or title).strip()

    # The model cannot override these classification-level restrictions.
    allowed_classes = {
        "actionable_complaint",
        "feature_request",
        "security_issue",
    }

    candidate = (
        classification in allowed_classes
        and parsed.get("is_product_opportunity_candidate") is True
        and bool(problem)
        and len(problem) >= 20
    )

    rejection_reason = parsed.get("rejection_reason")
    if not candidate and not rejection_reason:
        rejection_reason = (
            "Signal did not meet the product-opportunity qualification criteria."
        )

    return {
        "classification": classification,
        "is_product_opportunity_candidate": candidate,
        "is_actionable": candidate,
        "problem_statement": problem if candidate else "",
        "opportunity_title": title_value[:300],
        "affected_user": str(parsed.get("affected_user") or "Not established")[:300],
        "target_user": str(parsed.get("target_user") or "Not established")[:300],
        "category": category,
        "proposed_solution": str(parsed.get("proposed_solution") or "")[:5000],
        "severity": severity,
        "pain_level": pain,
        "evidence_strength": evidence,
        "keywords": [
            str(keyword)[:80]
            for keyword in parsed.get("keywords", [])[:12]
            if isinstance(keyword, str)
        ],
        "rejection_reason": str(rejection_reason)[:500] if rejection_reason else None,
        "qualification_version": QUALIFICATION_VERSION,
        "analysis_mode": "ollama",
    }


class OllamaAnalyzer:
    def _post(self, system: str, prompt: str) -> dict:
        settings = get_settings()
        with httpx.Client(timeout=settings.ollama_timeout_seconds) as client:
            response = client.post(
                f"{settings.ollama_base_url.rstrip('/')}/api/chat",
                json={"model": settings.ollama_model, "stream": False, "format": "json",
                      "think": False,
                      "messages": [{"role": "system", "content": system},
                                   {"role": "user", "content": prompt}],
                      "options": {"temperature": 0.1, "num_predict": 2400}},
            )
            response.raise_for_status()
            return json.loads(response.json()["message"]["content"])

    def analyze_batch(self, signals: list) -> dict[int, dict]:
        """Analyse up to eight signals in one Ollama request; returns results keyed by ID."""
        settings = get_settings()
        if not settings.ollama_enabled:
            return {s.id: heuristic_analysis(s.title, s.body) for s in signals}
        payload = [{"signal_id": s.id, "source": s.source.kind, "url": s.url,
                    "title": s.title[:500], "body": (s.body or "")[:1800]} for s in signals]
        try:
            parsed = self._post(SYSTEM_PROMPT, json.dumps({"signals": payload}, ensure_ascii=False))
            results = {}
            for item in parsed.get("analyses", []):
                try:
                    signal_id = int(item["signal_id"])
                except (KeyError, TypeError, ValueError):
                    continue
                source = next((s for s in signals if s.id == signal_id), None)
                if source is not None:
                    results[signal_id] = _normalise(item, source.title)
            # Missing or malformed entries get a deterministic fallback, not another slow call.
            for signal in signals:
                if signal.id not in results:
                    fallback = heuristic_analysis(signal.title, signal.body)
                    fallback["analysis_error"] = "Ollama batch response omitted this signal"
                    results[signal.id] = fallback
            return results
        except Exception as exc:
            results = {}
            for signal in signals:
                fallback = heuristic_analysis(signal.title, signal.body)
                fallback["analysis_error"] = str(exc)[:300]
                results[signal.id] = fallback
            return results

    def analyze(self, title: str, body: str, source: str, url: str) -> dict:
        """Compatibility path for one-off callers; the pipeline uses analyze_batch."""
        settings = get_settings()
        if not settings.ollama_enabled:
            return heuristic_analysis(title, body)
        prompt = f"Source: {source}\nURL: {url}\nTitle: {title}\nBody: {(body or '')[:3000]}"
        try:
            parsed = self._post(SYSTEM_PROMPT, json.dumps({"signals": [{"signal_id": 1,
                "source": source, "url": url, "title": title[:500], "body": (body or '')[:1800]}]}))
            item = parsed["analyses"][0]
            return _normalise(item, title)
        except Exception as exc:
            result = heuristic_analysis(title, body)
            result["analysis_error"] = str(exc)[:300]
            return result
