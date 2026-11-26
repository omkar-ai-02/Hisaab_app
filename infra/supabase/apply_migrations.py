"""
Apply Supabase migrations via the connection pooler (port 6543).
Works when direct port 5432 is blocked.

Usage: python infra/supabase/apply_migrations.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import psycopg2
from dotenv import load_dotenv

load_dotenv()

ROOT = Path(__file__).parent.parent.parent
MIGRATIONS_DIR = Path(__file__).parent / "migrations"

# Session pooler: username includes project ref as tenant identifier
POOLER_URL = (
    "postgresql://postgres.cpfmleajvjhwjbyawzmb:"
    "oHmiks%40109%23"
    "@aws-0-ap-south-1.pooler.supabase.com:6543/postgres"
)


def apply_migrations():
    print("Connecting to Supabase via session pooler...")
    try:
        conn = psycopg2.connect(POOLER_URL)
    except Exception as e:
        print(f"Connection failed: {e}")
        sys.exit(1)

    migration_files = sorted(MIGRATIONS_DIR.glob("*.sql"))
    total_ok = 0
    total_skip = 0
    total_warn = 0

    for f in migration_files:
        print(f"\n=== Applying {f.name} ===")
        sql = f.read_text(encoding="utf-8")

        # Remove full-line comments, then split on statement boundaries
        clean = re.sub(r"--[^\n]*", "", sql)
        # Split on semicolons that are followed by newline or end of string
        raw_stmts = re.split(r";\s*\n|;\s*$", clean)
        stmts = [s.strip() for s in raw_stmts if s.strip()]

        for stmt in stmts:
            # Skip lines that are only whitespace or SQL comments
            if not stmt or stmt.startswith("--"):
                continue
            try:
                cur = conn.cursor()
                cur.execute(stmt)
                conn.commit()
                cur.close()
                preview = " ".join(stmt.split())[:80]
                print(f"  OK  : {preview}")
                total_ok += 1
            except Exception as e:
                try:
                    conn.rollback()
                except Exception:
                    pass
                msg = str(e).replace("\n", " ")
                skip_phrases = [
                    "already exists",
                    "duplicate key",
                    "does not exist",
                    "relation already exists",
                    "trigger already exists",
                    "policy already exists",
                    "index already exists",
                ]
                if any(p in msg.lower() for p in skip_phrases):
                    preview = " ".join(stmt.split())[:60]
                    print(f"  SKIP: {preview} ({msg[:60]})")
                    total_skip += 1
                else:
                    preview = " ".join(stmt.split())[:60]
                    print(f"  WARN: {preview}")
                    print(f"        {msg[:120]}")
                    total_warn += 1

    conn.close()
    print(f"\n{'='*50}")
    print(f"Migrations complete: {total_ok} OK, {total_skip} skipped, {total_warn} warnings")

    if total_warn > 0:
        sys.exit(1)


if __name__ == "__main__":
    apply_migrations()
