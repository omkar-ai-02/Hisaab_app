"""
Hisaab Agent Worker — Entry Point (Gate 1)

Supports:
  - `python -m agent.worker console`: local mic/speaker testing (skips Supabase, stdout metrics)
  - `python -m agent.worker dev`    : connects to LiveKit Cloud/local room with real JWT metadata
  - `python -m agent.worker start`  : production worker (`lk agent deploy`, agent_name="hisaab")

Note on deprecation: `livekit.agents.cli.run_app(WorkerOptions(...))` is retained because
`livekit-agents==1.9.0`'s non-deprecated `python -m livekit.agents console` requires an external
Go `lk agent console` binary (`--connect-addr`), whereas `cli.run_app` works standalone on
Windows PowerShell with `agent_name="hisaab"`.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import sys
import time
from typing import Literal

from livekit import rtc
from livekit.agents import (
    AgentSession,
    AutoSubscribe,
    JobContext,
    JobProcess,
    MetricsCollectedEvent,
    UserStateChangedEvent,
    WorkerOptions,
    cli,
)
from livekit.plugins import silero

from agent import budget
from agent.audio_cache import say_cached_or_tts
from agent.config import AgentSettings, get_agent_settings
from agent.hisaab_agent import HisaabAgent
from agent.jwt_client import UserContext, extract_token_from_attributes
from agent.metrics_tracker import SessionMetricsTracker
from agent.tools import LedgerBackend, LedgerSessionState
from agent.voice_pipeline import build_pipeline

logger = logging.getLogger("hisaab.agent")

AGENT_NAME = "hisaab"

# Set strictly from CLI subcommand in main(); never trust env vars for console mode.
_CLI_MODE: Literal["console", "dev", "start"] = "start"

POLITE_EXPIRED_MSG: dict[str, str] = {
    "hi": "आपका सत्र समाप्त हो गया है। कृपया ऐप को फिर से खोलें।",
    "mr": "तुमचे सत्र संपले आहे. कृपया ॲप पुन्हा उघडा.",
    "en": "Your session has expired. Please reopen the app to continue.",
    "hi-mix": "Aapka session khatam ho gaya hai. Kripya app dobara kholein.",
}

POLITE_IDLE_MSG: dict[str, str] = {
    "hi": "कोई आवाज़ नहीं मिली, मैं अभी सत्र बंद कर रही हूँ। जरूरत हो तो फिर बोलिए।",
    "mr": "काही आवाज आला नाही, मी आता सत्र बंद करत आहे. गरज असल्यास पुन्हा बोला.",
    "en": "I did not hear anything, so I am ending this session. Tap the mic anytime.",
    "hi-mix": "Koi awaaz nahi mili, main session band kar rahi hoon. Zaroorat ho to phir boliye.",
}

POLITE_MAX_LEN_MSG: dict[str, str] = {
    "hi": "इस कॉल का अधिकतम समय पूरा हो गया है। नया कॉल शुरू करने के लिए माइक दबाएँ।",
    "mr": "या कॉलची कमाल वेळ संपली आहे. नवीन कॉलसाठी माइक दाबा.",
    "en": "This session reached its maximum length. Tap the mic to start a new session.",
    "hi-mix": "Is call ka max time poora ho gaya hai. Naya call shuru karne ke liye mic dabayein.",
}


def is_console_mode() -> bool:
    """
    Dev-only local console gate.
    Returns True ONLY when BOTH the CLI subcommand was `console` AND LiveKit's
    internal `AgentsConsole` singleton is enabled. Impossible in `dev` or `start`.
    """
    if _CLI_MODE != "console":
        return False
    try:
        from livekit.agents.cli.cli import AgentsConsole

        return bool(AgentsConsole.get_instance().enabled)
    except Exception:
        return False


def _current_rss_mb() -> float | None:
    try:
        import psutil

        return psutil.Process().memory_info().rss / (1024 * 1024)
    except Exception:
        return None


def prewarm(proc: JobProcess) -> None:
    """Load Silero VAD once per worker process at startup and log memory footprint."""
    t0 = time.perf_counter()
    vad_model = silero.VAD.load()
    proc.userdata["vad"] = vad_model
    load_ms = (time.perf_counter() - t0) * 1000.0
    rss = _current_rss_mb()
    logger.info(
        "[silero_vad] loaded load_ms=%.1f rss_mb=%s",
        load_ms,
        f"{rss:.1f}" if rss is not None else "n/a",
    )


async def resolve_user_context(ctx: JobContext) -> UserContext:
    """
    Resolve authenticated `UserContext` for this job.
      - Console mode: synthetic local user (no Supabase DB/RPC calls).
      - Deployed (`dev`/`start`) mode: MUST receive a participant with valid JWT metadata
        and `sub` claim; raises ValueError / RuntimeError otherwise.
    """
    if is_console_mode():
        return UserContext.for_console(language="hi", display_name="Dost")

    participant = await ctx.wait_for_participant()
    return UserContext.from_participant(participant)


async def _disconnect_room(room: rtc.Room) -> None:
    with contextlib.suppress(Exception):
        await room.disconnect()


def _create_session(settings: AgentSettings, pipeline, vad_model) -> AgentSession:
    """Construct LiveKit AgentSession with barge-in + benchmarked endpointing config."""
    if settings.stt_endpointing_mode == "silero_dynamic":
        return AgentSession(
            stt=pipeline.stt,
            llm=pipeline.llm,
            tts=pipeline.tts,
            vad=vad_model,
            turn_handling={"turn_detection": "vad"},
            allow_interruptions=True,
            min_interruption_duration=0.4,
        )

    # Winner from Gate 1 benchmark: Sarvam STTRealtime with server-side endpointing="vad",
    # paired with local Silero VAD for low-latency barge-in/interruption detection.
    return AgentSession(
        stt=pipeline.stt,
        llm=pipeline.llm,
        tts=pipeline.tts,
        vad=vad_model,
        turn_handling={"turn_detection": "stt"},
        allow_interruptions=True,
        min_interruption_duration=0.4,
    )


async def entrypoint(ctx: JobContext) -> None:
    """Main job entrypoint for each LiveKit voice room (or console session)."""
    settings = get_agent_settings()
    console = is_console_mode()
    logger.info("Starting job room=%s mode=%s", ctx.room.name, "console" if console else _CLI_MODE)

    await ctx.connect(auto_subscribe=AutoSubscribe.AUDIO_ONLY)

    try:
        user_ctx = await resolve_user_context(ctx)
    except Exception as exc:
        logger.error("Rejected session without valid JWT metadata (%s)", type(exc).__name__)
        await _disconnect_room(ctx.room)
        return

    if not console and user_ctx.is_expired(margin_seconds=0):
        logger.warning("Rejected expired JWT at session start user_id=%s", user_ctx.user_id)
        await _disconnect_room(ctx.room)
        return

    vad_model = ctx.proc.userdata.get("vad") or silero.VAD.load()
    backend = LedgerBackend(user_ctx)
    employers_list: list[dict] = []
    transcript_consent = settings.transcript_consent_default
    if not user_ctx.is_console:
        with contextlib.suppress(Exception):
            employers_list = await backend.list_employers()
        with contextlib.suppress(Exception):
            sb = await user_ctx.get_client()
            prof_res = (
                await sb.table("profiles")
                .select("transcript_consent")
                .eq("id", user_ctx.user_id)
                .maybe_single()
                .execute()
            )
            if prof_res and prof_res.data:
                transcript_consent = bool(prof_res.data.get("transcript_consent", False))

    employer_names = [str(e.get("name", "")) for e in employers_list if e.get("name")][:10]
    tools_state = LedgerSessionState(
        user_ctx=user_ctx,
        backend=backend,
        language=user_ctx.language,
        employers_cache=employers_list,
        room=ctx.room,
        embedding_backend=settings.embedding_backend,
        enable_rag_tier2=settings.enable_rag_tier2,
    )
    pipeline = build_pipeline(
        settings, user_ctx.language, vad_instance=vad_model, keyterms=employer_names
    )
    agent = HisaabAgent(
        settings=settings,
        display_name=user_ctx.display_name,
        initial_language=user_ctx.language,
        primary_sarvam_stt=pipeline.primary_sarvam_stt,
        primary_sarvam_tts=pipeline.primary_sarvam_tts,
        tools_state=tools_state,
        employer_names=employer_names,
    )
    agent.should_greet = getattr(user_ctx, "initial_greet", True)
    session = _create_session(settings, pipeline, vad_model)
    tracker = SessionMetricsTracker(
        user_ctx=user_ctx,
        room_name=ctx.room.name,
        session_id=tools_state.session_id,
        transcript_consent=transcript_consent,
    )

    # Circuit breaker is already wired in build_llm() via attach_circuit_breaker().
    # Check daily & global budgets before opening the voice loop
    try:
        await budget.check_budget(user_ctx)
    except budget.BudgetExceededError as exc:
        logger.warning(
            "Budget guard blocked session code=%s user_id=%s", exc.error_code, user_ctx.user_id
        )
        phrase_key = exc.error_code.lower()
        await session.start(agent=agent, room=ctx.room)
        await say_cached_or_tts(
            session,
            phrase_key,
            exc.message,
            user_ctx.language,
            allow_interruptions=False,
        )
        await session.aclose()
        await _disconnect_room(ctx.room)
        return

    budget.increment_sessions()
    session_started_at = time.monotonic()
    last_activity_at = time.monotonic()
    user_has_spoken = False
    tts_cap_hit = False
    closing = asyncio.Event()

    # Listen for refreshed Supabase JWT & greet trigger via participant attributes
    def _on_attributes_changed(
        changed_attributes: dict[str, str], participant: rtc.Participant
    ) -> None:
        if console:
            return
        new_token = extract_token_from_attributes(changed_attributes)
        if new_token:
            user_ctx.update_token(new_token)
        if changed_attributes.get("greet") == "true" and not agent.greeted:
            agent.should_greet = True
            asyncio.create_task(agent.maybe_play_greeting())

    def _on_participant_disconnected(participant: rtc.RemoteParticipant) -> None:
        if console:
            return
        remaining_humans = [
            p
            for p in ctx.room.remote_participants.values()
            if p.identity != participant.identity
            and getattr(p, "kind", None) != rtc.ParticipantKind.AGENT
            and not str(getattr(p, "identity", "")).startswith("agent-")
        ]
        if not remaining_humans:
            logger.info("User left room=%s; shutting down job", ctx.room.name)
            closing.set()

    ctx.room.on("participant_attributes_changed", _on_attributes_changed)
    ctx.room.on("participant_disconnected", _on_participant_disconnected)

    @session.on("user_state_changed")
    def _on_user_state(ev: UserStateChangedEvent) -> None:
        nonlocal last_activity_at, user_has_spoken
        last_activity_at = time.monotonic()
        if ev.new_state == "speaking":
            user_has_spoken = True

    @session.on("metrics_collected")
    def _on_metrics(ev: MetricsCollectedEvent) -> None:
        record = tracker.on_metrics(
            ev.metrics,
            language=agent.current_language,
            llm_model=pipeline.fast_llm_model,
            tts_model=agent.active_tts_model,
        )
        if record and not user_ctx.is_console:
            asyncio.create_task(tracker.persist_turn(record))
        if tracker.total_tts_characters >= settings.tts_chars_per_session_cap:
            nonlocal tts_cap_hit
            if not tts_cap_hit:
                tts_cap_hit = True
                logger.warning(
                    "TTS char cap reached (%d/%d)",
                    tracker.total_tts_characters,
                    settings.tts_chars_per_session_cap,
                )

    @session.on("close")
    def _on_close(_ev) -> None:
        closing.set()

    async def _watchdog() -> None:
        """Enforce JWT expiry, initial/post-speech idle timeouts, and max session duration."""
        while not closing.is_set():
            await asyncio.sleep(1.0)
            now = time.monotonic()

            if not console and user_ctx.is_expired(margin_seconds=5.0):
                logger.info("JWT expired during active session user_id=%s", user_ctx.user_id)
                msg = POLITE_EXPIRED_MSG.get(agent.current_language, POLITE_EXPIRED_MSG["hi"])
                with contextlib.suppress(Exception):
                    await say_cached_or_tts(session, "jwt_expired", msg, agent.current_language)
                closing.set()
                break

            idle_limit = (
                settings.idle_timeout_after_speech_sec
                if user_has_spoken
                else settings.idle_timeout_initial_sec
            )
            if (now - last_activity_at) >= idle_limit:
                logger.info("Idle timeout (%.0fs) reached", idle_limit)
                if user_has_spoken:
                    msg = POLITE_IDLE_MSG.get(agent.current_language, POLITE_IDLE_MSG["hi"])
                    with contextlib.suppress(Exception):
                        await say_cached_or_tts(
                            session, "idle_timeout", msg, agent.current_language
                        )
                closing.set()
                break

            if tts_cap_hit:
                with contextlib.suppress(Exception):
                    await say_cached_or_tts(
                        session,
                        "tts_cap_reached",
                        "Session speech limit reached.",
                        agent.current_language,
                    )
                closing.set()
                break

            if (now - session_started_at) >= settings.max_session_length_sec:
                logger.info("Max session duration (%.0fs) reached", settings.max_session_length_sec)
                msg = POLITE_MAX_LEN_MSG.get(agent.current_language, POLITE_MAX_LEN_MSG["hi"])
                with contextlib.suppress(Exception):
                    await say_cached_or_tts(
                        session, "max_session_length", msg, agent.current_language
                    )
                closing.set()
                break

    watchdog_task = asyncio.create_task(_watchdog())
    try:
        await session.start(agent=agent, room=ctx.room)
        await closing.wait()
    finally:
        watchdog_task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await watchdog_task
        budget.decrement_sessions()
        minutes_used = (time.monotonic() - session_started_at) / 60.0
        await budget.consume_minutes(user_ctx, minutes_used)
        if transcript_consent and not user_ctx.is_console and agent.transcript_turns:
            with contextlib.suppress(Exception):
                sb = await user_ctx.get_client()
                await (
                    sb.table("conversations")
                    .insert(
                        {
                            "user_id": user_ctx.user_id,
                            "room_name": ctx.room.name,
                            "transcript": agent.transcript_turns,
                        }
                    )
                    .execute()
                )
        tracker.log_session_summary()
        with contextlib.suppress(Exception):
            await session.aclose()
        await _disconnect_room(ctx.room)


def _detect_cli_mode(argv: list[str]) -> Literal["console", "dev", "start"]:
    for arg in argv[1:]:
        if arg == "console":
            return "console"
        if arg == "dev":
            return "dev"
        if arg == "start":
            return "start"
    return "start"


def main() -> None:
    global _CLI_MODE
    _CLI_MODE = _detect_cli_mode(sys.argv)

    settings = get_agent_settings()
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )

    cli.run_app(
        WorkerOptions(
            entrypoint_fnc=entrypoint,
            prewarm_fnc=prewarm,
            agent_name=AGENT_NAME,
            ws_url=settings.livekit_url,
            api_key=settings.livekit_api_key,
            api_secret=settings.livekit_api_secret,
            load_threshold=0.85,
        )
    )


if __name__ == "__main__":
    main()
