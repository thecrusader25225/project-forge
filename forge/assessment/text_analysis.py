
import re

from forge.assessment.common import (
    connect,
    get_ideas,
    save_result,
    stable_hash,
)

WORD_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_+#.-]*")
URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)

VERSION = "1"


def analyze_text(idea):
    statement = idea["statement"] or ""
    job = idea["job_to_be_done"] or ""
    text = f"{statement} {job}".strip()

    words = WORD_RE.findall(text)
    lower_words = [word.lower() for word in words]

    return {
        "character_count": len(text),
        "word_count": len(words),
        "unique_word_count": len(set(lower_words)),
        "unique_word_ratio": (
            round(len(set(lower_words)) / len(words), 4)
            if words else None
        ),
        "url_count": len(URL_RE.findall(text)),
        "has_question_mark": "?" in text,
        "has_error_language": any(
            term in lower_words
            for term in ["error", "failed", "failure", "broken", "crash", "bug"]
        ),
        "technical_terms": [
            word for word in words
            if any(char.isupper() for char in word)
            or any(char in word for char in "_+#.")
        ][:30],
    }


def run(force=False):
    processed = 0
    skipped = 0

    with connect() as connection:
        ideas = get_ideas(connection)

        for idea in ideas:
            input_data = {
                "statement": idea["statement"],
                "job_to_be_done": idea["job_to_be_done"],
            }

            input_hash = stable_hash(input_data)

            previous = connection.execute(
                """
                SELECT input_hash, version
                FROM idea_text_analysis
                WHERE idea_id = ?
                """,
                (idea["id"],)
            ).fetchone()

            if (
                not force
                and previous
                and previous["input_hash"] == input_hash
                and previous["version"] == VERSION
            ):
                skipped += 1
                continue

            result = analyze_text(idea)

            save_result(
                connection,
                "idea_text_analysis",
                idea["id"],
                input_hash,
                result,
                VERSION,
            )

            processed += 1

    print(f"Text analysis: processed={processed}, skipped={skipped}")


if __name__ == "__main__":
    run()
