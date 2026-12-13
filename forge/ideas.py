"""Read and manage Ideas stored in the Forge database."""

from contextlib import closing

from forge.database import get_connection


def get_all_ideas(limit=None, offset=0):
    """Return Ideas ordered by ID."""
    query = "SELECT * FROM ideas ORDER BY id"
    parameters = []

    if limit is not None:
        query += " LIMIT ?"
        parameters.append(limit)

    if offset:
        query += " OFFSET ?"
        parameters.append(offset)

    with closing(get_connection()) as connection:
        rows = connection.execute(query, parameters).fetchall()
        return [dict(row) for row in rows]


def get_idea(idea_id):
    """Return one Idea, or None if it does not exist."""
    with closing(get_connection()) as connection:
        row = connection.execute(
            "SELECT * FROM ideas WHERE id = ?",
            (idea_id,),
        ).fetchone()
        return dict(row) if row else None


def search_ideas(query, limit=20):
    """Search Idea text fields using a case-insensitive substring match."""
    term = f"%{query.strip()}%"
    with closing(get_connection()) as connection:
        rows = connection.execute(
            """
            SELECT *
            FROM ideas
            WHERE statement LIKE ?
               OR job_to_be_done LIKE ?
               OR category LIKE ?
            ORDER BY id
            LIMIT ?
            """,
            (term, term, term, limit),
        ).fetchall()
        return [dict(row) for row in rows]


def get_ideas_by_category(category):
    """Return all Ideas in a category."""
    with closing(get_connection()) as connection:
        rows = connection.execute(
            "SELECT * FROM ideas WHERE category = ? ORDER BY id",
            (category,),
        ).fetchall()
        return [dict(row) for row in rows]


def get_ideas_by_status(status):
    """Return all Ideas with a given status."""
    with closing(get_connection()) as connection:
        rows = connection.execute(
            "SELECT * FROM ideas WHERE status = ? ORDER BY id",
            (status,),
        ).fetchall()
        return [dict(row) for row in rows]


def get_idea_evidence(idea_id):
    """Return the Signals linked to an Idea, including link contribution."""
    with closing(get_connection()) as connection:
        rows = connection.execute(
            """
            SELECT
                signals.*,
                idea_signals.contribution AS contribution,
                idea_signals.created_at AS linked_at
            FROM idea_signals
            JOIN signals ON signals.id = idea_signals.signal_id
            WHERE idea_signals.idea_id = ?
            ORDER BY signals.id
            """,
            (idea_id,),
        ).fetchall()
        return [dict(row) for row in rows]


def count_ideas():
    """Return the total number of Ideas."""
    with closing(get_connection()) as connection:
        return connection.execute(
            "SELECT COUNT(*) FROM ideas"
        ).fetchone()[0]


def count_by_category():
    """Return Idea counts grouped by category."""
    with closing(get_connection()) as connection:
        rows = connection.execute(
            """
            SELECT category, COUNT(*) AS total
            FROM ideas
            GROUP BY category
            ORDER BY total DESC, category
            """
        ).fetchall()
        return [dict(row) for row in rows]
