"""SQL reader role for LLM-generated queries; allow Markdown documents.

The reader role is NOLOGIN: the app's own connection switches to it with SET LOCAL ROLE inside
each query transaction, so generated SQL runs with SELECT on the uploaded-data schema only and
cannot see app tables (chats, files) or modify anything, independent of the SQL validator.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-27
"""

from collections.abc import Sequence

from alembic import op
from app.core.config import get_settings

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_settings = get_settings()
ROLE = _settings.sql_reader_role
SCHEMA = _settings.uploaded_tables_schema


def upgrade() -> None:
    op.execute(f"""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{ROLE}') THEN
                CREATE ROLE "{ROLE}" NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
            END IF;
        END $$;
    """)
    op.execute(f'GRANT "{ROLE}" TO CURRENT_USER')
    op.execute(f'REVOKE ALL ON SCHEMA public FROM "{ROLE}"')
    op.execute(f'GRANT USAGE ON SCHEMA "{SCHEMA}" TO "{ROLE}"')
    op.execute(f'GRANT SELECT ON ALL TABLES IN SCHEMA "{SCHEMA}" TO "{ROLE}"')

    op.drop_constraint(op.f("ck_files_kind_valid"), "files", type_="check")
    op.create_check_constraint(
        op.f("ck_files_kind_valid"), "files", "kind IN ('csv', 'pdf', 'docx', 'txt', 'md')"
    )


def downgrade() -> None:
    op.execute("DELETE FROM files WHERE kind = 'md'")
    op.drop_constraint(op.f("ck_files_kind_valid"), "files", type_="check")
    op.create_check_constraint(op.f("ck_files_kind_valid"), "files", "kind IN ('csv', 'pdf', 'docx', 'txt')")
    op.execute(f'REVOKE ALL ON ALL TABLES IN SCHEMA "{SCHEMA}" FROM "{ROLE}"')
    op.execute(f'REVOKE USAGE ON SCHEMA "{SCHEMA}" FROM "{ROLE}"')
    # The role itself is kept: dropping roles is cluster-wide and may affect other databases.
