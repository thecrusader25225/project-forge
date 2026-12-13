import sqlite3
from pathlib import Path

DATABASE_PATH = Path(__file__).parent.parent / "data" / "forge_v2.db"


def get_connection():
    """Open a connection to the Forge database."""
    connection = sqlite3.connect(DATABASE_PATH)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def execute(query, parameters=()):
    """Execute a query and return its results."""
    with get_connection() as connection:
        return connection.execute(query, parameters).fetchall()


def execute_write(query, parameters=()):
    """Execute an INSERT, UPDATE, or DELETE."""
    with get_connection() as connection:
        cursor = connection.execute(query, parameters)
        return cursor.rowcount


def check_database():
    """Check whether the database is accessible."""
    with get_connection() as connection:
        return connection.execute("SELECT 1").fetchone() is not None