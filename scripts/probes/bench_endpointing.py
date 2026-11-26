"""
Live Benchmark: Endpointing Comparison
  (1) Sarvam STTRealtime with server-side endpointing="vad"
  (2) Silero VAD + LiveKit DynamicEndpointing + Sarvam STT streaming

Uses the Hindi, Marathi, and Hinglish probe WAV files (splicing a ~650ms pause
mid-sentence to test premature turn cut-off vs trailing 1500ms end-of-speech).
Run manually (NOT in CI):
    services/agent/.venv/Scripts/python.exe scripts/probes/bench_endpointing.py
"""

from __future__ import annotations

import asyncio
import sys
import time
import wave
from pathlib import Path

import aiohttp
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "agent"))

from livekit import agents, rtc  # noqa: E402
from livekit.plugins import sarvam, silero  # noqa: E402

from agent.config import load_agent_settings  # noqa: E402

AUDIO_DIR = Path(__file__).resolve().parent / "output"

CLIPS = [
    ("hi", "hi-IN", AUDIO_DIR / "v3_hi_pooja_linear16.wav"),
    ("mr", "mr-IN", AUDIO_DIR / "v4_mr_ishita_linear16.wav"),
    ("hinglish", "hi-IN", AUDIO_DIR / "v3_hinglish_pooja_linear16.wav"),
]


def load_16k_with_mid_pause(wav_path: Path, mid_pause_ms: int = 650, tail_silence_ms: int = 1500) -> tuple[bytes, int, int]:
    """Load WAV, resample to 16kHz mono PCM, splice a mid-sentence pause, append tail silence."""
    with wave.open(str(wav_path), "rb") as wf:
        sr = wf.getframerate()
        raw = wf.readframes(wf.getnframes())
    pcm = np.frombuffer(raw, dtype=np.int16).astype(np.float32)
    if sr != 16000:
        new_len = int(len(pcm) * 16000 / sr)
        pcm = np.interp(
            np.linspace(0, 1, new_len, endpoint=False),
            np.linspace(0, 1, len(pcm), endpoint=False),
            pcm,
        )
    pcm16 = np.clip(pcm, -32768, 32767).astype(np.int16)
    mid_idx = len(pcm16) // 2
    mid_sil = np.zeros(int(16000 * mid_pause_ms / 1000), dtype=np.int16)
    tail_sil = np.zeros(int(16000 * tail_silence_ms / 1000), dtype=np.int16)
    combined = np.concatenate([pcm16[:mid_idx], mid_sil, pcm16[mid_idx:], tail_sil])
    speech_end_sample = len(pcm16[:mid_idx]) + len(mid_sil) + len(pcm16[mid_idx:])
    return combined.tobytes(), speech_end_sample, len(pcm16)


async def bench_sarvam_realtime_vad(api_key: str, session: aiohttp.ClientSession, lang: str, pcm_bytes: bytes, speech_end_sample: int) -> dict:
    """Mode 1: Sarvam STTRealtime with server-side endpointing='vad'."""
    stt_ws = sarvam.STTRealtime(
        language=lang,
        model="saaras:v4",
        mode="codemix",
        endpointing="vad",
        api_key=api_key,
        http_session=session,
    )
    stream = stt_ws.stream(language=lang)
    finals: list[tuple[float, str]] = []
    speech_end_wall: float | None = None

    async def push():
        nonlocal speech_end_wall
        chunk = 640  # 20ms @ 16kHz
        sent_samples = 0
        for off in range(0, len(pcm_bytes), chunk):
            seg = pcm_bytes[off : off + chunk]
            n_samp = len(seg) // 2
            stream.push_frame(rtc.AudioFrame(data=seg, sample_rate=16000, num_channels=1, samples_per_channel=n_samp))
            sent_samples += n_samp
            if speech_end_wall is None and sent_samples >= speech_end_sample:
                speech_end_wall = time.perf_counter()
            await asyncio.sleep(0.018)  # real-time pacing
        stream.end_input()

    t_start = time.perf_counter()
    pusher = asyncio.create_task(push())
    async def read_all():
        async for ev in stream:
            if ev.type == agents.stt.SpeechEventType.FINAL_TRANSCRIPT and ev.alternatives:
                txt = ev.alternatives[0].text.strip()
                if txt:
                    finals.append((time.perf_counter(), txt))
    try:
        await asyncio.wait_for(read_all(), timeout=15.0)
    except asyncio.TimeoutError:
        pass
    await pusher
    await stream.aclose()
    await stt_ws.aclose()

    eos_to_final_ms = (
        round((finals[-1][0] - speech_end_wall) * 1000, 1)
        if finals and speech_end_wall
        else None
    )
    return {
        "final_segments": len(finals),
        "premature_split_on_pause": len(finals) > 1,
        "eos_to_final_ms": eos_to_final_ms,
        "total_ms": round((time.perf_counter() - t_start) * 1000, 1),
        "transcript": " ".join(t for _, t in finals),
    }


async def bench_silero_plus_dynamic(api_key: str, session: aiohttp.ClientSession, vad_model: silero.VAD, lang: str, pcm_bytes: bytes, speech_end_sample: int) -> dict:
    """Mode 2: Silero VAD + LiveKit DynamicEndpointing + Sarvam STT.stream()."""
    stt_stream_provider = sarvam.STT(
        language=lang,
        model="saaras:v4",
        mode="codemix",
        api_key=api_key,
        http_session=session,
    )
    vad_stream = vad_model.stream()
    stt_stream = stt_stream_provider.stream(language=lang)

    finals: list[tuple[float, str]] = []
    vad_eot_events: list[float] = []
    speech_end_wall: float | None = None

    async def read_vad():
        async for vev in vad_stream:
            if vev.type == agents.vad.VADEventType.END_OF_SPEECH:
                vad_eot_events.append(time.perf_counter())

    async def read_stt():
        async for ev in stt_stream:
            if ev.type == agents.stt.SpeechEventType.FINAL_TRANSCRIPT and ev.alternatives:
                txt = ev.alternatives[0].text.strip()
                if txt:
                    finals.append((time.perf_counter(), txt))

    vad_task = asyncio.create_task(read_vad())
    stt_task = asyncio.create_task(read_stt())

    chunk = 640  # 20ms
    sent_samples = 0
    for off in range(0, len(pcm_bytes), chunk):
        seg = pcm_bytes[off : off + chunk]
        n_samp = len(seg) // 2
        frame = rtc.AudioFrame(data=seg, sample_rate=16000, num_channels=1, samples_per_channel=n_samp)
        vad_stream.push_frame(frame)
        stt_stream.push_frame(frame)
        sent_samples += n_samp
        if speech_end_wall is None and sent_samples >= speech_end_sample:
            speech_end_wall = time.perf_counter()
        await asyncio.sleep(0.018)

    vad_stream.end_input()
    stt_stream.flush()
    stt_stream.end_input()
    try:
        await asyncio.wait_for(asyncio.gather(vad_task, stt_task), timeout=15.0)
    except asyncio.TimeoutError:
        vad_task.cancel()
        stt_task.cancel()
    await vad_stream.aclose()
    await stt_stream.aclose()
    await stt_stream_provider.aclose()

    eos_to_final_ms = (
        round((finals[-1][0] - speech_end_wall) * 1000, 1)
        if finals and speech_end_wall
        else None
    )
    vad_eot_to_eos_ms = (
        round((vad_eot_events[-1] - speech_end_wall) * 1000, 1)
        if vad_eot_events and speech_end_wall
        else None
    )
    return {
        "final_segments": len(finals),
        "vad_eot_triggers": len(vad_eot_events),
        "premature_split_on_pause": len(vad_eot_events) > 1 or len(finals) > 1,
        "vad_eot_after_speech_ms": vad_eot_to_eos_ms,
        "eos_to_final_ms": eos_to_final_ms,
        "transcript": " ".join(t for _, t in finals),
    }


async def main() -> None:
    settings = load_agent_settings()
    vad_model = silero.VAD.load(min_silence_duration=0.75)
    async with aiohttp.ClientSession() as session:
        for key, lang, path in CLIPS:
            if not path.is_file():
                print(f"Missing {path} — run probe_sarvam.py first")
                continue
            pcm, eos_sample, orig_samples = load_16k_with_mid_pause(path, mid_pause_ms=650, tail_silence_ms=1500)
            print(f"\n=== Endpointing Benchmark [{key}] (orig={orig_samples/16000:.2f}s + 650ms mid-pause + 1500ms tail) ===")
            r1 = await bench_sarvam_realtime_vad(settings.sarvam_api_key, session, lang, pcm, eos_sample)
            print("  (1) Sarvam STTRealtime endpointing='vad' :", r1)
            r2 = await bench_silero_plus_dynamic(settings.sarvam_api_key, session, vad_model, lang, pcm, eos_sample)
            print("  (2) Silero VAD + DynamicEndpointing     :", r2)


if __name__ == "__main__":
    asyncio.run(main())
