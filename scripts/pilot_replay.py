"""Replay local audio at wall-clock speed. Content stays on the configured local server.

Usage: python scripts/pilot_replay.py lecture.mp4 --start 300 --seconds 90
Reports contain timings/counts, not lecture text or credentials.
"""

import argparse
import asyncio
import json
import struct
import time
from pathlib import Path

import av
import httpx
import numpy as np
from smartstudent.config import Settings
from websockets.asyncio.client import connect


def decode(path: str, start: float, seconds: float) -> bytes:
    audio = []
    with av.open(path) as container:
        stream = container.streams.audio[0]
        container.seek(int(start * av.time_base))
        resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
        for frame in container.decode(stream):
            if frame.time is not None and frame.time < start:
                continue
            if frame.time is not None and frame.time > start + seconds:
                break
            for converted in resampler.resample(frame):
                audio.append(converted.to_ndarray().tobytes())
    return b"".join(audio)[: int(seconds * 32000)]


async def replay(args) -> None:
    config = Settings()
    headers = {"Authorization": "Bearer " + config.app_token.get_secret_value()}
    pcm = await asyncio.to_thread(decode, args.file, args.start, args.seconds)
    events = []
    async with httpx.AsyncClient(
        base_url=args.server, headers=headers, timeout=90, trust_env=False
    ) as client:
        course = (await client.post("/courses", json={"name": "Локальная проверка аудио"})).json()
        response = await client.post(
            "/sessions", json={"course_id": course["id"], "title": "Проверка воспроизведения"}
        )
        response.raise_for_status()
        sid = response.json()["id"]
        session_started = response.json()["started"]
        try:
            async with connect(
                args.server.replace("http", "ws", 1) + f"/sessions/{sid}/stream",
                additional_headers=headers,
                max_size=2**22,
            ) as ws:
                async with asyncio.timeout(90):
                    while True:
                        event = json.loads(await ws.recv())
                        if event["type"] == "ready":
                            break

                async def receive():
                    async for raw in ws:
                        events.append(json.loads(raw))

                receiver = asyncio.create_task(receive())
                started = time.monotonic()
                recording_offset = round((time.time() - session_started) * 1000)
                for seq, offset in enumerate(range(0, len(pcm), 8000)):
                    await ws.send(
                        struct.pack("<QQ", seq, recording_offset + offset // 32)
                        + pcm[offset : offset + 8000]
                    )
                    target = started + (offset + 8000) / 32000
                    await asyncio.sleep(max(0, target - time.monotonic()))
                await asyncio.sleep(8)
                receiver.cancel()
                await asyncio.gather(receiver, return_exceptions=True)
        finally:
            await client.post(f"/sessions/{sid}/stop")
        stored = (await client.get(f"/sessions/{sid}")).json()["events"]
    counts = {
        kind: sum(e["type"] == kind for e in stored)
        for kind in ["transcript", "question", "answer", "gap", "status"]
    }
    latency = [
        e["payload"]["latency_ms"]
        for e in stored
        if e["type"] == "answer" and e["payload"]["version"] == 1
    ]
    report = {
        "audio_seconds": len(pcm) / 32000,
        "counts": counts,
        "session_id": sid,
        "answer_latency_from_detection_ms": {
            "median": float(np.median(latency)),
            "p95": float(np.percentile(latency, 95)),
        }
        if latency
        else None,
        "note": "Replay on PC; not physical Android or ground-truth accuracy evaluation.",
    }
    end_latency = [
        e["payload"]["end_to_answer_ms"]
        for e in stored
        if e["type"] == "answer"
        and e["payload"]["version"] == 1
        and e["payload"].get("end_to_answer_ms") is not None
    ]
    report["end_to_answer_ms"] = (
        {"median": float(np.median(end_latency)), "p95": float(np.percentile(end_latency, 95))}
        if end_latency
        else None
    )
    await asyncio.to_thread(
        Path("runtime/replay-report.json").write_text,
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("file")
    parser.add_argument("--start", type=float, default=300)
    parser.add_argument("--seconds", type=float, default=90)
    parser.add_argument("--server", default="http://127.0.0.1:8000")
    asyncio.run(replay(parser.parse_args()))
