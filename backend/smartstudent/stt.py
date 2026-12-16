import asyncio
import json
import re
import uuid
from collections.abc import Awaitable, Callable
from functools import lru_cache
from typing import Any

import numpy as np
from websockets.asyncio.client import connect

_CREDIT = re.compile(
    r"\b(?:субтитры\s+(?:создал|создавал|сделал|делал)|добавил\s+субтитры)"
    r"[\s:—-]+dima\s*torzok\b[.!…]*",
    re.IGNORECASE,
)


_OUTRO = re.compile(
    r"(?:^|(?<=[.!?…]))\s*(?:продолжение\s+следует|субтитры\s+подогнал\s+[«\"]?симон[»\"]?)[.!…]*\s*$",
    re.IGNORECASE,
)


def clean_transcript(text: str) -> str:
    text = _CREDIT.sub("", text).strip()
    return _OUTRO.sub("", text).strip()


class AudioGain:
    gain = 1.0

    def amplify(self, pcm: bytes) -> np.ndarray:
        data = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
        # One phone packet is normally 250 ms. Ramp gain up, but back off
        # immediately for a loud syllable. Never normalize the noise floor.
        peak = float(np.max(np.abs(data), initial=0))
        rms = float(np.sqrt(np.mean(data * data))) if peak else 0.0
        target = 1.0
        if peak > 0.0015 and peak > 2 * rms and (rms > 0.0008 or peak > 4 * rms):
            target = max(1.0, min(8.0, 0.06 / rms, 0.95 / peak))
        if target > self.gain:
            # Reach the target within 20 ms, even after a long silent gap.
            ramp = min(len(data), 320)
            data[:ramp] *= np.linspace(self.gain, target, ramp, dtype=np.float32)
            data[ramp:] *= target
        else:
            data *= target
        self.gain = target
        return data


class CodexStream(AudioGain):
    """Buffer mono 16 kHz audio only until a pause, urgent tap or hard limit."""

    minimum = 4
    maximum = 8

    def __init__(self, submit: Callable[[bytes, float], None], ready: Callable[[], bool]):
        self.submit = submit
        self.ready = ready
        self.buffer = bytearray()
        self.started = 0.0
        self.quiet = 0
        self.voiced = False
        self.closed = False

    async def send(self, pcm: bytes, timestamp_ms: int) -> None:
        if self.closed:
            return
        data = (self.amplify(pcm) * 32768).clip(-32768, 32767).astype("<i2")
        if not self.buffer:
            self.started = timestamp_ms / 1000
        self.buffer.extend(data.tobytes())
        for offset in range(0, len(data), 1600):
            part = data[offset : offset + 1600]
            if np.std(part) < 65:
                self.quiet += len(part)
            else:
                self.voiced = True
                self.quiet = 0
        # While a turn is running, keep collecting instead of queuing short clips.
        pause = len(self.buffer) >= self.minimum * 32000 and self.quiet >= 4800
        if len(self.buffer) >= self.maximum * 32000 or (
            pause and (not self.voiced or self.ready())
        ):
            self.flush()

    def flush(self):
        if self.voiced:
            self.submit(bytes(self.buffer), self.started)
        self.buffer.clear()
        self.voiced = False
        self.quiet = 0

    async def close(self):
        self.closed = True
        self.buffer.clear()


@lru_cache(maxsize=1)
def turbo_model(name: str):
    from faster_whisper import WhisperModel

    model = WhisperModel(name, device="cuda", compute_type="float16", local_files_only=True)
    # Force lazy CUDA initialization before accepting the first lecture.
    segments, _ = model.transcribe(
        np.zeros(16000, dtype=np.float32), language="ru", beam_size=1, temperature=0
    )
    list(segments)
    return model


class TurboStream(CodexStream):
    """Keep decoding off the event loop and preserve packet order across urgent taps."""

    minimum = 2
    maximum = 5

    def __init__(self, name: str, segment: Callable[[dict], Awaitable[None]]):
        self.name = name
        self.segment = segment
        self.failed = False
        self.pending: asyncio.Queue[tuple[bytes, float]] = asyncio.Queue(maxsize=6)
        self.worker: asyncio.Task | None = None
        super().__init__(self.enqueue, lambda: self.worker is None or self.worker.done())

    def enqueue(self, pcm: bytes, start: float) -> None:
        if self.pending.full():
            self.buffer.clear()
            self.voiced = False
            self.quiet = 0
            raise RuntimeError("Whisper queue full")
        self.pending.put_nowait((pcm, start))
        if self.ready():
            self.worker = asyncio.create_task(self.decode())

    def recognize(self, pcm: bytes) -> str:
        audio = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768
        segments, _ = turbo_model(self.name).transcribe(
            audio, language="ru", beam_size=1, temperature=0, condition_on_previous_text=False
        )
        return clean_transcript(" ".join(s.text.strip() for s in segments))

    async def decode(self) -> None:
        while not self.pending.empty():
            pcm, start = self.pending.get_nowait()
            try:
                text = await asyncio.to_thread(self.recognize, pcm)
                self.failed = False
                if text:
                    await self.segment(
                        {
                            "id": uuid.uuid4().hex,
                            "text": text,
                            "final": True,
                            "start": start,
                            "end": start + len(pcm) / 32000,
                        }
                    )
            except Exception:
                self.failed = True
                await self.segment({"error": "Whisper не смог распознать фрагмент аудио"})
            finally:
                self.pending.task_done()

    async def drain(self) -> None:
        self.flush()
        await self.pending.join()
        if self.failed:
            raise RuntimeError("Whisper failed")

    async def close(self):
        await super().close()
        if self.worker and not self.worker.done():
            self.worker.cancel()
            await asyncio.gather(self.worker, return_exceptions=True)


class WhisperStream(AudioGain):
    """Small protocol adapter; audio is float32 for WhisperLive, never written to disk."""

    def __init__(self, url: str, model: str, callback: Callable[[dict], Awaitable[None]]):
        self.url, self.model, self.callback = url, model, callback
        self.socket: Any = None
        self.reader: asyncio.Task | None = None
        self.uid = uuid.uuid4().hex
        self.seen: dict[str, tuple[str, bool]] = {}
        self.samples = 0
        self.gain = 1.0
        self.timeline: list[tuple[float, float]] = []
        self.recent: dict[str, dict] = {}

    async def start(self) -> None:
        self.socket = await connect(self.url, max_size=2**20, open_timeout=5)
        await self.socket.send(
            json.dumps(
                {
                    "uid": self.uid,
                    "language": "ru",
                    "task": "transcribe",
                    "model": self.model,
                    "use_vad": True,
                    "vad_parameters": {"threshold": 0.4, "speech_pad_ms": 400},
                    "send_last_n_segments": 10,
                    "same_output_threshold": 3,
                }
            )
        )
        try:
            async with asyncio.timeout(60):
                while True:
                    message = json.loads(await self.socket.recv())
                    if message.get("status") in {"ERROR", "WAIT"}:
                        raise RuntimeError("WhisperLive not available")
                    if message.get("message") == "SERVER_READY":
                        break
        except BaseException:
            await self.socket.close()
            self.socket = None
            raise
        self.reader = asyncio.create_task(self.read())

    def lecture_time(self, audio_time: float) -> float:
        for sent, recorded in reversed(self.timeline):
            if sent <= audio_time:
                return recorded + audio_time - sent
        return audio_time

    async def send(self, pcm: bytes, timestamp_ms: int) -> None:
        if self.socket is None or (self.reader is not None and self.reader.done()):
            raise RuntimeError("Speech service disconnected")
        audio_time = self.samples / 16000
        recorded = timestamp_ms / 1000
        if not self.timeline or abs(self.lecture_time(audio_time) - recorded) > 0.2:
            self.timeline.append((audio_time, recorded))
        data = self.amplify(pcm)
        await self.socket.send(data.tobytes())
        self.samples += len(data)

    async def read(self) -> None:
        try:
            async for raw in self.socket:
                message = json.loads(raw)
                if message.get("message") == "DISCONNECT" or message.get("status") == "ERROR":
                    raise RuntimeError("Speech service disconnected")
                await self.accept_segments(message.get("segments", []))
        except asyncio.CancelledError:
            raise
        except Exception:
            await self.callback({"error": "Распознавание прервано. Подключись к лекции заново"})

    async def accept_segments(self, segments: list[dict]) -> None:
        for segment in segments:
            start, end = float(segment["start"]), float(segment["end"])
            text = clean_transcript(segment["text"])
            normalized = " ".join(re.findall(r"\w+", text.casefold().replace("ё", "е")))
            if not normalized:
                continue
            key = f"{self.uid}-{start:.3f}"
            for previous_key, previous in reversed(self.recent.items()):
                overlap = min(end, previous["end"]) - max(start, previous["start"])
                old = previous["normalized"]
                # A draft may already use an older ID after Whisper shifted its start.
                # Later corrections at the new start still belong to that same draft.
                draft = not self.seen[previous_key][1]
                if draft and start == previous["start"] and overlap > 0:
                    key = previous_key
                    break
                related = normalized == old or (
                    (
                        min(len(old), len(normalized)) >= 12
                        or (draft and min(len(old), len(normalized)) >= 2)
                    )
                    and (normalized.startswith(old) or old.startswith(normalized))
                )
                if related and (overlap > 0.15 or abs(start - previous["start"]) < 0.2):
                    key = previous_key
                    break
            completed = bool(segment.get("completed", False))
            value = (text, completed)
            if self.seen.get(key) == value or self.seen.get(key, ("", False))[1]:
                continue
            self.seen[key] = value
            self.recent[key] = {"start": start, "end": end, "normalized": normalized}
            while len(self.recent) > 200:
                oldest = next(iter(self.recent))
                del self.recent[oldest]
                self.seen.pop(oldest, None)
            await self.callback(
                {
                    "id": key,
                    "text": text,
                    "final": completed,
                    "start": self.lecture_time(start),
                    "end": self.lecture_time(end),
                }
            )

    async def close(self) -> None:
        if self.socket is not None:
            try:
                await self.socket.send(b"END_OF_AUDIO")
                await asyncio.sleep(0.3)
            except Exception:
                pass
            await self.socket.close()
        if self.reader:
            self.reader.cancel()
            await asyncio.gather(self.reader, return_exceptions=True)
