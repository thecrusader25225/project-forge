
from forge.assessment.common import connect

TABLES = [
    "idea_text_analysis",
    "idea_evidence_analysis",
    "idea_problem_evaluations",
    "idea_discovery_evaluations",
    "idea_feasibility_evaluations",
    "idea_market_evaluations",
    "idea_criticisms",
    "idea_rankings",
]


def create_tables():
    with connect() as connection:
        for table in TABLES:
            connection.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {table} (
                    idea_id INTEGER PRIMARY KEY
                        REFERENCES ideas(id) ON DELETE CASCADE,
                    input_hash TEXT NOT NULL,
                    version TEXT NOT NULL,
                    result_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )

    print(f"Assessment tables ready: {len(TABLES)}")


if __name__ == "__main__":
    create_tables()
