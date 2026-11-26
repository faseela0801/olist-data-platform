"""Task-level functions used by the Airflow DAG (and testable without Airflow).

Tasks hand data to each other through pickle files in a stage directory, not
through Airflow's XCom (which is for small values). Pickle preserves the exact
dtypes the loader expects. Only ever read pickles from this trusted location.

Stage layout:
    data/processed/airflow_stage/raw/*.pkl     output of extract
    data/processed/airflow_stage/clean/*.pkl   output of transform
"""

import shutil
from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine, text

from config import PROCESSED_DIR, get_db_url, setup_logging
from extract import extract_all
from incremental import DEFAULT_LOOKBACK_DAYS
from pipeline import load_stage
from quality import raise_on_failures, run_all_checks, summarize
from run_sql import run_sql_file
from transform import transform_all

logger = setup_logging()

STAGE_DIR = PROCESSED_DIR / "airflow_stage"
RAW_SUBDIR = "raw"
CLEAN_SUBDIR = "clean"

WAREHOUSE_SQL_FILES = [Path("sql/10_create_dw_tables.sql"),
                       Path("sql/11_load_dw.sql")]
DW_TABLES = ["dim_date", "dim_customer", "dim_seller", "dim_product",
             "fact_orders", "fact_order_items", "fact_payments"]


def _counts(tables: dict[str, pd.DataFrame]) -> dict[str, int]:
    return {name: int(len(df)) for name, df in tables.items()}


def save_tables(tables: dict[str, pd.DataFrame], directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    for name, df in tables.items():
        df.to_pickle(directory / f"{name}.pkl")
    logger.info("Saved %d tables to %s", len(tables), directory)


def load_tables(directory: Path) -> dict[str, pd.DataFrame]:
    if not directory.is_dir():
        raise FileNotFoundError(f"Stage directory not found: {directory}")
    files = sorted(directory.glob("*.pkl"))
    if not files:
        raise FileNotFoundError(f"No stage files found in {directory}")
    logger.info("Reading %d tables from %s", len(files), directory)
    return {f.stem: pd.read_pickle(f) for f in files}


def run_extract(stage_dir: Path = STAGE_DIR) -> dict[str, int]:
    """Read the source CSVs and stage them. Starts from a clean stage."""
    for subdir in (RAW_SUBDIR, CLEAN_SUBDIR):
        shutil.rmtree(stage_dir / subdir, ignore_errors=True)
    tables = extract_all()
    save_tables(tables, stage_dir / RAW_SUBDIR)
    return _counts(tables)


def run_transform(stage_dir: Path = STAGE_DIR) -> dict[str, int]:
    """Clean the staged raw tables and stage the result."""
    raw = load_tables(stage_dir / RAW_SUBDIR)
    clean = transform_all(raw)
    shutil.rmtree(stage_dir / CLEAN_SUBDIR, ignore_errors=True)
    save_tables(clean, stage_dir / CLEAN_SUBDIR)
    return _counts(clean)


def run_quality(stage_dir: Path = STAGE_DIR) -> dict:
    """Run the quality checks; raise DataQualityError on any error-level failure."""
    raw = load_tables(stage_dir / RAW_SUBDIR)
    clean = load_tables(stage_dir / CLEAN_SUBDIR)
    results = run_all_checks(raw, clean)
    summary = summarize(results)
    logger.info("Data quality: %d checks, %d passed, %d errors, %d warnings",
                summary["checks_run"], summary["passed"],
                summary["errors_failed"], summary["warnings_failed"])
    raise_on_failures(results)
    return summary


def run_load(full: bool = False,
             lookback_days: int = DEFAULT_LOOKBACK_DAYS,
             stage_dir: Path = STAGE_DIR) -> dict[str, int]:
    """Load the cleaned tables into staging (full or incremental)."""
    clean = load_tables(stage_dir / CLEAN_SUBDIR)
    engine = create_engine(get_db_url())
    try:
        return load_stage(engine, clean, full=full, lookback_days=lookback_days)
    finally:
        engine.dispose()


def run_build_warehouse() -> None:
    """Rebuild the star schema from staging (the SQL verifies itself)."""
    for path in WAREHOUSE_SQL_FILES:
        run_sql_file(path)


def run_summary() -> dict:
    """Row counts of every warehouse table plus the latest load run."""
    engine = create_engine(get_db_url())
    try:
        with engine.connect() as conn:
            counts = {
                table: int(conn.execute(
                    text(f"SELECT count(*) FROM dw.{table}")).scalar())
                for table in DW_TABLES
            }
            last = conn.execute(text(
                "SELECT run_id, status, load_mode FROM etl.run_log "
                "ORDER BY run_id DESC LIMIT 1")).one_or_none()
    finally:
        engine.dispose()

    summary = {"dw_rows": counts}
    if last is not None:
        summary.update(last_run_id=int(last[0]), last_run_status=last[1],
                       last_run_mode=last[2])
    logger.info("Warehouse summary: %s", summary)
    return summary


if __name__ == "__main__":
    # Run the database-free stages locally: python src/etl_tasks.py
    run_extract()
    run_transform()
    run_quality()