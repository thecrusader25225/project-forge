#!/usr/bin/env python3
"""Copy the original Forge Ideas and their evidence into a clean SQLite database."""

import argparse
import sqlite3
import sys
from pathlib import Path

TABLES = ("sources", "ideas", "signals", "idea_signals")


def table_count(connection, table):
    return connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]


def migrate(source_path, destination_path):
    source_path = source_path.resolve()
    destination_path = destination_path.resolve()

    if not source_path.is_file():
        raise FileNotFoundError(f"Source database not found: {source_path}")
    if source_path == destination_path:
        raise ValueError("Source and destination must be different files.")
    if destination_path.exists():
        raise FileExistsError(
            f"Destination already exists: {destination_path}\n"
            "Choose another output name. The script will not overwrite a database."
        )

    destination_path.parent.mkdir(parents=True, exist_ok=True)
    source = sqlite3.connect(source_path)
    target = sqlite3.connect(destination_path)

    try:
        target.execute("PRAGMA foreign_keys = ON")
        target.execute("ATTACH DATABASE ? AS old_db", (str(source_path),))

        existing_tables = {
            row[0]
            for row in target.execute(
                "SELECT name FROM old_db.sqlite_master WHERE type='table'"
            )
        }
        missing = set(TABLES) - existing_tables
        if missing:
            raise RuntimeError(f"Missing required tables in source: {sorted(missing)}")

        expected_counts = {table: table_count(source, table) for table in TABLES}

        with target:
            # Keep the original table definitions, constraints and foreign keys.
            for table in TABLES:
                row = target.execute(
                    "SELECT sql FROM old_db.sqlite_master WHERE type='table' AND name=?",
                    (table,),
                ).fetchone()
                if not row or not row[0]:
                    raise RuntimeError(f"Could not read CREATE TABLE statement for {table}")
                target.execute(row[0])

            # Preserve original IDs and values.
            for table in TABLES:
                target.execute(
                    f'INSERT INTO main."{table}" SELECT * FROM old_db."{table}"'
                )

            # Recreate explicit indexes.
            indexes = target.execute(
                """SELECT sql FROM old_db.sqlite_master
                   WHERE type='index' AND tbl_name IN (?, ?, ?, ?)
                     AND sql IS NOT NULL ORDER BY name""",
                TABLES,
            ).fetchall()
            for (sql,) in indexes:
                target.execute(sql)

        actual_counts = {table: table_count(target, table) for table in TABLES}
        if actual_counts != expected_counts:
            raise RuntimeError(
                f"Row-count mismatch. Expected {expected_counts}; got {actual_counts}"
            )

        # Compare every column in both directions, not just the row counts.
        for table in TABLES:
            columns = [
                row[1] for row in target.execute(f'PRAGMA table_info("{table}")')
            ]
            column_list = ", ".join(f'"{column}"' for column in columns)
            old_only = target.execute(
                f"""SELECT COUNT(*) FROM (
                    SELECT {column_list} FROM old_db."{table}"
                    EXCEPT SELECT {column_list} FROM main."{table}"
                )"""
            ).fetchone()[0]
            new_only = target.execute(
                f"""SELECT COUNT(*) FROM (
                    SELECT {column_list} FROM main."{table}"
                    EXCEPT SELECT {column_list} FROM old_db."{table}"
                )"""
            ).fetchone()[0]
            if old_only or new_only:
                raise RuntimeError(
                    f"Data mismatch in {table}: {old_only} original-only rows, "
                    f"{new_only} new-only rows"
                )

        foreign_key_errors = target.execute("PRAGMA foreign_key_check").fetchall()
        if foreign_key_errors:
            raise RuntimeError(f"Foreign-key check failed: {foreign_key_errors[:10]}")

        print("Migration completed and validated.")
        for table in TABLES:
            print(f"  {table}: {actual_counts[table]} rows")
        print(f"New database: {destination_path}")

    except Exception:
        target.close()
        source.close()
        if destination_path.exists():
            destination_path.unlink()
        raise
    else:
        target.execute("DETACH DATABASE old_db")
        target.close()
        source.close()


def main():
    parser = argparse.ArgumentParser(
        description="Copy Forge Ideas and their evidence into a clean SQLite database."
    )
    parser.add_argument("--source", type=Path, default=Path("data/forge.db"))
    parser.add_argument("--destination", type=Path, default=Path("data/forge_v2.db"))
    args = parser.parse_args()
    try:
        migrate(args.source, args.destination)
    except Exception as error:
        print(f"Migration failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
