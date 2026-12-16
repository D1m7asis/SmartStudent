"""One active lecture, one local reader. No model or shell is invoked by the mailbox."""

import asyncio
import base64
import io
import time
from collections import deque
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response
from PIL import Image, ImageChops, ImageFilter, ImageOps
from pydantic import BaseModel, ConfigDict, Field

from .schemas import Answer
from .store import new_id
from .stt import clean_transcript

if TYPE_CHECKING:
    from .engine import Lecture


class Reply(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(default="", max_length=2000)
    draft: str = Field(default="", max_length=3000)
    transcript: str | None = Field(default=None, max_length=6000)
    answer: Answer | None
    summary: str = Field(default="", max_length=4000)
    image: str = Field(default="", max_length=11_184_812)


def prepare_image(encoded: str) -> bytes:
    """Decode a local attachment, discard metadata and bound the phone's decode cost."""
    try:
        data = base64.b64decode(encoded, validate=True)
        if len(data) > 8 * 1024 * 1024:
            raise ValueError
        with Image.open(io.BytesIO(data), formats=("JPEG", "PNG", "WEBP")) as original:
            if original.width * original.height > 16_000_000 or getattr(
                original, "is_animated", False
            ):
                raise ValueError
            original.thumbnail((1280, 1280))
            frame = ImageOps.exif_transpose(original).convert("RGBA")
            result = Image.new("RGB", frame.size, "white")
            result.paste(frame, mask=frame.getchannel("A"))
            output = io.BytesIO()
            result.save(output, format="JPEG", quality=88)
            if output.tell() > 2 * 1024 * 1024:
                raise ValueError
            return output.getvalue()
    except (ValueError, OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise HTTPException(
            422, "Нужна статичная картинка PNG, JPEG или WebP до 8 МБ и 16 Мп"
        ) from exc


class Lookup(BaseModel):
    kind: Literal["materials", "web", "google"]
    query: str = Field(min_length=1, max_length=400)


@dataclass
class Turn:
    kind: Literal["speech", "manual", "urgent"]
    lines: list[dict]
    question: str = ""
    id: str = field(default_factory=new_id)
    started: float = field(default_factory=time.monotonic)
    sources: dict[str, dict] = field(default_factory=dict)
    delivered: bool = False
    promoted: bool = False
    candidate: str = ""
    matched_query: str = ""
    audio: bytes = b""
    audio_start: float = 0
    frame: bytes | None = None
    slides: list[dict] = field(default_factory=list)


def slide_top(image: Image.Image) -> int:
    # A light presentation below a dark meeting strip. Keep the whole frame
    # when the boundary is ambiguous (dark slides, desktop, full-screen video).
    rows = list(image.convert("L").resize((1, image.height), Image.Resampling.BOX).tobytes())
    top = next((i for i, value in enumerate(rows) if value >= 120), 0)
    if not image.height // 16 <= top <= image.height // 5:
        return 0
    if max(rows[: top - 1], default=255) >= 80:
        return 0
    if sum(v >= 100 for v in rows[top:]) < image.height * 0.65:
        return 0
    return top


def same_frame(first: bytes | None, second: bytes | None) -> bool:
    if first == second:
        return True
    if not first or not second:
        return False
    try:
        with (
            Image.open(io.BytesIO(first), formats=["JPEG"]) as a,
            Image.open(io.BytesIO(second), formats=["JPEG"]) as b,
        ):
            if a.size != b.size or max(a.size) > 1280:
                return False
            top = slide_top(a)
            if top != slide_top(b):
                return False
            box = (0, top, a.width, a.height)
            delta = ImageChops.difference(a.crop(box).convert("RGB"), b.crop(box).convert("RGB"))
            # Ignore isolated compression noise, never a sharp glyph or a cluster.
            if any(any(c.histogram()[65:]) for c in delta.split()):
                return False
            return all(
                not any(c.histogram()[21:]) for c in delta.filter(ImageFilter.BoxBlur(1)).split()
            )
    except (OSError, Image.DecompressionBombError):
        return False


class LiveChat:
    def __init__(self, lecture: "Lecture"):
        self.lecture = lecture
        self.queue: deque[Turn] = deque()
        self.changed = asyncio.Event()
        self.audio_done = asyncio.Event()
        self.audio_done.set()
        self.tap_lock = asyncio.Lock()
        # An empty draft marks a context that already has a published or requested answer.
        self.prepared: tuple[Turn, str] | None = None
        self.last_poll = 0.0
        self.online: bool | None = None

    def check_listener(self, *, force: bool = False) -> None:
        online = time.monotonic() - self.last_poll < 65 and bool(self.last_poll)
        if force or online != self.online:
            self.online = online
            self.lecture.emit(
                "status",
                {
                    "message": "Чат Codex на связи"
                    if online
                    else "Чат Codex не на связи. Проверь, запущен ли на ПК обработчик лекции."
                },
            )

    def revise_urgent(self, line: dict) -> bool:
        for turn in self.queue:
            if turn.kind != "urgent":
                break
            if turn.lines and turn.lines[-1]["id"] == line["id"]:
                turn.lines[-1] = line
                if line["final"]:
                    self.changed.set()
                return True
        return False

    def snapshot(self, turn: Turn) -> None:
        turn.frame = None
        turn.slides = []
        frame = self.lecture.tab_frame
        if frame and time.monotonic() - frame[0] > 5:
            return
        turn.slides = list(self.lecture.slide_sources)
        if frame and self.lecture.tab_active:
            turn.frame = frame[1]

    def audio(self, pcm: bytes, start: float) -> None:
        if self.lecture.closed:
            return
        pending = [t for t in self.queue if t.audio and t.kind == "speech"]
        if len(pending) >= 12:
            lost = pending[1]
            self.queue.remove(lost)
            self.lecture.emit("gap", {"text": "Codex не успевает. Пропущен фрагмент аудио."})
        turn = Turn("speech", [], audio=pcm, audio_start=start)
        self.snapshot(turn)
        self.queue.append(turn)
        self.audio_done.clear()
        self.changed.set()
        self.check_listener()

    def speech(self, line: dict) -> None:
        if (
            self.queue
            and self.queue[-1].kind == "speech"
            and not self.queue[-1].audio
            and not self.queue[-1].delivered
            and len(self.queue[-1].lines) < 8
        ):
            self.queue[-1].lines.append(line)
        else:
            self.queue.append(Turn("speech", [line]))
        if self.lecture.settings.chat_whisper or "?" in line["text"]:
            self.snapshot(self.queue[-1])
        self.changed.set()
        self.check_listener()

    def urgent(self) -> bool:
        lines = self.lecture.recent_speech()
        if not lines or self.lecture.closed:
            return False
        turn = Turn("urgent", lines, "Ответ по последней реплике")
        self.snapshot(turn)

        def matches(other: Turn) -> bool:
            return (
                bool(other.lines)
                and other.lines[-1] == lines[-1]
                and other.slides == turn.slides
                and same_frame(other.frame, turn.frame)
            )

        if self.prepared and matches(self.prepared[0]):
            source, draft = self.prepared
            if not draft:
                return True
            if time.monotonic() - source.started < 15:
                self.announce(turn)
                self.lecture.publish_answer(
                    turn.id,
                    turn.question,
                    Answer(short=draft),
                    [],
                    False,
                    "codex-chat",
                    1,
                    turn.started,
                )
                self.prepared = (turn, "")
                return True
        if self.queue:
            head = self.queue[0]
            if head.kind == "speech" and head.delivered and matches(head):
                # Keep the reader's ID and lines stable so its interrupt poll stays valid.
                head.kind = "urgent"
                head.promoted = True
                head.question = turn.question
                head.started = turn.started
                self.prepared = (head, "")
                self.announce(head)
                return True
        self.request(turn.question, urgent=True)
        urgent = self.queue[0]
        if self.prepared:
            source, draft = self.prepared
            if (
                draft
                and time.monotonic() - source.started < 15
                and source.lines[-1] in lines
                and source.slides == urgent.slides
                and same_frame(source.frame, urgent.frame)
            ):
                # The tail changed. Only the model can validate the old draft.
                urgent.candidate = draft
        self.prepared = (urgent, "")
        return True

    def request(self, text: str, *, urgent: bool = False) -> None:
        lines = self.lecture.recent_speech()
        turn = Turn("urgent" if urgent else "manual", lines, text)
        self.snapshot(turn)
        if urgent:
            # Reissue untranscribed audio under a new ID, invalidating in-flight replies.
            for pending in reversed(list(self.queue)):
                if pending.kind != "speech" or not pending.audio:
                    continue
                if len(turn.audio) + len(pending.audio) > 24 * 32000:
                    break
                if not turn.audio and not turn.frame:
                    turn.frame, turn.slides = pending.frame, pending.slides
                turn.audio = pending.audio + turn.audio
                turn.audio_start = pending.audio_start
                self.queue.remove(pending)
            # Promote the covered audio, including an already fetched narrative batch.
            covered = {line["id"] for line in lines}
            self.queue = deque(
                t
                for t in self.queue
                if t.kind != "speech"
                or t.audio
                or any(line["id"] not in covered for line in t.lines)
            )
            self.queue.appendleft(turn)
        else:
            index = next(
                (i for i, t in enumerate(self.queue) if t.kind == "speech"), len(self.queue)
            )
            self.queue.insert(index, turn)
        self.announce(turn)

    def announce(self, turn: Turn) -> None:
        self.lecture.emit(
            "question",
            {
                "question": turn.question,
                "historical": False,
                "urgent": turn.kind == "urgent",
                "question_end": time.time() - self.lecture.started,
            },
            turn.id,
        )
        self.changed.set()
        self.check_listener()

    def current(self, turn_id: str) -> Turn:
        if self.lecture.closed or not self.queue or self.queue[0].id != turn_id:
            raise HTTPException(409, "Запрос сменился или уже обработан. Получите следующий.")
        return self.queue[0]

    async def wait_for_change(self, seconds: float) -> None:
        self.changed.clear()
        try:
            async with asyncio.timeout(seconds):
                await self.changed.wait()
        except TimeoutError:
            pass

    async def next(self, wait: float, include_materials: bool = False) -> dict:
        self.last_poll = time.monotonic()
        self.check_listener()
        if not self.queue and not self.lecture.closed:
            await self.wait_for_change(wait)
        if (
            self.queue
            and self.queue[0].kind == "urgent"
            and self.queue[0].lines
            and not self.queue[0].lines[-1]["final"]
        ):
            # A tap can coincide with the first, still unstable syllable.
            await self.wait_for_change(
                min(0.35, max(0, wait - (time.monotonic() - self.last_poll)))
            )
        if self.tap_lock.locked():
            async with self.tap_lock:
                pass
        result = {"session": self.lecture.id}
        if self.lecture.closed:
            return {**result, "state": "ended"}
        if not self.queue:
            return {**result, "state": "waiting"}
        turn = self.queue[0]
        turn.delivered = True
        lookup = time.monotonic()
        note = ""
        if turn.kind != "speech" or include_materials:
            # Include fast full-text matches without waiting for a cold embedding model.
            query = (
                turn.question
                if turn.kind == "manual"
                else " ".join(line["text"] for line in reversed(turn.lines))
            )
            if query != turn.matched_query:
                try:
                    hits = await asyncio.to_thread(
                        self.lecture.materials.search,
                        self.lecture.course,
                        query,
                        lexical_only=True,
                        include_library=include_materials
                        and not self.lecture.settings.active_course_id,
                    )
                    turn.sources.update({s["id"]: s for s in hits})
                    turn.matched_query = query
                except Exception:
                    note = "Не удалось проверить материалы курса. Укажите ограничение в ответе."
            if self.lecture.closed:
                return {**result, "state": "ended"}
            if not self.queue or self.queue[0] is not turn:
                return {**result, "state": "waiting"}
        for slide in turn.slides:
            turn.sources[slide["id"]] = slide
        for line in turn.lines:
            turn.sources[line["id"]] = {
                "id": line["id"],
                "kind": "lecture",
                "title": "Лекция",
                "start": line["start"],
                "text": line["text"],
            }
        return {
            **result,
            "state": "ready",
            "id": turn.id,
            "kind": turn.kind,
            "anticipate": self.lecture.settings.chat_whisper and turn.kind == "speech",
            "candidate": turn.candidate,
            "question": turn.question,
            "summary": self.lecture.summary,
            "speech": turn.lines,
            "queue_ms": round((lookup - turn.started) * 1000),
            "search_ms": round((time.monotonic() - lookup) * 1000),
            "has_frame": bool(turn.frame),
            "has_audio": bool(turn.audio),
            "materials": [
                self.excerpt(s) for s in turn.sources.values() if s["kind"] == "material"
            ],
            "note": note,
        }

    @staticmethod
    def excerpt(source: dict) -> dict:
        return {
            k: v
            for k, v in source.items()
            if k in ("id", "title", "subject", "location", "url", "text")
        }

    async def lookup(self, turn_id: str, body: Lookup) -> dict:
        turn = self.current(turn_id)
        if len(turn.sources) >= 30:
            raise HTTPException(429, "Для этой реплики уже собрано достаточно источников")
        note = ""
        if body.kind == "materials":
            sources = await asyncio.to_thread(
                self.lecture.materials.search, self.lecture.course, body.query
            )
        else:
            sources, note = await self.lecture.search.search(
                body.query, google=body.kind == "google"
            )
            for source in sources:
                source["id"] = "web-" + new_id()
        self.current(turn_id)
        turn.sources.update({s["id"]: s for s in sources})
        return {"sources": [self.excerpt(s) for s in sources], "note": note}

    async def reply(self, turn_id: str, body: Reply) -> dict:
        # The tap may still be waiting for the last Whisper segment. Recheck the
        # queue only after it has either promoted this turn or invalidated its ID.
        if self.tap_lock.locked():
            async with self.tap_lock:
                pass
        turn = self.current(turn_id)
        if turn.promoted and not body.answer:
            if not body.draft.strip():
                turn.promoted = False
                self.changed.set()
                return {"accepted": True, "pending": len(self.queue)}
            body.answer = Answer(short=body.draft.strip())
        if turn.audio and body.transcript is None:
            raise HTTPException(422, "Нужна расшифровка аудио")
        if body.image and not body.answer:
            raise HTTPException(422, "Картинка требует ответа")
        if body.answer is None and turn.kind != "speech":
            raise HTTPException(422, "На прямой запрос нужно ответить")
        if body.answer:
            question = body.question.strip() or turn.question
            if not question or not body.answer.short.strip():
                raise HTTPException(422, "Нужны вопрос и короткий ответ")
            if not set(body.answer.source_ids).issubset(turn.sources):
                raise HTTPException(422, "Источник не относится к этому запросу")
            if body.image:
                jpeg = await asyncio.to_thread(prepare_image, body.image)
                self.current(turn_id)
                self.lecture.store.execute(
                    "INSERT INTO answer_images VALUES(?,?,?)", (self.lecture.id, turn.id, jpeg)
                )
        if turn.audio:
            text = clean_transcript(body.transcript or "")
            if text and text != "∅":
                line = {
                    "id": turn.id,
                    "text": text,
                    "final": True,
                    "start": turn.audio_start,
                    "end": turn.audio_start + len(turn.audio) / 32000,
                }
                self.lecture.transcript.append(line)
                self.lecture.emit("transcript", line, turn.id)
        if body.answer:
            if turn.kind == "speech":
                ended = (
                    turn.audio_start + len(turn.audio) / 32000
                    if turn.audio
                    else turn.lines[-1]["end"]
                )
                self.lecture.emit(
                    "question",
                    {"question": question, "historical": False, "question_end": ended},
                    turn.id,
                )
                self.lecture.question_ends[turn.id] = self.lecture.started + ended
            self.lecture.publish_answer(
                turn.id,
                question,
                body.answer,
                list(turn.sources.values()),
                False,
                "codex-chat",
                1,
                turn.started,
                has_image=bool(body.image),
            )
            self.lecture.question_ends.pop(turn.id, None)
        if turn.kind == "speech" and self.lecture.settings.chat_whisper and turn.lines:
            self.prepared = (
                (turn, "" if body.answer else body.draft.strip())
                if (body.answer or body.draft.strip())
                else None
            )
        if body.summary.strip():
            self.lecture.summary = body.summary.strip()
            self.lecture.store.execute(
                "UPDATE sessions SET summary=? WHERE id=?", (self.lecture.summary, self.lecture.id)
            )
        self.queue.popleft()
        if not any(t.audio for t in self.queue):
            self.audio_done.set()
        return {"accepted": True, "pending": len(self.queue)}

    def close(self) -> None:
        for turn in self.queue:
            if turn.kind != "speech":
                self.lecture.emit(
                    "answer_cancelled",
                    {"question": turn.question, "message": "Лекция завершена до получения ответа"},
                    turn.id,
                )
        self.prepared = None
        self.queue.clear()
        self.audio_done.set()
        self.changed.set()


def chat_routes(lectures: dict[str, "Lecture"]) -> APIRouter:
    router = APIRouter(prefix="/chat")

    def active(request: Request) -> LiveChat | None:
        if (
            not request.client
            or request.client.host not in ("127.0.0.1", "::1")
            or any(
                name in request.headers
                for name in ("forwarded", "x-forwarded-for", "x-forwarded-host")
            )
        ):
            raise HTTPException(403, "Доступно только на ПК")
        return next((s.chat for s in lectures.values() if not s.closed), None)

    @router.get("/next")
    async def receive(
        request: Request,
        session: str = "",
        wait: float = Query(25, ge=0, le=30),
        include_materials: bool = False,
        poll: bool = False,
    ):
        chat = active(request)
        if session and (not chat or chat.lecture.id != session):
            return {"state": "ended", "session": session}
        if not chat:
            return {"state": "idle"}
        if poll:
            chat.last_poll = time.monotonic()
            if not chat.queue:
                return {"state": "waiting"}
            turn = chat.queue[0]
            return {"id": turn.id, "speech": turn.lines}
        return await chat.next(wait, include_materials)

    @router.get("/{turn_id}/audio")
    async def audio(request: Request, turn_id: str):
        chat = active(request)
        if not chat:
            raise HTTPException(409, "Нет активной лекции")
        data = chat.current(turn_id).audio
        if not data:
            raise HTTPException(404, "Нет аудио")
        return Response(
            data, media_type="application/octet-stream", headers={"Cache-Control": "no-store"}
        )

    @router.get("/{turn_id}/frame")
    async def frame(request: Request, turn_id: str):
        chat = active(request)
        if not chat:
            raise HTTPException(409, "Нет активной лекции")
        data = chat.current(turn_id).frame
        if not data:
            raise HTTPException(404, "Нет кадра для этого вопроса")
        return Response(data, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    @router.post("/{turn_id}/search")
    async def search(request: Request, turn_id: str, body: Lookup):
        chat = active(request)
        if not chat:
            raise HTTPException(409, "Нет активной лекции")
        return await chat.lookup(turn_id, body)

    @router.post("/{turn_id}/reply")
    async def reply(request: Request, turn_id: str, body: Reply):
        chat = active(request)
        if not chat:
            raise HTTPException(409, "Нет активной лекции")
        return await chat.reply(turn_id, body)

    return router
