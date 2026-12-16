from io import BytesIO
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
from smartstudent.app import create_app
from smartstudent.slides import Matcher, build


def test_capture_requires_local_origin_and_switches_audio(settings):
    app = create_app(settings, AsyncMock(), live_chat=True)
    origin = "http://127.0.0.1:8000"
    with TestClient(
        app,
        base_url=origin,
        client=("127.0.0.1", 4321),
        headers={"Authorization": "Bearer " + "t" * 40},
    ) as c:
        assert c.get("/capture").status_code == 200
        assert c.get("/capture/status", headers={"Host": "external.example"}).status_code == 403
        assert c.get("/capture/status", headers={"X-Forwarded-For": "127.0.0.1"}).status_code == 403
        sid = c.post("/sessions", json={}).json()["id"]
        lecture = app.state.lectures[sid]
        url = "https://telemost.yandex.ru/j/123456789"
        path = f"/sessions/{sid}/question"
        assert c.post(path, json={"text": url + "?x", "telemost": True}).status_code == 422
        assert c.post(path, json={"text": url, "telemost": True}).status_code == 202
        assert c.get("/capture/status").json()["url"] == url
        assert url not in c.get("/sessions/" + sid).text
        lecture.start_stt = AsyncMock()
        lecture.stt = AsyncMock()
        with c.websocket_connect(
            "ws://127.0.0.1:8000/capture/" + sid, headers={"origin": origin}
        ) as ws:
            ws.send_bytes(b"A12")
            assert ws.receive_json()["audio"]
            c.portal.call(lecture.audio, 0, 0, b"34")
            assert lecture.stt.send.await_count == 1
            assert lecture.stt.send.await_args.args[0] == b"12"
            # A slide absent from the library must still reach the reader as seen at tap time.
            first = BytesIO()
            Image.new("RGB", (480, 320), "white").save(first, "JPEG")
            ws.send_bytes(b"V" + first.getvalue())
            assert "slide" in ws.receive_json()
            c.portal.call(
                lecture.segment,
                {"id": "q", "text": "Где минимум?", "start": 0, "end": 1, "final": True},
            )
            c.post(f"/sessions/{sid}/answer-now").raise_for_status()
            second = BytesIO()
            Image.new("RGB", (480, 320), "blue").save(second, "JPEG")
            ws.send_bytes(b"V" + second.getvalue())
            ws.receive_json()
            item = c.get("/chat/next?wait=0").json()
            assert item["kind"] == "urgent" and item["has_frame"]
            path = f"/chat/{item['id']}/frame"
            assert c.get(path).content == first.getvalue()
            assert c.get(path, headers={"X-Forwarded-For": "127.0.0.1"}).status_code == 403
            c.post(
                f"/chat/{item['id']}/reply", json={"answer": {"short": "x = 0"}}
            ).raise_for_status()
            assert c.get(path).status_code == 409
            ws.send_bytes(b"stop")
            assert ws.receive()["type"] == "websocket.close"
        c.portal.call(lecture.audio, 1, 0, b"56")
        lecture.stt.send.assert_awaited_with(b"56", 0)


def test_slide_in_letterboxed_tab(tmp_path):
    deck = tmp_path / "demo"
    deck.mkdir()
    src = Image.new("RGB", (800, 600), "white")
    draw = ImageDraw.Draw(src)
    draw.rectangle((50, 40, 740, 95), fill="navy")
    draw.ellipse((190, 180, 450, 450), fill="green")
    src.save(deck / "1.jpg")
    src.transpose(Image.Transpose.FLIP_TOP_BOTTOM).save(deck / "2.jpg")
    build(tmp_path)
    matcher = Matcher(tmp_path)
    tab = Image.new("RGB", (1080, 660), "#212121")
    buf = BytesIO()
    tab.save(buf, format="JPEG")
    assert matcher.match(buf.getvalue()) is None
    tab.paste(src.resize((640, 480)), (120, 80))
    buf = BytesIO()
    tab.save(buf, format="JPEG")
    assert matcher.match(buf.getvalue()) == ("demo", 1)


@pytest.mark.parametrize(
    "meeting_url",
    [
        "https://telemost.360.yandex.ru/j/123456789",
        "https://salutejazz.ru/calls/abc123?psw=Test_ABC-123",
    ],
)
def test_phone_controls_private_guest(settings, monkeypatch, meeting_url):
    import asyncio

    from smartstudent import telemost

    async def simulated(url, sid, base, notify, jazz_interface):
        assert url == meeting_url
        notify("Жду допуска организатора")
        await asyncio.Event().wait()

    monkeypatch.setattr(telemost, "run_browser", simulated)
    app = create_app(settings, AsyncMock(), live_chat=True)
    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        client=("127.0.0.1", 1234),
        headers={"Authorization": "Bearer " + "t" * 40},
    ) as c:
        sid = c.post("/sessions", json={}).json()["id"]
        path = f"/sessions/{sid}/question"
        body = {
            "telemost": True,
            "remote": True,
            "text": meeting_url,
        }
        assert c.post(path, json={**body, "text": body["text"] + "@example.org"}).status_code == 422
        assert c.post(path, json=body).status_code == 202
        assert c.post(path, json=body).status_code == 409
        assert c.get("/capture/status").json()["url"] == ""
        detail = c.get("/sessions/" + sid)
        assert body["text"] not in detail.text
        assert detail.json()["events"][-1]["payload"]["message"] == "Жду допуска организатора"
        assert c.post(path, json={**body, "text": "stop"}).status_code == 202
        assert app.state.lectures[sid].meeting_task.done()
        assert c.post(path, json=body).status_code == 202
        c.post("/sessions/" + sid + "/stop")
        c.portal.call(app.state.lectures[sid].cleanup_done.wait)
        assert app.state.lectures[sid].meeting_task.done()


@pytest.mark.parametrize(
    "dest",
    ["other.ru:443", "notsalutejazz.ru:443", "salutejazz.ru:80", "salutejazz.ru.evil.test:443"],
)
async def test_jazz_proxy_rejects_unrelated_targets(dest, monkeypatch):
    import asyncio
    from unittest.mock import Mock

    from smartstudent.jazz_proxy import client

    lookup = AsyncMock()
    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", lookup)
    reader = asyncio.StreamReader()
    reader.feed_data(f"CONNECT {dest} HTTP/1.1\r\n\r\n".encode())
    writer = Mock()
    await client(reader, writer, 1, "127.0.0.1")
    lookup.assert_not_called()
    writer.close.assert_called_once()
    writer.write.assert_not_called()


async def test_jazz_guest_recognizes_end_button():
    import asyncio
    import os
    from pathlib import Path
    from shutil import which

    from smartstudent.telemost import enter_jazz

    playwright = pytest.importorskip("playwright.async_api")
    if not which("google-chrome") and not any(
        (Path(os.environ.get(key, "")) / "Google/Chrome/Application/chrome.exe").exists()
        for key in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")
    ):
        pytest.skip("Chrome unavailable")
    async with playwright.async_playwright() as pw:
        browser = await pw.chromium.launch(channel="chrome")
        try:
            page = await browser.new_page()
            url = "https://salutejazz.ru/calls/abc123"
            await page.route(
                "**/*",
                lambda route: route.fulfill(
                    content_type="text/html",
                    body="""
                <input data-testid="name">
                <button data-testid="joinConf" onclick="this.dataset.testid='endButton'">Join</button>
            """,
                ),
            )
            await page.goto(url)
            assert await asyncio.wait_for(enter_jazz(page, url, lambda _: None), 5) == ""
            assert await page.get_by_test_id("name").input_value() == "SmartStudent"
        finally:
            await browser.close()
