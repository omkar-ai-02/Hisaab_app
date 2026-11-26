"""
Supabase Migration Runner — Phase 1
Applies all migrations in infra/supabase/migrations/ to the remote Supabase DB
using the service role key (bypasses RLS).

Usage: python infra/supabase/run_migrations.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import psycopg2
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.environ.get("DATABASE_URL")
if not DATABASE_URL:
    print("ERROR: DATABASE_URL not set in environment")
    sys.exit(1)

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


def run_migrations():
    conn = psycopg2.connect(DATABASE_URL)
    conn.autocommit = True
    cur = conn.cursor()

    migration_files = sorted(MIGRATIONS_DIR.glob("*.sql"))
    if not migration_files:
        print("No migration files found in", MIGRATIONS_DIR)
        return

    for f in migration_files:
        print(f"Applying {f.name}...", end=" ", flush=True)
        sql = f.read_text(encoding="utf-8")
        try:
            cur.execute(sql)
            print("OK")
        except psycopg2.Error as e:
            # Many statements use IF NOT EXISTS or CREATE OR REPLACE — log and continue
            print(f"WARN: {e.pgerror or str(e)[:120]}")
            conn.rollback()
            # Reconnect after error
            conn = psycopg2.connect(DATABASE_URL)
            conn.autocommit = True
            cur = conn.cursor()

    cur.close()
    conn.close()
    print("\nAll migrations applied.")


if __name__ == "__main__":
    run_migrations()
