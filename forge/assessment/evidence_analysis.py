from forge.assessment.common import (
    connect,
    get_ideas,
    save_result,
    stable_hash,
)

VERSION = "1"


def analyze_evidence(connection, idea_id):
    signals = connection.execute(
        """
        SELECT
            s.id,
            s.source_id,
            s.url,
            s.author,
            s.published_at,
            s.collected_at,
            s.title,
            s.body,
            s.analysis_status
        FROM idea_signals link
        JOIN signals s ON s.id = link.signal_id
        WHERE link.idea_id = ?
        ORDER BY s.id
        """,
        (idea_id,),
    ).fetchall()

    source_ids = sorted({
        signal["source_id"]
        for signal in signals
        if signal["source_id"] is not None
    })

    urls = {
        signal["url"]
        for signal in signals
        if signal["url"]
    }

    statuses = {
        signal["analysis_status"]
        for signal in signals
    }

    return {
        "linked_signal_count": len(signals),
        "distinct_source_count": len(source_ids),
        "distinct_url_count": len(urls),
        "source_ids": source_ids,
        "signal_ids": [signal["id"] for signal in signals],
        "signals_with_author": sum(
            bool(signal["author"]) for signal in signals
        ),
        "signals_with_published_date": sum(
            bool(signal["published_at"]) for signal in signals
        ),
        "signals_with_body": sum(
            bool((signal["body"] or "").strip())
            for signal in signals
        ),
        "analysis_statuses": {
            status: sum(
                signal["analysis_status"] == status
                for signal in signals
            )
            for status in statuses
        },
        "evidence_note": (
            "Different source IDs do not necessarily represent "
            "independent reporting."
        ),
    }


def run(force=False):
    processed = 0
    skipped = 0

    with connect() as connection:
        ideas = get_ideas(connection)

        for idea in ideas:
            result = analyze_evidence(connection, idea["id"])
            input_hash = stable_hash(result)

            previous = connection.execute(
                """
                SELECT input_hash, version
                FROM idea_evidence_analysis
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

            save_result(
                connection,
                "idea_evidence_analysis",
                idea["id"],
                input_hash,
                result,
                VERSION,
            )
            processed += 1

    print(
        f"Evidence analysis: processed={processed}, skipped={skipped}"
    )


if __name__ == "__main__":
    run()