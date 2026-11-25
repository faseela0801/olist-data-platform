"""Run the business-analysis queries and print the results.

Usage (from the project root):
    python src/run_analysis.py            # run all queries
    python src/run_analysis.py 01 07      # only queries whose name starts with 01 or 07

Results are printed and saved to docs/analysis_results.txt (all queries) or
docs/analysis_results_partial.txt (a subset). Queries run inside a READ ONLY
transaction, so they cannot change any data.
"""

import re
import sys
import time
from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine
from sqlalchemy.engine import Connection

from config import PROJECT_ROOT, get_db_url, setup_logging

logger = setup_logging()

QUERY_FILE = PROJECT_ROOT / "sql" / "20_business_analysis.sql"
OUTPUT_DIR = PROJECT_ROOT / "docs"
MARKER = re.compile(r"^--\s*@query\s+(\S+)\s*$", re.MULTILINE)


def parse_queries(sql_text: str) -> dict[str, str]:
    """Split a SQL file into {query_name: sql} using '-- @query name' markers."""
    matches = list(MARKER.finditer(sql_text))
    queries = {}
    for i, match in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(sql_text)
        queries[match.group(1)] = sql_text[match.end():end].strip()
    return queries


def load_queries(path: Path = QUERY_FILE) -> dict[str, str]:
    if not path.exists():
        raise FileNotFoundError(f"Query file not found: {path}")
    queries = parse_queries(path.read_text(encoding="utf-8"))
    if not queries:
        raise ValueError(f"No '-- @query name' markers found in {path}")
    return queries


def run_query(conn: Connection, sql_text: str) -> pd.DataFrame:
    result = conn.exec_driver_sql(sql_text)
    rows = [tuple(row) for row in result.fetchall()]
    return pd.DataFrame(rows, columns=list(result.keys()))


def main(argv: list[str]) -> None:
    queries = load_queries()
    if argv:
        queries = {name: sql for name, sql in queries.items()
                   if any(name.startswith(prefix) for prefix in argv)}
        if not queries:
            sys.exit(f"No queries match {argv}")

    engine = create_engine(get_db_url())
    sections = []
    with engine.connect() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        for name, sql_text in queries.items():
            started = time.perf_counter()
            df = run_query(conn, sql_text)
            elapsed = time.perf_counter() - started
            section = (f"=== {name} ({len(df)} rows, {elapsed:.2f}s) ===\n"
                       f"{df.to_string(index=False)}\n")
            print(section)
            sections.append(section)
        conn.rollback()
    engine.dispose()

    OUTPUT_DIR.mkdir(exist_ok=True)
    name = "analysis_results_partial.txt" if argv else "analysis_results.txt"
    out_path = OUTPUT_DIR / name
    out_path.write_text("\n".join(sections), encoding="utf-8")
    logger.info("Ran %d queries; results saved to %s", len(queries), out_path)


if __name__ == "__main__":
    main(sys.argv[1:])