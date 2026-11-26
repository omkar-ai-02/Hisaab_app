"""
JWT Client — extracts Supabase JWT from LiveKit participant metadata
and builds a user-scoped Supabase client (RLS-enforced).
The agent NEVER uses the service key.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field

from supabase import AsyncClient, acreate_client
from livekit.rtc import Participant

from agent.config import get_agent_settings

logger = logging.getLogger("hisaab.agent.jwt")
settings = get_agent_settings()


@dataclass
class UserContext:
    user_id: str
    supabase_jwt: str
    issued_at: int
    _client: AsyncClient | None = field(default=None, repr=False)

    @classmethod
    def from_participant(cls, participant: Participant) -> "UserContext":
        try:
            meta = json.loads(participant.metadata or "{}")
            return cls(
                user_id=meta["user_id"],
                supabase_jwt=meta["supabase_jwt"],
                issued_at=meta.get("issued_at", int(time.time())),
            )
        except (json.JSONDecodeError, KeyError) as e:
            raise ValueError(f"Invalid participant metadata: {e}") from e

    async def get_client(self) -> AsyncClient:
        if self._client is None:
            self._client = await acreate_client(
                settings.supabase_url,
                settings.supabase_anon_key,
            )
            self._client.postgrest.auth(self.supabase_jwt)
            logger.debug("Supabase client created for user=%s", self.user_id)
        return self._client

    async def refresh_if_needed(self, refresh_token: str) -> None:
        """Call Supabase token refresh endpoint if JWT is near expiry."""
        age_seconds = time.time() - self.issued_at
        if age_seconds > 3000:  # refresh 400s before 1h expiry
            logger.info("Refreshing JWT for user=%s", self.user_id)
            client = await self.get_client()
            response = await client.auth.refresh_session(refresh_token)
            if response.session:
                self.supabase_jwt = response.session.access_token
                self.issued_at = int(time.time())
                client.postgrest.auth(self.supabase_jwt)
