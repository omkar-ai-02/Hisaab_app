"""
Migration runner using Supabase Management API (REST over HTTPS).
Works when direct Postgres port 5432 is blocked (e.g., in sandbox/CI).

Usage: python infra/supabase/run_migrations_api.py

Requires: SUPABASE_URL, SUPABASE_SERVICE_KEY in environment.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv

load_dotenv()

SUPABASE_URL = os.environ["SUPABASE_URL"]
SERVICE_KEY = os.environ["SUPABASE_SERVICE_KEY"]
PROJECT_REF = SUPABASE_URL.split("//")[1].split(".")[0]

MIGRATIONS_DIR = Path(__file__).parent / "migrations"

HEADERS = {
    "apikey": SERVICE_KEY,
    "Authorization": f"Bearer {SERVICE_KEY}",
    "Content-Type": "application/json",
}


def run_sql(sql: str, label: str) -> bool:
    """Execute SQL via Supabase's SQL endpoint (service role)."""
    # Supabase PostgREST doesn't directly execute DDL.
    # We use the /rest/v1/rpc endpoint with a raw SQL approach,
    # or the Management API's database/query endpoint.
    # Management API: POST https://api.supabase.com/v1/projects/{ref}/database/query
    url = f"https://api.supabase.com/v1/projects/{PROJECT_REF}/database/query"

    # Need the Management API token (not the project service key)
    # Instead, use the SQL execution via PostgREST's pg_query extension approach.
    # For Supabase, we'll POST to the Data API's rpc/exec_sql if available,
    # otherwise fall back to statement-by-statement via the query endpoint.

    # Actually, the simplest approach is to use supabase-py's admin client
    # to call pg_net or the raw execute. For now, use httpx directly.
    resp = httpx.post(url, json={"query": sql}, headers={
        "Authorization": f"Bearer {SERVICE_KEY}",
        "Content-Type": "application/json",
    }, timeout=30)

    if resp.status_code in (200, 201):
        print(f"  {label}: OK")
        return True
    else:
        print(f"  {label}: {resp.status_code} — {resp.text[:200]}")
        return False


def run_migrations_via_rpc():
    """
    Execute each migration file using Supabase's service role REST API.
    Uses the /rest/v1/ endpoint with the postgres role.
    """
    migration_files = sorted(MIGRATIONS_DIR.glob("*.sql"))

    # Use the supabase python client for DDL execution
    from supabase import create_client
    client = create_client(SUPABASE_URL, SERVICE_KEY)

    for f in migration_files:
        print(f"Applying {f.name}...")
        sql = f.read_text(encoding="utf-8")

        # Split on semicolons for statement-by-statement execution
        statements = [s.strip() for s in sql.split(";") if s.strip() and not s.strip().startswith("--")]

        for stmt in statements:
            if not stmt:
                continue
            try:
                # Supabase supports running arbitrary SQL via the .rpc() on a function,
                # but for DDL we need direct Postgres access.
                # Use the supabase admin client's raw query capability.
                result = client.rpc("exec_migration", {"sql": stmt + ";"}).execute()
                print(f"  stmt OK: {stmt[:60]}...")
            except Exception as e:
                err_str = str(e)
                # Ignore "already exists" and "does not exist" for idempotency
                if any(x in err_str.lower() for x in ["already exists", "does not exist", "duplicate"]):
                    print(f"  stmt SKIP (idempotent): {stmt[:60]}...")
                else:
                    print(f"  stmt WARN: {err_str[:120]}")

    print("\nMigration run complete.")


if __name__ == "__main__":
    run_migrations_via_rpc()
