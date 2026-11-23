"""Run a SQL file against the project database.

Usage (from the project root):
    python src/run_sql.py sql/01_create_staging_tables.sql
"""

import sys
from pathlib import Path

from sqlalchemy import create_engine

from config import PROJECT_ROOT, get_db_url, setup_logging

logger = setup_logging()


def run_sql_file(path: Path) -> None:
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    if not path.exists():
        raise FileNotFoundError(f"SQL file not found: {path}")

    script = path.read_text(encoding="utf-8")
    engine = create_engine(get_db_url())
    with engine.begin() as conn:  # one transaction: all statements or none
        conn.exec_driver_sql(script)
    logger.info("Executed %s", path.name)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python src/run_sql.py <path-to-sql-file>")
    run_sql_file(Path(sys.argv[1]))