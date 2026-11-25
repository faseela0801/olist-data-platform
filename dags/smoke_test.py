"""Smoke test: Airflow can import our code, see our files and reach PostgreSQL.

Trigger it manually from the Airflow UI. It does not change any data.
"""

from datetime import datetime

from airflow.sdk import DAG, task

with DAG(
    dag_id="smoke_test",
    description="Checks the Airflow environment before the real ETL DAG.",
    start_date=datetime(2026, 1, 1),
    schedule=None,
    catchup=False,
    tags=["olist", "setup"],
):

    @task
    def check_environment() -> dict:
        """Packages import, our src folder is importable, raw CSVs are visible."""
        import platform

        import pandas
        import sqlalchemy

        from config import RAW_DIR

        csv_files = sorted(p.name for p in RAW_DIR.glob("*.csv"))
        if len(csv_files) != 9:
            raise FileNotFoundError(
                f"Expected 9 CSV files in {RAW_DIR}, found {len(csv_files)}")

        info = {
            "python": platform.python_version(),
            "pandas": pandas.__version__,
            "sqlalchemy": sqlalchemy.__version__,
            "raw_dir": str(RAW_DIR),
            "csv_files": len(csv_files),
        }
        print(info)
        return info

    @task
    def check_database() -> dict:
        """The warehouse on the host machine is reachable and populated."""
        import os

        from sqlalchemy import create_engine, text

        from config import get_db_url

        engine = create_engine(get_db_url())
        with engine.connect() as conn:
            version = conn.execute(text("SELECT version()")).scalar()
            staging_orders = conn.execute(
                text("SELECT count(*) FROM staging.orders")).scalar()
            fact_orders = conn.execute(
                text("SELECT count(*) FROM dw.fact_orders")).scalar()
        engine.dispose()

        info = {
            "db_host": os.environ["DB_HOST"],
            "server": version.split(",")[0],
            "staging_orders": staging_orders,
            "dw_fact_orders": fact_orders,
        }
        print(info)
        return info

    check_environment() >> check_database()