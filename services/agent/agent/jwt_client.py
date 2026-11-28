"""
JWT Client — extracts Supabase JWT from LiveKit participant metadata,
derives user_id strictly from the JWT `sub` claim (never from metadata fields),
and supports live token refresh via LiveKit participant attributes.

The agent uses SUPABASE_ANON_KEY only and NEVER holds SUPABASE_SERVICE_KEY.
NEVER log the raw JWT, LiveKit token, or participant metadata.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Mapping
from dataclasses import dataclass, field

import jwt
from livekit.rtc import Participant
from supabase import AsyncClient, acreate_client

from agent.config import get_agent_settings

logger = logging.getLogger("hisaab.agent.jwt")

TOKEN_ATTRIBUTE_KEYS = ("supabase_access_token", "supabase_jwt")


def decode_jwt_claims(token: str) -> tuple[str, int | None]:
    """
    Extract `(sub, exp)` strictly from the JWT claims payload.
    Raises ValueError if the token is malformed or missing `sub`.
    Supabase PostgREST verifies cryptographic authenticity on every DB request.
    """
    if not token or not isinstance(token, str) or token.count(".") != 2:
        raise ValueError("Invalid JWT format")
    try:
        claims = jwt.decode(
            token,
            options={"verify_signature": False, "verify_exp": False},
        )
    except jwt.PyJWTError as exc:
        raise ValueError(f"Malformed JWT: {type(exc).__name__}") from exc

    sub = claims.get("sub")
    if not sub or not isinstance(sub, str):
        raise ValueError("JWT missing 'sub' claim")

    exp_raw = claims.get("exp")
    exp = int(exp_raw) if isinstance(exp_raw, int | float) else None
    return sub, exp


@dataclass
class UserContext:
    user_id: str
    supabase_jwt: str
    expires_at: int | None = None
    language: str = "hi"
    display_name: str = "Dost"
    is_console: bool = False
    initial_greet: bool = True
    _client: AsyncClient | None = field(default=None, repr=False)

    @classmethod
    def from_participant(cls, participant: Participant) -> UserContext:
        """
        Build a UserContext from a LiveKit remote participant.
        Reads ONLY the Supabase JWT from metadata and derives `user_id` strictly
        from the JWT `sub` claim — never from `meta["user_id"]`.
        Non-sensitive hints (`language`, `display_name`) come from metadata/name.
        """
        try:
            meta = json.loads(participant.metadata or "{}")
        except json.JSONDecodeError as exc:
            raise ValueError("Participant metadata is not valid JSON") from exc

        if not isinstance(meta, dict):
            raise ValueError("Participant metadata must be a JSON object")

        token = meta.get("supabase_access_token") or meta.get("supabase_jwt")
        if not token:
            raise ValueError("Participant metadata missing supabase_access_token")

        # Derive user_id strictly from JWT `sub` (ignore any metadata user_id)
        sub, exp = decode_jwt_claims(token)

        # Also check participant attributes in case a refreshed token is already attached
        attrs = getattr(participant, "attributes", None) or {}
        if isinstance(attrs, Mapping):
            attr_token = extract_token_from_attributes(attrs)
            if attr_token:
                attr_sub, attr_exp = decode_jwt_claims(attr_token)
                if attr_sub == sub:
                    token = attr_token
                    exp = attr_exp

        language = str(meta.get("language") or "hi")
        display_name = str(meta.get("display_name") or getattr(participant, "name", "") or "Dost")
        attrs_map = attrs if isinstance(attrs, Mapping) else {}
        greet_raw = str(attrs_map.get("greet", meta.get("greet", "true"))).lower()
        initial_greet = greet_raw != "false"

        logger.info("Authenticated voice participant user_id=%s lang=%s", sub, language)
        return cls(
            user_id=sub,
            supabase_jwt=token,
            expires_at=exp,
            language=language,
            display_name=display_name,
            is_console=False,
            initial_greet=initial_greet,
        )

    @classmethod
    def for_console(cls, language: str = "hi", display_name: str = "Dost") -> UserContext:
        """Create a synthetic local user ONLY for local `console` testing (no DB)."""
        return cls(
            user_id="console-local-user",
            supabase_jwt="",
            expires_at=None,
            language=language,
            display_name=display_name,
            is_console=True,
        )

    def is_expired(self, margin_seconds: float = 5.0) -> bool:
        """Return True if the JWT is expired (or within `margin_seconds` of expiry)."""
        if self.is_console or self.expires_at is None:
            return False
        return time.time() >= (self.expires_at - margin_seconds)

    def seconds_until_expiry(self) -> float | None:
        if self.is_console or self.expires_at is None:
            return None
        return self.expires_at - time.time()

    def update_token(self, new_token: str) -> bool:
        """
        Swap the Supabase JWT when pushed via participant attributes.
        Enforces that the new JWT belongs to the exact same `sub` user_id.
        Returns True if updated.
        """
        if self.is_console:
            return False
        new_sub, new_exp = decode_jwt_claims(new_token)
        if new_sub != self.user_id:
            logger.warning(
                "Rejected attribute token refresh: sub mismatch for user_id=%s",
                self.user_id,
            )
            return False
        self.supabase_jwt = new_token
        self.expires_at = new_exp
        if self._client is not None:
            self._client.postgrest.auth(new_token)
        logger.info("Refreshed Supabase JWT via attribute for user_id=%s", self.user_id)
        return True

    async def get_client(self) -> AsyncClient:
        if self.is_console:
            raise RuntimeError("Console mode must skip all Supabase reads/writes")
        if self._client is None:
            settings = get_agent_settings()
            self._client = await acreate_client(
                settings.supabase_url,
                settings.supabase_anon_key,
            )
            self._client.postgrest.auth(self.supabase_jwt)
            logger.debug("User-scoped Supabase client created for user_id=%s", self.user_id)
        return self._client


def extract_token_from_attributes(changed_attributes: Mapping[str, str]) -> str | None:
    """Return refreshed JWT if present in a participant attributes map, else None."""
    for key in TOKEN_ATTRIBUTE_KEYS:
        val = changed_attributes.get(key)
        if val and isinstance(val, str):
            return val
    return None
