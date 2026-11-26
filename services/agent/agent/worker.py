"""
Hisaab Agent Worker — Entry Point
Phase 2 will wire up the full voice pipeline.
This stub registers the worker and verifies the config loads correctly.
"""

from __future__ import annotations

import logging

from livekit.agents import (
    AutoSubscribe,
    JobContext,
    JobProcess,
    WorkerOptions,
    cli,
)

from agent.config import get_agent_settings

settings = get_agent_settings()
logging.basicConfig(level=getattr(logging, settings.log_level.upper(), logging.INFO))
logger = logging.getLogger("hisaab.agent")


async def prewarm(proc: JobProcess):
    """
    Called once per worker process at startup.
    Lazy-loads heavy models here so the first participant gets fast response.
    Phase 2+: load Silero VAD and fastembed here.
    """
    logger.info("Hisaab agent worker prewarming...")
    # TODO (Phase 2): load Silero VAD
    # TODO (Phase 4): lazy-load fastembed embedder


async def entrypoint(ctx: JobContext):
    """Called for each new LiveKit room/participant."""
    logger.info("New job: room=%s", ctx.room.name)
    await ctx.connect(auto_subscribe=AutoSubscribe.AUDIO_ONLY)

    participant = await ctx.wait_for_participant()
    logger.info("Participant joined: identity=%s", participant.identity)

    # TODO (Phase 2): build and start VoicePipelineAgent
    # For now just greet to verify the pipeline works
    logger.info("Agent stub ready. Full pipeline in Phase 2.")


def main():
    cli.run_app(
        WorkerOptions(
            entrypoint_fnc=entrypoint,
            prewarm_fnc=prewarm,
        )
    )


if __name__ == "__main__":
    main()
