"""Loopback-only tab capture for the active lecture."""

import asyncio
import hashlib
import re
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse

from .engine import Lecture
from .slides import Matcher
from .stt import CodexStream


def local(request: Request | WebSocket):
    host = request.headers.get("host", "")
    return (
        request.client
        and request.client.host == "127.0.0.1"
        and re.fullmatch(r"127\.0\.0\.1:\d+", host)
        and not any(k.startswith(("forwarded", "x-forwarded", "cf-")) for k in request.headers)
    )


def publish(lecture: Lecture, hit: tuple[str, int] | None):
    state: dict = {"active": True}
    lecture.slide_sources = []
    if hit:
        did, page = hit
        rows = lecture.store.rows(
            """SELECT c.id,c.document_id,c.page,c.text,c.image,d.name FROM chunks c
            JOIN documents d ON d.id=c.document_id JOIN library_files l ON l.document_id=d.id
            WHERE c.document_id=? AND l.active=1 AND d.status='ready' AND c.page=? LIMIT 3""",
            (did, page),
        )
        if rows:
            root = lecture.store.root / "slides" / did
            paths = sorted(root.glob("*.jpg"), key=lambda p: int(p.stem))
            images = {hashlib.sha256(f"{did}:{p.stem}".encode()).hexdigest()[:32]: p for p in paths}
            if page <= len(images):
                lecture.slide_images = images
                state.update(title=Path(rows[0]["name"]).stem, page=page, images=list(images))
                lecture.slide_sources = lecture.materials._sources(rows)
                for source in lecture.slide_sources:
                    source["location"] = "На экране · " + source["location"]
    lecture.emit("capture", state, lecture.id + "-capture")


def install(app: FastAPI, lectures: dict[str, Lecture]):
    matcher: Matcher | None = None
    busy = False

    @app.get("/capture", include_in_schema=False)
    async def page(request: Request):
        if not local(request):
            raise HTTPException(403)
        return FileResponse(
            Path(__file__).with_name("capture.html"),
            headers={
                "X-Frame-Options": "DENY",
                "Cache-Control": "no-store",
                "Referrer-Policy": "no-referrer",
            },
        )

    @app.get("/capture/status", include_in_schema=False)
    async def status(request: Request):
        if not local(request):
            raise HTTPException(403)
        return next(
            (
                {"id": s.id, "url": s.telemost_url, "busy": busy}
                for s in lectures.values()
                if not s.closed
            ),
            {},
        )

    @app.websocket("/capture/{sid}")
    async def stream(ws: WebSocket, sid: str):
        nonlocal busy, matcher
        lecture = lectures.get(sid)
        if (
            not local(ws)
            or ws.headers.get("origin") != "http://" + ws.headers["host"]
            or not lecture
            or lecture.closed
            or busy
        ):
            await ws.close(4403)
            return
        await ws.accept()
        if busy:
            await ws.close(4409)
            return
        busy = True
        task: asyncio.Task | None = None
        current = None
        misses = 0
        slides_available = (lecture.store.root / "slides" / "features.npz").is_file()

        async def frame(raw):
            nonlocal matcher, current, misses
            if matcher is None:
                matcher = await asyncio.to_thread(Matcher, lecture.store.root / "slides")
            hit = await asyncio.to_thread(matcher.match, raw)
            misses = 0 if hit else misses + 1
            if hit != current and (hit or misses >= 3) and not lecture.closed:
                publish(lecture, hit)
                current = hit
                await ws.send_json(
                    {
                        "slide": lecture.slide_sources[0]["title"] + " · " + str(hit[1])
                        if hit and lecture.slide_sources
                        else ""
                    }
                )

        try:
            await lecture.start_stt()
            started = False
            while not lecture.closed:
                packet = await asyncio.wait_for(ws.receive_bytes(), 5)
                if lecture.closed:
                    break
                if packet[:1] == b"A" and 2 <= len(packet) - 1 <= 32000 and len(packet) % 2:
                    async with lecture.audio_lock:
                        if lecture.stt is None or lecture.closed:
                            break
                        if not started and isinstance(lecture.stt, CodexStream):
                            lecture.stt.flush()
                        await lecture.stt.send(
                            packet[1:], int((time.time() - lecture.started) * 1000)
                        )
                        lecture.last_audio_at = time.monotonic()
                        lecture.tab_active = True
                    if not started:
                        started = True
                        publish(lecture, None)
                        await ws.send_json({"audio": True})
                elif packet[:1] == b"V" and len(packet) < 1000000:
                    if not started or not packet.startswith(b"V\xff\xd8"):
                        continue
                    lecture.tab_frame = (time.monotonic(), packet[1:])
                    if not slides_available:
                        if started:
                            await ws.send_json({"slide": "Нет индекса слайдов"})
                        continue
                    if task and not task.done():
                        continue
                    if task:
                        await task
                    task = asyncio.create_task(frame(packet[1:]))
                else:
                    break
        except (WebSocketDisconnect, TimeoutError):
            pass
        finally:
            busy = False
            if isinstance(lecture.stt, CodexStream) and not lecture.closed:
                lecture.stt.flush()
            lecture.tab_active = False
            lecture.tab_frame = None
            lecture.slide_sources = []
            lecture.slide_images = {}
            if task:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            if not lecture.closed:
                lecture.emit("capture", {"active": False}, lecture.id + "-capture")
            if ws.client_state.name == "CONNECTED":
                await ws.close()
