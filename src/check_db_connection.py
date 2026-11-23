
"""Verify that Python can connect to PostgreSQL."""

from sqlalchemy import create_engine, text

from config import get_db_url


def main() -> None:
    engine = create_engine(get_db_url())

    with engine.connect() as conn:
        version = conn.execute(text("SELECT version()")).scalar()

        schemas = conn.execute(
            text(
                "SELECT schema_name "
                "FROM information_schema.schemata "
                "WHERE schema_name IN ('staging', 'dw') "
                "ORDER BY 1"
            )
        ).scalars().all()

    print(f"Connected to: {version}")
    print(f"Project schemas found: {schemas}")


if __name__ == "__main__":
    main()
