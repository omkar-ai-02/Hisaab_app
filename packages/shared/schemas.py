"""
Hisaab — Shared Pydantic v2 Schemas
Used by: services/api and services/agent
"""

from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

# ════════════════════════════════════════════════════════════════════════════
# Enumerations
# ════════════════════════════════════════════════════════════════════════════


class Language(str, Enum):
    HINDI = "hi"
    MARATHI = "mr"
    ENGLISH = "en"
    HINGLISH = "hi-mix"


class EntryStatus(str, Enum):
    DRAFT = "draft"
    CONFIRMED = "confirmed"
    DELETED = "deleted"


class EntryType(str, Enum):
    WORK = "work"
    PAYMENT = "payment"
    OPENING_BALANCE = "opening_balance"
    ADJUSTMENT = "adjustment"


class EventType(str, Enum):
    CREATED = "created"
    CONFIRMED = "confirmed"
    CORRECTED = "corrected"
    DELETED = "deleted"


class EventSource(str, Enum):
    VOICE = "voice"
    TAP = "tap"
    SYSTEM = "system"


class DocumentType(str, Enum):
    NOTICE = "notice"
    RECEIPT = "receipt"


class EmbeddingBackend(str, Enum):
    LOCAL = "local"
    LOCAL_E5 = "local-e5"
    HOSTED = "hosted"


# ════════════════════════════════════════════════════════════════════════════
# Profile
# ════════════════════════════════════════════════════════════════════════════


class ProfileBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    phone: str | None = Field(None, pattern=r"^\+?[0-9]{10,15}$")
    language: Language = Language.HINDI
    state: str | None = Field(None, max_length=50)


class ProfileCreate(ProfileBase):
    pass


class ProfileUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=100)
    phone: str | None = None
    language: Language | None = None
    state: str | None = None


class Profile(ProfileBase):
    id: UUID
    daily_voice_minutes_used: float = 0.0
    daily_voice_reset_at: datetime | None = None
    transcript_consent: bool = False
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


# ════════════════════════════════════════════════════════════════════════════
# Employer
# ════════════════════════════════════════════════════════════════════════════


class EmployerBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=150)
    name_aliases: list[str] = Field(default_factory=list)
    phone: str | None = Field(None, pattern=r"^\+?[0-9]{10,15}$")
    notes: str | None = Field(None, max_length=500)
    default_rate: float | None = Field(None, ge=0)
    rate_type: str = Field(default="daily", pattern=r"^(daily|hourly)$")


class EmployerCreate(EmployerBase):
    pass


class EmployerUpdate(BaseModel):
    name: str | None = None
    name_aliases: list[str] | None = None
    phone: str | None = None
    notes: str | None = None
    default_rate: float | None = Field(None, ge=0)
    rate_type: str | None = Field(None, pattern=r"^(daily|hourly)$")


class Employer(EmployerBase):
    id: UUID
    user_id: UUID
    status: str = "active"
    created_at: datetime

    model_config = {"from_attributes": True}


# ════════════════════════════════════════════════════════════════════════════
# Ledger Entry
# ════════════════════════════════════════════════════════════════════════════


class LedgerEntryBase(BaseModel):
    employer_id: UUID
    entry_type: EntryType = EntryType.WORK
    work_date: date
    hours: float | None = Field(None, ge=0, le=24)
    days: float | None = Field(None, ge=0, le=366)
    amount_earned: float = Field(...)
    notes: str | None = Field(None, max_length=500)


class LedgerEntryCreate(LedgerEntryBase):
    """Used internally when propose_entry creates a draft."""

    pass


class LedgerEntryUpdate(BaseModel):
    work_date: date | None = None
    hours: float | None = None
    days: float | None = None
    amount_earned: float | None = None
    notes: str | None = None


class LedgerEntry(LedgerEntryBase):
    id: UUID
    user_id: UUID
    status: EntryStatus = EntryStatus.DRAFT
    expires_at: datetime | None = None
    session_id: str | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class LedgerEvent(BaseModel):
    id: UUID
    user_id: UUID
    ledger_entry_id: UUID
    event_type: EventType
    actor: str
    source: EventSource
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime

    model_config = {"from_attributes": True}


# ════════════════════════════════════════════════════════════════════════════
# Payment
# ════════════════════════════════════════════════════════════════════════════


class PaymentBase(BaseModel):
    employer_id: UUID
    ledger_entry_id: UUID | None = None
    amount: float = Field(..., gt=0)
    paid_at: datetime
    payment_method: str | None = Field(None, max_length=50)


class PaymentCreate(PaymentBase):
    pass


class Payment(PaymentBase):
    id: UUID
    user_id: UUID
    created_at: datetime

    model_config = {"from_attributes": True}


# ════════════════════════════════════════════════════════════════════════════
# Dues (computed — never by LLM)
# ════════════════════════════════════════════════════════════════════════════


class DuesResult(BaseModel):
    """Computed entirely in SQL/Python. LLM only reads this — never calculates it."""

    employer_id: UUID | None = None
    employer_name: str | None = None
    total_earned: float
    total_paid: float
    total_pending: float
    oldest_unpaid_date: date | None = None
    entry_count: int
    computed_at: datetime = Field(default_factory=datetime.utcnow)


# ════════════════════════════════════════════════════════════════════════════
# Reminder
# ════════════════════════════════════════════════════════════════════════════


class ReminderBase(BaseModel):
    employer_id: UUID
    message_hi: str = Field(..., max_length=1000)
    message_mr: str = Field(..., max_length=1000)
    message_en: str = Field(..., max_length=1000)
    wa_link: str  # wa.me deep link


class ReminderCreate(ReminderBase):
    pass


class Reminder(ReminderBase):
    id: UUID
    user_id: UUID
    sent_at: datetime | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


class ReminderDraft(BaseModel):
    """Returned by draft_reminder tool — not yet saved."""

    employer_name: str
    message_hi: str
    message_mr: str
    message_en: str
    wa_link: str
    amount_pending: float


# ════════════════════════════════════════════════════════════════════════════
# Dispute Notice
# ════════════════════════════════════════════════════════════════════════════


class NoticeDraft(BaseModel):
    employer_name: str
    worker_name: str
    total_pending: float
    notice_text_hi: str
    notice_text_mr: str
    notice_text_en: str
    disclaimer: str = (
        "यह एक नमूना सूचना है। कानूनी सलाह नहीं है। "
        "किसी वकील या श्रम कार्यालय से संपर्क करें। / "
        "This is a template notice, not legal advice. "
        "Please consult a lawyer or your local labour office."
    )
    generated_at: datetime = Field(default_factory=datetime.utcnow)


class Document(BaseModel):
    id: UUID
    user_id: UUID
    type: DocumentType
    pdf_url: str
    disclaimer: str
    generated_at: datetime

    model_config = {"from_attributes": True}


# ════════════════════════════════════════════════════════════════════════════
# Knowledge Base / RAG
# ════════════════════════════════════════════════════════════════════════════


class KBChunk(BaseModel):
    id: UUID
    scheme: str
    language: Language
    source_url: str
    chunk_text: str
    verified: bool = False
    created_at: datetime

    model_config = {"from_attributes": True}


class RAGResult(BaseModel):
    chunk: KBChunk
    similarity: float
    citation: str  # e.g. "e-Shram, as of Jan 2025, source: shramsuvidha.gov.in"


class EligibilityResult(BaseModel):
    schemes: list[str]
    details: list[dict[str, Any]]
    citations: list[str]
    disclaimer: str = (
        "Eligibility is based on publicly available scheme guidelines. "
        "Please verify with the relevant government office before applying."
    )
    answered_in: Language = Language.HINDI


# ════════════════════════════════════════════════════════════════════════════
# Conversation / Latency
# ════════════════════════════════════════════════════════════════════════════


class LatencyMetrics(BaseModel):
    stt_ms: float | None = None
    llm_ms: float | None = None
    tts_ms: float | None = None
    time_to_first_audio_ms: float | None = None
    tool_call_ms: float | None = None
    turn_id: str | None = None


class Conversation(BaseModel):
    id: UUID
    user_id: UUID
    room_name: str
    transcript: list[dict[str, Any]] = Field(default_factory=list)
    latency_metrics: list[LatencyMetrics] = Field(default_factory=list)
    started_at: datetime
    ended_at: datetime | None = None

    model_config = {"from_attributes": True}


# ════════════════════════════════════════════════════════════════════════════
# Agent Tool I/O
# ════════════════════════════════════════════════════════════════════════════


class ProposeEntryInput(BaseModel):
    """Input to propose_entry tool — extracted by LLM."""

    employer: str = Field(..., description="Employer name as spoken by user")
    work_date: str = Field(..., description="Date in YYYY-MM-DD or relative (aaj, kal)")
    hours: float | None = Field(None, ge=0, le=24)
    amount_earned: float = Field(
        ..., ge=0, description="Amount in INR, normalised from number words"
    )
    amount_paid: float = Field(0.0, ge=0)
    notes: str = ""


class ProposeEntryResult(BaseModel):
    draft_id: UUID
    employer_name: str  # resolved (fuzzy-matched) name
    work_date: date
    hours: float | None
    amount_earned: float
    amount_paid: float
    amount_pending: float
    readback_text: str  # what the agent should speak back for confirmation


class ConfirmEntryResult(BaseModel):
    entry_id: UUID
    confirmed: bool
    message: str


# ════════════════════════════════════════════════════════════════════════════
# Minimum Wage
# ════════════════════════════════════════════════════════════════════════════


class MinimumWageEntry(BaseModel):
    state: str
    sector: str
    skill_level: str  # unskilled | semi-skilled | skilled
    daily_rate_inr: float | None = None
    monthly_rate_inr: float | None = None
    effective_from: str | None = None  # ISO date string
    source_url: str | None = None
    verified: bool = False
    note: str | None = None


# ════════════════════════════════════════════════════════════════════════════
# Budget
# ════════════════════════════════════════════════════════════════════════════


class BudgetStatus(BaseModel):
    user_id: UUID
    minutes_used_today: float
    minutes_cap: float
    minutes_remaining: float
    global_sessions_active: int
    global_sessions_cap: int
    is_allowed: bool
    denial_reason: str | None = None
