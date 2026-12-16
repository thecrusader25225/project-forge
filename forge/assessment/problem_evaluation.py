import json
import ollama

from forge.assessment.common import (
    connect,
    get_ideas,
    save_result,
    stable_hash,
)

MODEL = "qwen3:8b"
VERSION = "2"

PARAMETERS = [
    "severity",
    "frequency",
    "user_breadth",
    "economic_impact",
    "productivity_impact",
    "urgency",
    "unmet_need",
]


def get_idea_context(connection, idea):
    signals = connection.execute(
        """
        SELECT s.id, s.title, s.body, s.url, s.author, s.published_at
        FROM idea_signals link
        JOIN signals s ON s.id = link.signal_id
        WHERE link.idea_id = ?
        ORDER BY s.id
        """,
        (idea["id"],),
    ).fetchall()

    text_analysis = connection.execute(
        """
        SELECT result_json FROM idea_text_analysis
        WHERE idea_id = ?
        """,
        (idea["id"],),
    ).fetchone()

    evidence_analysis = connection.execute(
        """
        SELECT result_json FROM idea_evidence_analysis
        WHERE idea_id = ?
        """,
        (idea["id"],),
    ).fetchone()

    return {
        "idea": {
            "id": idea["id"],
            "statement": idea["statement"],
            "job_to_be_done": idea["job_to_be_done"],
            "affected_users": idea["affected_users"],
            "category": idea["category"],
        },
        "text_analysis": (
            json.loads(text_analysis["result_json"])
            if text_analysis else None
        ),
        "evidence_analysis": (
            json.loads(evidence_analysis["result_json"])
            if evidence_analysis else None
        ),
        "signals": [
            {
                "id": signal["id"],
                "title": signal["title"],
                "body": (signal["body"] or "")[:1500],
                "url": signal["url"],
                "author": signal["author"],
                "published_at": signal["published_at"],
            }
            for signal in signals
        ],
    }


def build_prompt(context):
    return f"""
/no_think

You are evaluating the quality and significance of a reported problem.

Evaluate the following seven parameters independently:

1. severity: How serious are the consequences of this problem?

2. frequency: How frequently does the problem occur?

Evaluate frequency using:
- Measured occurrence rates (e.g. 9 failures in 253 runs).
- Explicit recurrence statements (e.g. happens every deployment).
- Repeated reports from independent users.
- Recurring problems inherent in a repeated workflow.

Scoring guidance:
1 = Rare or exceptional
2 = Occasional
3 = Sometimes
4 = Frequent
5 = Very frequent or nearly every occurrence

Important:
- Do not require daily, weekly, or monthly frequency.
- A measured failure rate is valid frequency evidence.
- Distinguish the number of reports from the frequency of the underlying problem.
- Multiple reports alone do not establish recurrence.
- A single isolated incident without recurrence information should receive null.
- Cite the Signal IDs supporting the frequency assessment.
- Explain the evidence type used.

3. user_breadth: How broad is the affected user population?
4. economic_impact: How significant is its financial cost or loss?
5. productivity_impact: How much time, effort, or productivity does it affect?
6. urgency: How urgently do affected users need a solution?
7. unmet_need: How inadequately do existing solutions address it?

Scoring:
- 1 = very low
- 2 = low
- 3 = moderate
- 4 = high
- 5 = very high
- null = insufficient evidence to make a reasonable assessment
- For measured rates, calculate the occurrence percentage.
- Consider the denominator, not just the number of failures.
- A low failure percentage must not automatically receive a high score.
- Explain the measured rate when numerical evidence is available.
- Do not assume that a measured rate from one environment
  represents all users or environments.

Rules:
- Evaluate only what the supplied evidence supports.
- Do not invent statistics, user counts, financial figures, or facts.
- Do not treat repeated reports as proof of a large affected population.
- Distinguish explicit evidence from reasonable inference.
- Use null when evidence is insufficient.
- Every parameter must have a concise explanation.
- Include only Signal IDs that genuinely support the assessment.
- An empty signal_ids list is valid.
- uncertainty must be "low", "medium", or "high".
- Return valid JSON only. No Markdown or additional text.
- Do not assign a numerical score based solely on hypothetical consequences.
- For productivity impact, require evidence of actual time, effort, workflow disruption, or recurring workarounds. Otherwise return null.
- For frequency, do not return null merely because a time-based
frequency is unavailable. A measured occurrence rate is sufficient.

EXPLANATION REQUIREMENTS:

- Each explanation must contain no more than 20 words.
- Prefer one concise sentence.
- Avoid repeating the parameter definition.
- State the actual evidence or why evidence is insufficient.
- Do not repeat information already captured by the score or Signal IDs.
- Never sacrifice evidence accuracy for brevity.

IMPORTANT: Keep these dimensions independent.

- A problem being unsolved does not automatically make it urgent.
- A problem being inconvenient does not automatically make it severe.
- A niche user group does not automatically mean low severity.
- A feature request does not automatically imply productivity loss.
- Existing alternatives being inadequate does not establish economic impact.
- Do not use the same reasoning to justify multiple scores unless the evidence independently supports each dimension.

Required JSON structure:

{{
  "severity": {{
    "score": 1,
    "explanation": "Explanation",
    "signal_ids": [1],
    "uncertainty": "medium"
  }},
  "frequency": {{
    "score": null,
    "explanation": "Insufficient evidence",
    "signal_ids": [],
    "uncertainty": "high"
  }},
  "user_breadth": {{}},
  "economic_impact": {{}},
  "productivity_impact": {{}},
  "urgency": {{}},
  "unmet_need": {{}}
}}

For the remaining parameters, use the same structure as the first two.

INPUT:
{json.dumps(context, ensure_ascii=False)}
"""


def validate_result(result, valid_signal_ids):
    if not isinstance(result, dict):
        raise ValueError("Output must be a JSON object")

    for parameter in PARAMETERS:
        item = result.get(parameter)

        if not isinstance(item, dict):
            raise ValueError(f"Missing parameter: {parameter}")

        score = item.get("score")

        if score is not None and (
            isinstance(score, bool)
            or not isinstance(score, int)
            or score not in range(1, 6)
        ):
            raise ValueError(f"Invalid score for {parameter}")

        if not isinstance(item.get("explanation"), str):
            raise ValueError(f"Invalid explanation for {parameter}")

        signal_ids = item.get("signal_ids")

        if not isinstance(signal_ids, list):
            raise ValueError(f"Invalid signal_ids for {parameter}")

        if not all(
            isinstance(signal_id, int)
            and signal_id in valid_signal_ids
            for signal_id in signal_ids
        ):
            raise ValueError(f"Unknown Signal ID for {parameter}")

        if item.get("uncertainty") not in ("low", "medium", "high"):
            raise ValueError(f"Invalid uncertainty for {parameter}")

    return {
        parameter: result[parameter]
        for parameter in PARAMETERS
    }

def evaluate_idea(context):
    valid_signal_ids = {
        signal["id"] for signal in context["signals"]
    }

    prompt = build_prompt(context)
    last_error = None

    for attempt in range(3):
        try:
            response = ollama.chat(
                model=MODEL,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "You are a careful evidence-based problem evaluator. "
                            "Return only valid JSON matching the requested schema."
                        ),
                    },
                    {
                        "role": "user",
                        "content": prompt,
                    },
                ],
                format="json",
                options={"temperature": 0.1},
            )
            print(
                f"Input tokens: {response.get('prompt_eval_count', 'unknown')}, "
                f"Output tokens: {response.get('eval_count', 'unknown')}"
            )
            result = json.loads(
                response["message"]["content"]
            )

            return validate_result(result, valid_signal_ids)

        except (ValueError, json.JSONDecodeError) as error:
            last_error = error
            prompt = (
                build_prompt(context)
                + f"\nYour previous response failed validation: {error}."
                + "\nCorrect the issue and return the complete JSON."
            )

    raise ValueError(
        f"Invalid model output after 3 attempts: {last_error}"
    )

def run(force=False, limit=None, offset=0):
    processed = 0
    skipped = 0
    failed = 0

    with connect() as connection:
        ideas = get_ideas(connection)

        ideas = ideas[offset:]
        
        if limit is not None:
            ideas = ideas[:limit]

        for idea in ideas:
            try:
                context = get_idea_context(connection, idea)
                input_hash = stable_hash(context)

                previous = connection.execute(
                    """
                    SELECT input_hash, version
                    FROM idea_problem_evaluations
                    WHERE idea_id = ?
                    """,
                    (idea["id"],),
                ).fetchone()

                if (
                    not force
                    and previous
                    and previous["input_hash"] == input_hash
                    and previous["version"] == VERSION
                ):
                    skipped += 1
                    continue

                result = evaluate_idea(context)

                save_result(
                    connection,
                    "idea_problem_evaluations",
                    idea["id"],
                    input_hash,
                    result,
                    VERSION,
                )

                connection.commit()
                processed += 1

                print(f"Evaluated Idea {idea['id']}")

            except Exception as error:
                connection.rollback()
                failed += 1
                print(f"Failed Idea {idea['id']}: {error}")

    print(
        f"Problem evaluation: processed={processed}, "
        f"skipped={skipped}, failed={failed}"
    )