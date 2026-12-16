import asyncio
import base64
import contextlib
import difflib
import re
import time
from collections import deque
from pathlib import Path

from .chat import LiveChat
from .config import Settings
from .llm import Models
from .materials import Materials
from .schemas import Analysis, Answer, Preparation
from .search import WebSearch
from .store import Store, new_id
from .stt import CodexStream, TurboStream, WhisperStream

ANSWER_TASK = "Дай короткий устный ответ (2–4 предложения), объяснение и пример. Укажи только подтверждающие source_ids. Если данных недостаточно, напиши ограничение. prepared — лишь черновик: проверь по окончательной формулировке вопроса."


def normalize(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.lower().replace("ё", "е")))


def source_context(sources: list[dict]) -> list[dict]:
    allowance = max(200, 6000 // max(1, len(sources)))
    return [
        {
            "id": s["id"],
            "kind": s["kind"],
            "title": s.get("title", ""),
            "text": s["text"][:allowance],
        }
        for s in sources
    ]


class Lecture:
    def __init__(
        self,
        session: dict,
        settings: Settings,
        store: Store,
        models: Models,
        materials: Materials,
        search: WebSearch,
        *,
        live_chat: bool = False,
    ):
        self.id, self.course = session["id"], session["course_id"]
        self.settings, self.store, self.models = settings, store, models
        self.cleanup_done = asyncio.Event()
        self.materials, self.search = materials, search
        self.started = session["started"]
        self.last_seq = session["last_seq"]
        self.tab_active = False
        self.telemost_url = ""
        self.meeting_task: asyncio.Task | None = None
        self.slide_sources: list[dict] = []
        self.tab_frame: tuple[float, bytes] | None = None
        self.slide_images: dict[str, Path] = {}
        self.audio_lock = asyncio.Lock()
        self.local_lock = asyncio.Lock()
        self.listeners: set[asyncio.Queue] = set()
        self.transcript: deque[dict] = deque(maxlen=100)
        self.partial: dict | None = None
        self.chat = LiveChat(self) if live_chat else None
        self.last_request: tuple[str, str] | None = None
        self.pending: list[dict] = []
        self.topic = ""
        self.summary = ""
        self.prepared: list[dict] = []
        self.questions: deque[tuple[str, float]] = deque(maxlen=100)
        self.question_ends: dict[str, float] = {}
        self.last_content = 0
        self.last_prepared = 0
        self.closed = False
        self.stt: WhisperStream | CodexStream | None = None
        self.analysis_task: asyncio.Task | None = None
        self.answer_task: asyncio.Task | None = None
        self.preparation_task: asyncio.Task | None = None
        self.timer = asyncio.create_task(self.prepare_loop())
        self.last_audio_at = time.monotonic()
        self.prefetch_task: asyncio.Task | None = None
        self.prefetched_query = ""
        self.prefetched_sources: list[dict] = []
        self.last_prefetch = 0.0

    def emit(self, kind: str, payload: dict, event_id: str | None = None) -> dict:
        event = self.store.event(self.id, kind, payload, event_id)
        for listener in tuple(self.listeners):
            if listener.full():
                # A slow client reconnects/replays persisted events, rather than using unbounded RAM.
                with contextlib.suppress(asyncio.QueueEmpty):
                    listener.get_nowait()
            listener.put_nowait(event)
        return event

    async def start_stt(self) -> None:
        async with self.audio_lock:
            if isinstance(self.stt, CodexStream):
                return
            if self.chat:
                if self.settings.chat_whisper:
                    self.stt = TurboStream(self.settings.stt_model, self.segment)
                else:
                    self.stt = CodexStream(self.chat.audio, self.chat.audio_done.is_set)
                return
            if self.stt and self.stt.reader and not self.stt.reader.done():
                return
            if self.stt:
                await self.stt.close()
            self.stt = WhisperStream(self.settings.stt_url, self.settings.stt_model, self.segment)
            await self.stt.start()

    async def audio(self, seq: int, timestamp_ms: int, pcm: bytes) -> int:
        async with self.audio_lock:
            if self.closed:
                raise ValueError("Session ended")
            if seq <= self.last_seq:
                return self.last_seq
            if len(pcm) < 2 or len(pcm) > 32000 or len(pcm) % 2:
                raise ValueError("Invalid PCM packet")
            elapsed = max(0, time.time() - self.started)
            if seq < 0 or timestamp_ms < 0 or timestamp_ms > (elapsed + 30) * 1000:
                raise ValueError("Invalid audio timestamp")
            if self.stt is None:
                raise RuntimeError("Speech service not ready")
            if not self.tab_active:
                await self.stt.send(pcm, timestamp_ms)
            if seq > self.last_seq + 1:
                self.emit(
                    "gap",
                    {
                        "from_seq": self.last_seq + 1,
                        "to_seq": seq - 1,
                        "text": "Часть аудио потеряна при разрыве связи",
                    },
                )
            self.last_seq = seq
            self.last_audio_at = time.monotonic()
            self.store.execute("UPDATE sessions SET last_seq=? WHERE id=?", (seq, self.id))
            return seq

    async def segment(self, segment: dict) -> None:
        if "error" in segment:
            self.emit("status", {"message": segment["error"]})
            return
        self.emit("transcript", segment, segment["id"])
        if not segment["final"]:
            self.partial = segment
        elif self.partial and self.partial["id"] == segment["id"]:
            self.partial = None
        if self.chat:
            revised = self.chat.revise_urgent(segment)
            if revised and self.last_request and self.last_request[0] == segment["id"]:
                self.last_request = (segment["id"], normalize(segment["text"]))
            if segment["final"] and segment["text"] and not self.closed:
                self.transcript.append(segment)
                if not revised and self.last_request != (segment["id"], normalize(segment["text"])):
                    self.chat.speech(segment)
            return
        if (
            not segment["final"]
            and len(segment["text"]) > 20
            and time.monotonic() - self.last_prefetch > 5
            and (self.prefetch_task is None or self.prefetch_task.done())
        ):
            self.last_prefetch = time.monotonic()
            self.prefetch_task = asyncio.create_task(self.prefetch(segment["text"]))
        if not segment["final"] or not segment["text"]:
            return
        self.transcript.append(segment)
        self.pending.append(segment)
        self.last_content += 1
        if self.analysis_task is None or self.analysis_task.done():
            self.analysis_task = asyncio.create_task(self.analyze_loop())

    async def prefetch(self, text: str) -> None:
        try:
            sources = await asyncio.to_thread(self.materials.search, self.course, text[-1000:])
            self.prefetched_query, self.prefetched_sources = text, sources
        except Exception:
            self.prefetched_query, self.prefetched_sources = "", []

    def context(self) -> dict:
        recent = list(self.transcript)[-25:]
        # Character caps also bound Russian token expansion in the 8k local context.
        return {
            "topic": self.topic,
            "summary": self.summary[:1000],
            "recent": [
                {"id": r["id"], "start": r["start"], "text": r["text"][:300]} for r in recent
            ][-10:],
        }

    async def analyze_loop(self) -> None:
        while self.pending and not self.closed:
            await asyncio.sleep(2)
            batch, self.pending = self.pending, []
            if any(
                re.search(
                    r"\?|^(?:почему|зачем|как|что|чем|како|объясните|назовите)", s["text"], re.I
                )
                for s in batch
            ):
                await self.cancel_preparation()
            try:
                async with self.local_lock:
                    analysis = await self.models.local(
                        "Определи тип последних фраз. question — содержательный вопрос, требующий ответа. organizational — перекличка/расписание. rhetorical — риторический вопрос. answered=true, если говорящий уже сам дал ответ. Сохрани текущую тему, если она не изменилась.",
                        {**self.context(), "new": " ".join(s["text"] for s in batch)[-2000:]},
                        Analysis,
                        250,
                    )
                if analysis.topic and normalize(analysis.topic) != normalize(self.topic):
                    self.topic = analysis.topic
                    self.prepared = []
                    self.emit("preparation", {"topic": self.topic, "questions": []})
                if analysis.kind == "question" and analysis.question and not analysis.answered:
                    age = time.time() - self.started - batch[-1]["end"]
                    await self.question(
                        analysis.question, historical=age > 15, question_end=batch[-1]["end"]
                    )
            except asyncio.CancelledError:
                raise
            except Exception:
                self.emit(
                    "status", {"message": "Локальный анализ недоступен; транскрипция продолжается"}
                )

    async def cancel_preparation(self) -> None:
        if self.preparation_task and not self.preparation_task.done():
            self.preparation_task.cancel()
            await asyncio.gather(self.preparation_task, return_exceptions=True)

    def recent_speech(self) -> list[dict]:
        lines = list(self.transcript)[-8:]
        if (
            self.partial
            and self.partial["text"]
            and (not lines or self.partial["end"] >= lines[-1]["end"])
        ):
            lines.append(self.partial)
        return [line for line in lines if line["end"] >= lines[-1]["end"] - 30]

    async def answer_now(self) -> bool:
        if self.chat and isinstance(self.stt, TurboStream):
            async with self.chat.tap_lock:
                await asyncio.wait_for(self.stt.drain(), timeout=4)
                return self.chat.urgent()
        elif self.chat and isinstance(self.stt, CodexStream):
            self.stt.flush()
            if any(t.audio for t in self.chat.queue):
                if not any(t.kind == "urgent" for t in self.chat.queue):
                    self.chat.request("Ответ по последней реплике", urgent=True)
                return True
        lines = self.recent_speech()
        if not lines:
            return False
        marker = (lines[-1]["id"], normalize(lines[-1]["text"]))
        if marker == self.last_request:
            return True
        if self.chat:
            self.chat.request("Ответ по последней реплике", urgent=True)
        else:
            await self.question(" ".join(line["text"] for line in lines)[-2000:], manual=True)
        self.last_request = marker
        return True

    async def question(
        self,
        text: str,
        historical: bool = False,
        manual: bool = False,
        question_end: float | None = None,
    ) -> None:
        if self.chat:
            self.chat.request(text)
            return
        norm, now = normalize(text), time.monotonic()
        if not manual and any(
            now - at < 120 and difflib.SequenceMatcher(None, norm, old).ratio() > 0.9
            for old, at in self.questions
        ):
            return
        self.questions.append((norm, now))
        await self.cancel_preparation()
        if self.answer_task and not self.answer_task.done():
            self.answer_task.cancel()
            await asyncio.gather(self.answer_task, return_exceptions=True)
        qid = new_id()
        ended = question_end if question_end is not None else time.time() - self.started
        self.question_ends[qid] = self.started + ended
        if len(self.question_ends) > 100:
            del self.question_ends[next(iter(self.question_ends))]
        self.emit(
            "question", {"question": text, "historical": historical, "question_end": ended}, qid
        )
        self.answer_task = asyncio.create_task(self.answer(qid, text, historical))

    async def answer(self, qid: str, question: str, historical: bool) -> None:
        started = time.monotonic()
        search_task: asyncio.Task | None = None
        local: Answer | None = None
        try:
            if (
                self.prefetched_sources
                and difflib.SequenceMatcher(
                    None, normalize(question), normalize(self.prefetched_query)
                ).ratio()
                > 0.8
            ):
                sources = list(self.prefetched_sources)
            else:
                sources = await asyncio.to_thread(self.materials.search, self.course, question)
            sources += [
                {
                    "id": r["id"],
                    "kind": "lecture",
                    "title": "Лекция",
                    "start": r["start"],
                    "text": r["text"][:600],
                }
                for r in list(self.transcript)[-6:]
            ]
            material_count = sum(s["kind"] == "material" for s in sources)
            if material_count < 2 or re.search(
                r"сейчас|сегодня|актуальн|последн|202[6-9]", question, re.I
            ):
                search_task = asyncio.create_task(self.search.search(question))
            cached = next(
                (
                    c["answer"]
                    for c in self.prepared
                    if difflib.SequenceMatcher(
                        None, normalize(c["question"]), normalize(question)
                    ).ratio()
                    > 0.75
                ),
                None,
            )
            data = {
                "question": question,
                "context": {"topic": self.topic, "summary": self.summary[:1200]},
                "sources": source_context(sources),
                "prepared": cached.get("short", "")[:1200] if cached else None,
            }
            try:
                async with self.local_lock:
                    local = await self.models.local(ANSWER_TASK, data, Answer)
                self.publish_answer(qid, question, local, sources, historical, "local", 1, started)
                material_ids = {s["id"] for s in sources if s["kind"] == "material"}
                if search_task is None and not material_ids.intersection(local.source_ids):
                    search_task = asyncio.create_task(self.search.search(question))
            except asyncio.CancelledError:
                raise
            except Exception:
                self.emit(
                    "status",
                    {"message": "Локальная генерация недоступна; проверяется бесплатное облако"},
                )
            note = ""
            if search_task:
                web, note = await search_task
                sources.extend(web)
                data["sources"] = source_context(sources)
            image = None
            visual = next((s for s in sources if s.get("image")), None)
            if visual and re.search(r"формул|схем|рисун|график|изображ|таблиц", question, re.I):
                path = self.store.root / visual["image"]
                image = "data:image/jpeg;base64," + base64.b64encode(path.read_bytes()).decode()
                data["image_source_id"] = visual["id"]
            cloud = await self.models.cloud(ANSWER_TASK, data, Answer, image=image)
            if cloud:
                self.publish_answer(
                    qid, question, cloud, sources, historical, "openrouter-free", 2, started, note
                )
            elif any(s["kind"] == "web" for s in sources):
                async with self.local_lock:
                    enriched = await self.models.local(ANSWER_TASK, data, Answer)
                self.publish_answer(
                    qid, question, enriched, sources, historical, "local", 2, started, note
                )
            elif local is None:
                self.emit(
                    "answer_error",
                    {
                        "question": question,
                        "message": "Модели недоступны. Ответ не сформирован.",
                        "historical": historical,
                    },
                    qid,
                )
            elif note or image:
                self.publish_answer(
                    qid,
                    question,
                    local,
                    sources,
                    historical,
                    "local",
                    2,
                    started,
                    note + (" Изображение не проверено vision-моделью." if image else ""),
                )
        except asyncio.CancelledError:
            self.emit(
                "answer_cancelled",
                {"question": question, "message": "Обработка уступила место следующему вопросу"},
                qid,
            )
            raise
        except Exception:
            if local is None:
                self.emit(
                    "answer_error",
                    {
                        "question": question,
                        "message": "Не удалось сформировать ответ",
                        "historical": historical,
                    },
                    qid,
                )
            else:
                self.emit(
                    "status",
                    {"message": "Не удалось дополнить ответ; ранее полученный ответ сохранён"},
                )
        finally:
            if search_task and not search_task.done():
                search_task.cancel()
                await asyncio.gather(search_task, return_exceptions=True)

    def publish_answer(
        self,
        qid: str,
        question: str,
        answer: Answer,
        sources: list[dict],
        historical: bool,
        provider: str,
        version: int,
        started: float,
        note: str = "",
        *,
        has_image: bool = False,
    ) -> None:
        allowed = {s["id"]: s for s in sources}
        cited = [allowed[s] for s in dict.fromkeys(answer.source_ids) if s in allowed]
        invalid = any(s not in allowed for s in answer.source_ids)
        labels = {
            "material": "По материалам",
            "lecture": "По лекции",
            "web": "По интернет-источнику",
        }
        basis = list(dict.fromkeys(labels[s["kind"]] for s in cited)) or [
            "Без подтверждения источником"
        ]
        payload = {
            **answer.model_dump(),
            "source_ids": [s["id"] for s in cited],
            "sources": cited,
            "question": question,
            "historical": historical,
            "provider": provider,
            "version": version,
            "basis": basis,
            "latency_ms": round((time.monotonic() - started) * 1000),
            "end_to_answer_ms": round((time.time() - self.question_ends[qid]) * 1000)
            if qid in self.question_ends
            else None,
        }
        payload["limitation"] = " ".join(
            filter(
                None,
                [
                    answer.limitation,
                    note,
                    "Некорректная ссылка модели удалена; ответ требует проверки."
                    if invalid
                    else "",
                ],
            )
        )
        if has_image:
            payload["image"] = True
        self.emit("answer", payload, qid)

    async def prepare_loop(self) -> None:
        while not self.closed:
            await asyncio.sleep(self.settings.prepare_interval)
            if self.closed:
                return
            if time.time() - self.started >= 10800:
                # Keep the session reconnectable through long network outages, with a 3h cap.
                await self.finish(from_timer=True)
                return
            if self.chat:
                self.chat.check_listener()
                continue
            busy = any(
                t is not None and not t.done() for t in (self.answer_task, self.preparation_task)
            )
            if self.last_content != self.last_prepared and not busy:
                self.preparation_task = asyncio.create_task(self.prepare())

    async def prepare(self) -> None:
        revision = self.last_content
        try:
            async with self.local_lock:
                result = await self.models.local(
                    "Обнови краткий конспект и предложи до трёх вероятных следующих содержательных вопросов преподавателя. Не повторяй уже разобранные вопросы.",
                    self.context(),
                    Preparation,
                    500,
                )
            self.topic, self.summary = result.topic, result.summary
            prepared = []
            for question in result.questions:
                sources = await asyncio.to_thread(self.materials.search, self.course, question)
                async with self.local_lock:
                    answer = await self.models.local(
                        ANSWER_TASK,
                        {
                            "question": question,
                            "sources": source_context(sources),
                            "context": self.context(),
                        },
                        Answer,
                        450,
                    )
                prepared.append({"question": question, "answer": answer.model_dump()})
            self.prepared = prepared
            self.last_prepared = revision
            self.store.execute("UPDATE sessions SET summary=? WHERE id=?", (self.summary, self.id))
            self.emit(
                "preparation", {"topic": self.topic, "summary": self.summary, "questions": prepared}
            )
        except asyncio.CancelledError:
            raise
        except Exception:
            self.emit("status", {"message": "Предварительная подготовка временно недоступна"})

    def stop_now(self) -> None:
        if self.closed:
            return
        self.closed = True
        if self.meeting_task:
            self.meeting_task.cancel()
        if self.chat:
            self.chat.close()
            self.summary = self.summary or "Лекция завершена. Сохранены транскрипт и ответы."
        self.store.execute(
            "UPDATE sessions SET ended=?,summary=? WHERE id=?", (time.time(), self.summary, self.id)
        )
        self.emit(
            "ended", {"summary": self.summary, "summarizing": not self.chat}, f"{self.id}-ended"
        )

    async def finish(self, from_timer: bool = False) -> None:
        if getattr(self, "cleanup_started", False):
            await self.cleanup_done.wait()
            return
        self.cleanup_started = True
        try:
            await self._finish(from_timer)
        finally:
            self.cleanup_done.set()

    async def _finish(self, from_timer: bool) -> None:
        self.stop_now()
        if self.meeting_task:
            await asyncio.gather(self.meeting_task, return_exceptions=True)
        if self.stt:
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(2):
                    await self.stt.close()
        tasks = [self.analysis_task, self.answer_task, self.preparation_task]
        if not from_timer:
            tasks.append(self.timer)
        for task in tasks:
            if task and not task.done():
                task.cancel()
        await asyncio.gather(*(t for t in tasks if t), return_exceptions=True)
        if self.prefetch_task:
            await asyncio.gather(self.prefetch_task, return_exceptions=True)
        if self.chat:
            return
        try:
            async with self.local_lock:
                result = await self.models.local(
                    "Составь итоговый краткий конспект лекции. questions оставь пустым.",
                    self.context(),
                    Preparation,
                    600,
                )
            self.summary = result.summary
        except Exception:
            self.summary = self.summary or "Автоконспект недоступен. Сохранены транскрипт и ответы."
        self.store.execute(
            "UPDATE sessions SET ended=COALESCE(ended,?),summary=? WHERE id=?",
            (time.time(), self.summary, self.id),
        )
        self.emit("ended", {"summary": self.summary, "summarizing": False}, f"{self.id}-ended")
