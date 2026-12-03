"""
Run every query in queries.sql against data/pos.db and save the answers.

    python run_queries.py

Writes queries_output.md. Run make_data.py first: it builds the database.
"""

import sqlite3
from pathlib import Path

HERE = Path(__file__).parent


def questions(path=HERE / "queries.sql"):
    """The file split into (question, sql) pairs. Each query starts with a line '-- QUERY: the question'."""
    blocks = Path(path).read_text(encoding="utf-8").split("-- QUERY: ")[1:]
    return [tuple(part.strip() for part in block.split("\n", 1)) for block in blocks]


def answer(db, sql):
    """Column names and rows for one query."""
    cursor = db.execute(sql)
    return [d[0] for d in cursor.description], cursor.fetchall()


def show(value):
    if value is None:
        return ""
    if isinstance(value, float):
        return f"{value:,.0f}" if value == int(value) else f"{value:,.2f}"
    return str(value)


if __name__ == "__main__":
    database = HERE / "data" / "pos.db"
    if not database.exists():
        raise SystemExit("data/pos.db is missing. Run: python make_data.py")
    lines = ["# SQL answers", "", "Written by `run_queries.py` from `queries.sql`. All data is made up.", ""]
    db = sqlite3.connect(database)
    for question, sql in questions():
        names, rows = answer(db, sql)
        lines += [f"## {question}", "", "| " + " | ".join(names) + " |", "|" + "---|" * len(names)]
        lines += ["| " + " | ".join(show(v) for v in row) + " |" for row in rows]
        lines.append("")
        print(f"{question}: {len(rows)} rows")
    db.close()
    (HERE / "queries_output.md").write_text("\n".join(lines), encoding="utf-8")
    print("Saved queries_output.md")
