import asyncio
import contextlib
import hmac
import json
import re
import shutil
import struct
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import (
    Depends,
    FastAPI,
    File,
    Header,
    HTTPException,
    Request,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import FileResponse, Response

from .capture import install
from .chat import chat_routes
from .config import Settings
from .discovery import DiscoveryProtocol, discovery_payload
from .engine import Lecture
from .index_worker import index_document
from .library import Library
from .llm import Models
from .materials import SUPPORTED, Materials
from .schemas import CourseInput, QuestionInput, SessionInput
from .search import WebSearch
from .store import Store, new_id
from .stt import CodexStream, TurboStream, clean_transcript, turbo_model
from .telemost import connect


def create_app(
    settings: Settings | None = None, models: Models | None = None, *, live_chat: bool = False
) -> FastAPI:
    config = settings or Settings()  # type: ignore[call-arg]
    store = Store(config.data_dir)
    model_client = models or Models(config)
    materials = Materials(config, store)
    search = WebSearch(config.searxng_url)
    lectures: dict[str, Lecture] = {}
    jobs: set[asyncio.Task] = set()
    index_slots = asyncio.Semaphore(1)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if live_chat and config.chat_whisper:
            await asyncio.to_thread(turbo_model, config.stt_model)
        discovery = None
        if config.lan_enabled:
            discovery, _ = await asyncio.get_running_loop().create_datagram_endpoint(
                DiscoveryProtocol, local_addr=("0.0.0.0", 8001), allow_broadcast=True
            )
        library = Library(config, store, index_slots)
        library.root.mkdir(parents=True, exist_ok=True)
        watcher = asyncio.create_task(library.watch())
        try:
            yield
        finally:
            watcher.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await watcher
        if discovery:
            discovery.close()
        await asyncio.gather(*(s.finish() for s in lectures.values()), return_exceptions=True)
        await asyncio.gather(*jobs, return_exceptions=True)
        await model_client.close()
        store.close()

    app = FastAPI(title="SmartStudent", version="0.2.0", lifespan=lifespan)
    install(app, lectures)
    app.state.store, app.state.lectures = store, lectures
    app.state.models, app.state.materials = model_client, materials

    @app.get("/discovery")
    async def discover():
        if not config.lan_enabled:
            raise HTTPException(404)
        return discovery_payload()

    def valid_token(authorization: str | None) -> bool:
        expected = "Bearer " + config.app_token.get_secret_value()
        return hmac.compare_digest((authorization or "").encode(), expected.encode())

    def auth(authorization: Annotated[str | None, Header()] = None) -> None:
        if not valid_token(authorization):
            raise HTTPException(401, "Требуется токен приложения")

    if live_chat:
        app.include_router(chat_routes(lectures), dependencies=[Depends(auth)])

    def course_exists(cid: str) -> None:
        if store.one("SELECT id FROM courses WHERE id=?", (cid,)) is None:
            raise HTTPException(404, "Курс не найден")

    def playback_events(sid: str, after: int) -> list[dict]:
        result = []
        for event in store.events(sid, after):
            if event["type"] == "transcript":
                payload = event["payload"]
                payload["text"] = clean_transcript(payload.get("text", ""))
                if not payload["text"]:
                    continue
            result.append(event)
        return result

    def session_exists(sid: str) -> dict:
        session = store.one("SELECT * FROM sessions WHERE id=?", (sid,))
        if not session:
            raise HTTPException(404, "Лекция не найдена")
        return session

    @app.get("/health", dependencies=[Depends(auth)])
    async def health():
        return {
            "status": "ok",
            "version": "0.2.0",
            "cloud": "Чат Codex" if live_chat else model_client.cloud_status,
            "live_chat": live_chat,
            "chat_whisper": live_chat and config.chat_whisper,
            "search": bool(config.searxng_url),
            "index_warning": materials.embedding_warning,
        }

    @app.get("/courses", dependencies=[Depends(auth)])
    async def courses():
        return store.rows("SELECT * FROM courses ORDER BY name")

    @app.post("/courses", dependencies=[Depends(auth)], status_code=201)
    async def create_course(body: CourseInput):
        cid = new_id()
        store.execute("INSERT INTO courses VALUES(?,?)", (cid, body.name.strip()))
        return {"id": cid, "name": body.name.strip()}

    @app.delete("/courses/{cid}", dependencies=[Depends(auth)])
    async def delete_course(cid: str):
        course_exists(cid)
        if any(
            s.course == cid and s.closed and not s.cleanup_done.is_set() for s in lectures.values()
        ):
            raise HTTPException(409, "Сохраняется конспект; попробуйте через несколько секунд")
        if any(s.course == cid and not s.closed for s in lectures.values()):
            raise HTTPException(409, "Сначала завершите лекцию")
        docs = store.rows("SELECT id,status FROM documents WHERE course_id=?", (cid,))
        if any(d["status"] == "processing" for d in docs):
            raise HTTPException(409, "Дождитесь индексации")
        store.execute("DELETE FROM courses WHERE id=?", (cid,))
        for sid in [sid for sid, lecture in lectures.items() if lecture.course == cid]:
            lectures.pop(sid)
        for doc in docs:
            folder = config.data_dir / "documents" / doc["id"]
            if folder.exists():
                shutil.rmtree(folder)
        return {"deleted": True}

    @app.get("/courses/{cid}/documents", dependencies=[Depends(auth)])
    async def documents(cid: str):
        course_exists(cid)
        return store.rows("SELECT * FROM documents WHERE course_id=? ORDER BY created", (cid,))

    @app.post("/courses/{cid}/documents", dependencies=[Depends(auth)], status_code=202)
    async def upload(cid: str, file: UploadFile = File()):
        course_exists(cid)
        name = Path((file.filename or "file").replace("\\", "/")).name[:200]
        suffix = Path(name).suffix.lower()
        if suffix not in SUPPORTED:
            raise HTTPException(415, "Поддерживаются PDF, PPTX, DOCX, TXT, JPG, PNG")
        did = new_id()
        folder = config.data_dir / "documents" / did
        folder.mkdir(parents=True)
        path = folder / ("original" + suffix)
        size = 0
        try:
            with path.open("wb") as destination:
                while chunk := await file.read(1024 * 1024):
                    size += len(chunk)
                    if size > config.max_upload_bytes:
                        raise HTTPException(413, "Файл больше 40 МБ")
                    destination.write(chunk)
            if not size:
                raise HTTPException(400, "Пустой файл")
        except BaseException:
            shutil.rmtree(folder)
            raise
        finally:
            await file.close()
        store.execute(
            "INSERT INTO documents VALUES(?,?,?,?,?,?)",
            (did, cid, name, "processing", "", time.time()),
        )

        async def index():
            async with index_slots:
                await index_document(config, store, did, path)

        job = asyncio.create_task(index())
        jobs.add(job)
        job.add_done_callback(jobs.discard)
        return {"id": did, "name": name, "status": "processing"}

    @app.get("/documents/{did}/file", dependencies=[Depends(auth)])
    async def document_file(did: str):
        document = store.one("SELECT * FROM documents WHERE id=?", (did,))
        if not document:
            raise HTTPException(404, "Файл не найден")
        path = (
            config.data_dir
            / "documents"
            / document["id"]
            / ("original" + Path(document["name"]).suffix.lower())
        )
        return FileResponse(path, filename=document["name"])

    @app.delete("/documents/{did}", dependencies=[Depends(auth)])
    async def delete_document(did: str):
        document = store.one("SELECT * FROM documents WHERE id=?", (did,))
        if not document:
            raise HTTPException(404, "Файл не найден")
        if document["status"] == "processing" or any(
            s.course == document["course_id"] and not s.closed for s in lectures.values()
        ):
            raise HTTPException(409, "Дождитесь индексации и завершите лекцию")
        store.execute("DELETE FROM documents WHERE id=?", (did,))
        folder = config.data_dir / "documents" / document["id"]
        if folder.exists():
            shutil.rmtree(folder)
        return {"deleted": True}

    def desktop_course() -> str:
        if config.active_course_id:
            return config.active_course_id
        recent = store.one("SELECT course_id FROM sessions ORDER BY started DESC LIMIT 1")
        if recent:
            return recent["course_id"]
        choices = store.rows("SELECT id FROM courses ORDER BY name LIMIT 2")
        if len(choices) == 1:
            return choices[0]["id"]
        default = store.one("SELECT id FROM courses WHERE name='Лекции' LIMIT 1")
        if default:
            return default["id"]
        cid = new_id()
        store.execute("INSERT INTO courses VALUES(?,?)", (cid, "Лекции"))
        return cid

    @app.post("/sessions", dependencies=[Depends(auth)], status_code=201)
    async def create_session(body: SessionInput):
        if any(not s.closed for s in lectures.values()):
            raise HTTPException(409, "Личная версия поддерживает одну активную лекцию")
        course_id = body.course_id if body.course_id is not None else desktop_course()
        course_exists(course_id)
        for old in [
            sid
            for sid, lecture in lectures.items()
            if lecture.closed and lecture.cleanup_done.is_set()
        ]:
            lectures.pop(old)
        sid, started = new_id(), time.time()
        store.execute(
            "INSERT INTO sessions(id,course_id,title,started) VALUES(?,?,?,?)",
            (sid, course_id, body.title, started),
        )
        session = session_exists(sid)
        lectures[sid] = Lecture(
            session, config, store, model_client, materials, search, live_chat=live_chat
        )
        if not live_chat:
            job = asyncio.create_task(model_client.refresh())
            jobs.add(job)
            job.add_done_callback(jobs.discard)
        return session

    @app.get("/sessions", dependencies=[Depends(auth)])
    async def sessions(course_id: str | None = None, active: bool = False):
        if active:
            return [
                {"id": item.id, "ended": None}
                for item in lectures.values()
                if not item.closed and (not course_id or course_id == item.course)
            ]
        if course_id:
            return store.rows(
                "SELECT * FROM sessions WHERE course_id=? ORDER BY started DESC", (course_id,)
            )
        return store.rows("SELECT * FROM sessions ORDER BY started DESC")

    @app.get("/sessions/{sid}", dependencies=[Depends(auth)])
    async def session_detail(sid: str, after: int = 0):
        return {**session_exists(sid), "events": playback_events(sid, after)}

    @app.get("/sessions/{sid}/images/{qid}", dependencies=[Depends(auth)])
    async def answer_image(sid: str, qid: str):
        image = store.one(
            "SELECT jpeg FROM answer_images WHERE session_id=? AND question_id=?", (sid, qid)
        )
        if not image and sid in lectures and not lectures[sid].closed:
            slide = lectures[sid].slide_images.get(qid)
            if slide:
                return FileResponse(
                    slide, media_type="image/jpeg", headers={"Cache-Control": "no-store"}
                )
        if not image:
            raise HTTPException(404, "Иллюстрация не найдена")
        return Response(
            image["jpeg"], media_type="image/jpeg", headers={"Cache-Control": "no-store"}
        )

    @app.post("/sessions/{sid}/stop", dependencies=[Depends(auth)])
    async def stop(sid: str):
        session_exists(sid)
        if sid in lectures and not lectures[sid].closed:
            lecture = lectures[sid]
            if lecture.chat and isinstance(lecture.stt, CodexStream):
                if isinstance(lecture.stt, TurboStream):
                    try:
                        await asyncio.wait_for(lecture.stt.drain(), timeout=4.5)
                    except (RuntimeError, TimeoutError):
                        lecture.emit("gap", {"text": "Не успели распознать конец записи"})
                else:
                    lecture.stt.flush()
                await lecture.stt.close()
                # The Android stop request has a six-second deadline.
                if lecture.chat.online:
                    try:
                        await asyncio.wait_for(lecture.chat.audio_done.wait(), timeout=4.5)
                    except TimeoutError:
                        lecture.emit("gap", {"text": "Не успели распознать конец записи"})
            lecture.stop_now()
            task = asyncio.create_task(lectures[sid].finish())
            jobs.add(task)
            task.add_done_callback(jobs.discard)
        return session_exists(sid)

    @app.delete("/sessions/{sid}", dependencies=[Depends(auth)])
    async def delete_session(sid: str):
        session_exists(sid)
        if sid in lectures and lectures[sid].closed and not lectures[sid].cleanup_done.is_set():
            raise HTTPException(409, "Сохраняется конспект; попробуйте через несколько секунд")
        if sid in lectures and not lectures[sid].closed:
            raise HTTPException(409, "Сначала завершите лекцию")
        lectures.pop(sid, None)
        store.execute("DELETE FROM sessions WHERE id=?", (sid,))
        return {"deleted": True}

    @app.post("/sessions/{sid}/question", dependencies=[Depends(auth)], status_code=202)
    async def question(sid: str, body: QuestionInput, request: Request):
        session_exists(sid)
        if sid not in lectures or lectures[sid].closed:
            raise HTTPException(409, "Лекция завершена")
        if body.telemost:
            lecture = lectures[sid]
            meeting = lecture.meeting_task
            if body.remote and body.text == "stop":
                if meeting and not meeting.done():
                    meeting.cancel()
                    await asyncio.gather(meeting, return_exceptions=True)
                elif lecture.tab_active:
                    raise HTTPException(409, "Ручной захват отключается на ПК")
                lecture.telemost_url = ""
                lecture.emit("capture", {"active": False}, sid + "-capture")
                return {"accepted": True}
            if meeting and not meeting.done():
                raise HTTPException(409, "Подключение уже запущено")
            match = re.fullmatch(
                r"https://(?:telemost\.(?:360\.)?yandex\.(?:ru|com)/j/[0-9]{6,32}/?"
                r"|salutejazz\.ru/calls/[a-zA-Z0-9_-]{4,64}/?(?:\?psw=[a-zA-Z0-9_+=%-]{1,256})?)",
                body.text,
            )
            if not match:
                raise HTTPException(422, "Нужна ссылка Телемоста или SaluteJazz")
            if lecture.tab_active:
                raise HTTPException(409, "Сначала отключите вкладку")
            if body.remote or body.text.startswith("https://salutejazz.ru/"):
                port = request.scope["server"][1]
                lecture.telemost_url = ""
                lecture.meeting_task = asyncio.create_task(
                    connect(lecture, body.text, f"http://127.0.0.1:{port}")
                )
            else:
                lecture.telemost_url = body.text
            lecture.emit("capture", {"pending": True}, sid + "-capture")
            return {"accepted": True}
        await lectures[sid].question(body.text, manual=True)
        return {"accepted": True}

    @app.post("/sessions/{sid}/answer-now", dependencies=[Depends(auth)], status_code=202)
    async def answer_now(sid: str):
        session_exists(sid)
        if sid not in lectures or lectures[sid].closed:
            raise HTTPException(409, "Лекция завершена")
        try:
            accepted = await lectures[sid].answer_now()
        except (RuntimeError, TimeoutError) as exc:
            raise HTTPException(
                503, "Не удалось вовремя распознать речь. Повторите запрос."
            ) from exc
        if not accepted:
            raise HTTPException(409, "Пока нет распознанной речи")
        return {"accepted": True}

    @app.websocket("/sessions/{sid}/stream")
    async def stream(ws: WebSocket, sid: str):
        if not valid_token(ws.headers.get("authorization")):
            await ws.close(code=4401)
            return
        lecture = lectures.get(sid)
        if not lecture or lecture.closed:
            await ws.close(code=4404)
            return
        # One phone owns the capture stream. Reject simultaneous clients instead of mixing audio.
        if lecture.listeners:
            await ws.close(code=4409)
            return
        await ws.accept()
        queue: asyncio.Queue = asyncio.Queue(maxsize=300)
        lecture.listeners.add(queue)
        sender: asyncio.Task | None = None
        compact = ws.query_params.get("view") == "compact"

        async def send_event(event: dict) -> None:
            if compact and event["type"] == "answer":
                fields = (
                    "question",
                    "short",
                    "explanation",
                    "example",
                    "limitation",
                    "historical",
                    "image",
                )
                payload = event["payload"]
                event = {**event, "payload": {k: payload[k] for k in fields if k in payload}}
            await ws.send_json(event)

        try:
            try:
                after = max(0, int(ws.query_params.get("after", "0")))
            except ValueError:
                await ws.close(4400)
                return
            for event in playback_events(sid, after):
                await send_event(event)
            await ws.send_json(
                {"type": "status", "payload": {"message": "Подключение распознавания…"}}
            )
            await lecture.start_stt()
            await ws.send_json({"type": "ready", "payload": {"last_seq": lecture.last_seq}})
            if lecture.chat:
                lecture.chat.check_listener(force=True)

            async def send_events():
                while True:
                    await send_event(await queue.get())

            sender = asyncio.create_task(send_events())
            while not lecture.closed:
                packet = await ws.receive()
                if packet["type"] == "websocket.disconnect":
                    break
                raw = packet.get("bytes")
                if raw is not None:
                    if len(raw) < 18 or len(raw) > 32016:
                        raise ValueError("Invalid packet size")
                    seq, timestamp_ms = struct.unpack("<QQ", raw[:16])
                    ack = await lecture.audio(seq, timestamp_ms, raw[16:])
                    await ws.send_json({"type": "ack", "payload": {"seq": ack}})
                else:
                    message = json.loads(packet.get("text") or "{}")
                    if message.get("type") == "ping":
                        await ws.send_json({"type": "pong"})
        except WebSocketDisconnect:
            pass
        except Exception:
            with contextlib.suppress(Exception):
                await ws.send_json(
                    {
                        "type": "status",
                        "payload": {"message": "Аудиосоединение недоступно; повторное подключение"},
                    }
                )
                await ws.close(code=1011)
        finally:
            lecture.listeners.discard(queue)
            if sender:
                sender.cancel()
                await asyncio.gather(sender, return_exceptions=True)

    return app
