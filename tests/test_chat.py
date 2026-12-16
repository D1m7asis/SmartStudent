import asyncio
import base64
import io
import json
import queue
import struct
import time
import wave
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from smartstudent import lecture_reader
from smartstudent.app import create_app
from smartstudent.engine import Lecture
from smartstudent.search import WebSearch

AUTH = {"Authorization": "Bearer " + "t" * 40}


@pytest.fixture
def chat(settings):
    models = AsyncMock()
    app = create_app(settings, models, live_chat=True)
    with TestClient(app, client=("127.0.0.1", 12345), headers=AUTH) as client:
        assert client.get("/chat/next").json() == {"state": "idle"}
        cid = client.post("/courses", json={"name": "Базы данных"}).json()["id"]
        sid = client.post("/sessions", json={"course_id": cid}).json()["id"]
        yield client, app.state.lectures[sid]
    models.local.assert_not_awaited()
    models.cloud.assert_not_awaited()
    models.refresh.assert_not_awaited()


def say(client, lecture, text, *, index=1, final=True):
    client.portal.call(
        lecture.segment,
        {
            "id": f"line-{index}",
            "start": index * 5,
            "end": index * 5 + 4,
            "text": text,
            "final": final,
        },
    )


def receive(client):
    return client.get("/chat/next?wait=0").json()


def test_replay_filters_legacy_outros_without_modifying_source(chat):
    client, lecture = chat
    say(client, lecture, "Продолжение следует...")
    say(client, lecture, "Ответ. Субтитры подогнал «Симон»", index=2)
    events = client.get(f"/sessions/{lecture.id}").json()["events"]
    assert [e["payload"]["text"] for e in events if e["type"] == "transcript"] == ["Ответ."]
    assert any(
        e["payload"].get("text") == "Продолжение следует..."
        for e in lecture.store.events(lecture.id)
    )


@pytest.fixture
def reader(tmp_path, monkeypatch):
    requests = []
    children = []

    def launch(*args, **kwargs):
        child = Mock()
        child.poll.return_value = None
        children.append(child)
        lines = queue.Queue()
        child.stdout = iter(lines.get, None)
        child.stdin.close.side_effect = lambda: lines.put(None)

        def send(data):
            request = json.loads(data)
            requests.append(request)
            method = request["method"]
            if "id" not in request:
                return
            params = request["params"]
            result = {}
            turn = str(uuid4())
            if method in ("thread/start", "thread/resume"):
                result = {"thread": {"id": params.get("threadId", str(uuid4()))}}
            if method == "turn/start":
                result = {"turn": {"id": turn}}
            lines.put(json.dumps({"id": request["id"], "result": result}))
            if method == "turn/start" and not child.block:
                common = {"threadId": params["threadId"], "turnId": turn}
                message = {
                    "type": "agentMessage",
                    "text": '{"transcript":"Речь","question":"Q","answer":{"short":"A"}}',
                }
                lines.put(
                    json.dumps({"method": "item/completed", "params": dict(common, item=message)})
                )
                lines.put(
                    json.dumps(
                        {
                            "method": "turn/completed",
                            "params": dict(common, turn={"id": turn, "status": "completed"}),
                        }
                    )
                )

        child.block = False
        child.stdin.write.side_effect = send
        return child

    monkeypatch.setattr(lecture_reader.subprocess, "Popen", launch)
    codex = lecture_reader.LectureCodex("cli", tmp_path)
    try:
        yield codex, requests, children
    finally:
        codex.close()


def test_reader_reuses_process_resumes_and_isolates_lectures(reader):
    codex, requests, children = reader
    session = uuid4().hex
    codex.connect(session)
    assert not (codex.threads / session).exists()
    thread = codex.thread
    codex.answer("slide", b"jpeg", lambda: True, {})
    turn = requests[-1]["params"]
    assert turn["serviceTier"] == "priority" and turn["effort"] == "low"
    assert turn["input"][1]["url"] == "data:image/jpeg;base64,anBlZw=="
    codex.connect(session)
    codex.answer("listen", b"", lambda: True, {}, audio_wav=b"RIFF")
    audio_turn = requests[-1]["params"]
    assert audio_turn["threadId"] == thread
    assert audio_turn["input"] == [
        {"type": "text", "text": "listen"},
        {"type": "audio", "url": "data:audio/wav;base64,UklGRg=="},
    ]
    assert len(children) == 1
    children[0].poll.return_value = 1
    codex.connect(session)
    assert requests[-1]["method"] == "thread/resume" and codex.thread == thread
    codex.connect(uuid4().hex)
    assert requests[-1]["method"] == "thread/start" and codex.thread != thread
    codex.connect(None)
    assert all(child.stdin.close.called for child in children)


def test_reader_enriches_speech_and_delivers_answer(chat, reader, capsys):
    client, lecture = chat
    lecture.store.execute(
        "INSERT INTO documents VALUES('d',?,'Ключи.pptx','processing','',0)", (lecture.course,)
    )
    lecture.store.add_chunks("d", [{"text": "Внешний ключ", "page": 7}])
    say(client, lecture, "Внешний ключ?")
    assert not receive(client)["materials"]
    task = client.get("/chat/next?wait=0&include_materials=true").json()
    assert task["materials"][0]["location"] == "Слайд 7"
    codex, requests, children = reader
    assert lecture_reader.process(client, codex, task, [])
    log = capsys.readouterr().out
    assert "prompt_bytes" in log and "turn_ms" in log and "Внешний ключ" not in log
    thread = codex.thread
    say(client, lecture, "А подробнее?", index=2)
    assert lecture_reader.process(client, codex, receive(client), [])
    assert len(children) == 1 and requests[-1]["params"]["threadId"] == thread
    assert receive(client)["state"] == "waiting"
    events = client.get(f"/sessions/{lecture.id}").json()["events"]
    assert any(e["type"] == "answer" and e["payload"]["short"] == "A" for e in events)


def test_reader_interrupts_speech_for_urgent_button(chat, reader, tmp_path):
    client, lecture = chat
    say(client, lecture, "Внешний ключ")
    task = receive(client)
    codex, requests, children = reader
    codex.connect(lecture.id)
    children[0].block = True
    client.post(f"/sessions/{lecture.id}/answer-now").raise_for_status()
    assert not lecture_reader.process(client, codex, task, [])
    assert requests[-1]["method"] == "turn/interrupt"
    assert (tmp_path / lecture.id).read_text() == codex.thread
    urgent = receive(client)
    assert urgent["kind"] == "urgent"
    children[0].block = False
    assert lecture_reader.process(client, codex, urgent, [])
    assert len(children) == 1 and not children[0].kill.called
    with pytest.raises(ValueError):
        lecture_reader.parse('{"answer":null}', "urgent")


def test_reader_can_search_other_subjects_but_respects_course_pin(chat):
    client, lecture = chat
    db = lecture.store
    db.execute("INSERT INTO courses VALUES('physics','Физика')")
    db.execute("INSERT INTO documents VALUES('book','physics','Механика.txt','processing','',0)")
    db.add_chunks("book", [{"page": 1, "text": "маятник"}])
    db.execute("INSERT INTO library_files VALUES('book','физика/механика.txt','checksum',1)")
    endpoint = "/chat/next?wait=0&include_materials=true"
    say(client, lecture, "Маятник")
    task = client.get(endpoint).json()
    assert task["materials"][0]["subject"] == "Физика"
    client.post(f"/chat/{task['id']}/reply", json={"answer": None}).raise_for_status()
    lecture.settings.active_course_id = lecture.course
    say(client, lecture, "Маятник", index=2)
    assert client.get(endpoint).json()["materials"] == []


def test_only_local_authenticated_reader_in_explicit_mode(settings, fake_models):
    with TestClient(create_app(settings, fake_models)) as client:
        assert client.get("/chat/next", headers=AUTH).status_code == 404
    with TestClient(create_app(settings, fake_models, live_chat=True)) as client:
        assert client.get("/chat/next").status_code == 401
        assert client.get("/chat/next", headers=AUTH).status_code == 403
    with TestClient(
        create_app(settings, fake_models, live_chat=True), client=("127.0.0.1", 80)
    ) as client:
        assert (
            client.get("/chat/next", headers={**AUTH, "X-Forwarded-For": "10.0.0.1"}).status_code
            == 403
        )


def test_urgent_revisits_skipped_narrative_and_partial_only_once(chat):
    client, lecture = chat
    now = f"/sessions/{lecture.id}/answer-now"
    assert client.post(now).status_code == 409
    say(client, lecture, "Старая тема")
    say(client, lecture, "Теперь поговорим о транзакциях.", index=10)
    previous = receive(client)
    assert client.post(f"/chat/{previous['id']}/reply", json={"answer": None}).is_success
    say(client, lecture, "Объясните атомарность", index=11, final=False)
    assert receive(client)["state"] == "waiting"
    assert client.post(now).status_code == client.post(now).status_code == 202
    item = receive(client)
    assert item["kind"] == "urgent"
    assert [line["id"] for line in item["speech"]] == ["line-10", "line-11"]
    assert not item["speech"][-1]["final"]
    path = f"/chat/{item['id']}/reply"
    assert client.post(path, json={"answer": None}).status_code == 422
    assert (
        client.post(path, json={"answer": {"short": "Да", "source_ids": ["fake"]}}).status_code
        == 422
    )
    reply = {
        "question": "Что такое атомарность?",
        "answer": {"short": "Всё или ничего."},
        "summary": "Свойства транзакций.",
    }
    assert client.post(path, json=reply).is_success
    assert client.post(path, json=reply).status_code == 409
    assert receive(client)["state"] == "waiting"
    response = client.get(f"/sessions/{lecture.id}").json()
    assert response["summary"] == reply["summary"]
    events = [event for event in response["events"] if event["type"] in ("question", "answer")]
    assert [event["id"] for event in events] == [item["id"], item["id"]]
    assert events[1]["payload"]["provider"] == "codex-chat"
    final = client.post(f"/sessions/{lecture.id}/stop").json()
    assert final["summary"] == reply["summary"]
    ended = client.get(f"/sessions/{lecture.id}").json()["events"][-1]
    assert ended["type"] == "ended"
    assert ended["payload"] == {"summary": reply["summary"], "summarizing": False}


def test_preempt_narrative_without_losing_typed_question(chat):
    client, lecture = chat
    say(client, lecture, "Назовите свойства транзакций")
    original = receive(client)
    url = f"/sessions/{lecture.id}"
    client.post(url + "/question", json={"text": "Дайте пример."}).raise_for_status()
    client.post(url + "/answer-now").raise_for_status()
    urgent = receive(client)
    assert urgent["kind"] == "urgent"
    assert receive(client)["id"] == urgent["id"]
    assert client.post(f"/chat/{original['id']}/reply", json={"answer": None}).status_code == 409
    client.post(
        f"/chat/{urgent['id']}/reply", json={"answer": {"short": "ACID"}}
    ).raise_for_status()
    manual = receive(client)
    assert manual["kind"] == "manual" and manual["question"] == "Дайте пример."
    assert client.post(url + "/stop").is_success
    assert client.post(url + "/answer-now").status_code == 409
    assert (
        client.post(f"/chat/{manual['id']}/reply", json={"answer": {"short": "Поздно"}}).status_code
        == 409
    )
    assert client.get(f"/chat/next?session={lecture.id}").json()["state"] == "ended"


def test_long_poll_is_woken_by_button_and_stop(chat):
    client, lecture = chat
    say(client, lecture, "Напомните определение")
    item = receive(client)
    client.post(f"/chat/{item['id']}/reply", json={"answer": None}).raise_for_status()
    with ThreadPoolExecutor(1) as pool:
        for action, expected in [("answer-now", "ready"), ("stop", "ended")]:
            pending = pool.submit(client.get, f"/chat/next?session={lecture.id}&wait=5")
            time.sleep(0.1)
            assert not pending.done()
            client.post(f"/sessions/{lecture.id}/{action}").raise_for_status()
            item = pending.result(1).json()
            assert item["state"] == expected
            if expected == "ready":
                client.post(
                    f"/chat/{item['id']}/reply", json={"answer": {"short": "Ответ"}}
                ).raise_for_status()


def test_urgent_refreshes_early_asr_guess_and_attaches_slide(chat):
    client, lecture = chat
    lecture.store.execute(
        "INSERT INTO documents VALUES('d',?,'Ключи.pptx','processing','',0)", (lecture.course,)
    )
    lecture.store.add_chunks("d", [{"text": "Внешний ключ", "page": 7}])
    say(client, lecture, "Чемпион", final=False)
    button = f"/sessions/{lecture.id}/answer-now"
    client.post(button).raise_for_status()
    initial = receive(client)
    assert not initial["materials"]
    say(client, lecture, "Чем первичный ключ отличается от внешнего?")
    client.post(button).raise_for_status()
    updated = receive(client)
    assert updated["id"] == initial["id"]
    assert updated["speech"][-1]["final"]
    assert updated["materials"][0]["location"] == "Слайд 7"
    client.post(
        f"/chat/{initial['id']}/reply",
        json={
            "answer": {
                "short": "Первичный ключ определяет строку.",
                "source_ids": [updated["materials"][0]["id"]],
            }
        },
    ).raise_for_status()
    assert receive(client)["state"] == "waiting"


def test_answer_reaches_websocket_with_course_source(chat, monkeypatch):
    client, lecture = chat

    async def start(self):
        pass

    monkeypatch.setattr(Lecture, "start_stt", start)
    for course, document, phrase in [
        (lecture.course, "a", "Уникальность строки"),
        ("other", "b", "Уникальность из чужого курса"),
    ]:
        if course == "other":
            lecture.store.execute("INSERT INTO courses VALUES('other','Другой курс')")
        lecture.store.execute(
            "INSERT INTO documents VALUES(?,?,'Лекция.pptx','processing','',0)", (document, course)
        )
        lecture.store.add_chunks(document, [{"text": phrase, "page": 4}])
    with client.websocket_connect(f"/sessions/{lecture.id}/stream", headers=AUTH) as ws:
        while ws.receive_json()["type"] != "ready":
            pass
        say(client, lecture, "Для чего нужен ключ?")
        item = receive(client)
        path = f"/chat/{item['id']}"
        sources = client.post(
            path + "/search", json={"kind": "materials", "query": "уникальность"}
        ).json()["sources"]
        assert len(sources) == 1 and sources[0]["location"] == "Слайд 4"
        client.post(
            path + "/reply",
            json={
                "question": "Для чего нужен ключ?",
                "answer": {"short": "Определяет строку.", "source_ids": [sources[0]["id"]]},
            },
        ).raise_for_status()
        for _ in range(6):
            event = ws.receive_json()
            if event["type"] == "answer":
                break
        assert event["type"] == "answer"
        assert event["payload"]["sources"][0]["text"] == "Уникальность строки"


def test_compact_stream_attachment_and_sources_stay_on_pc(chat, monkeypatch):
    client, lecture = chat
    monkeypatch.setattr(Lecture, "start_stt", AsyncMock())
    url = f"/sessions/{lecture.id}"
    with client.websocket_connect(url + "/stream?view=compact", headers=AUTH) as ws:
        while ws.receive_json()["type"] != "ready":
            pass
        say(client, lecture, "Как найти площадь круга?")
        turn = receive(client)
        path = f"/chat/{turn['id']}/reply"
        answer = {"short": r"**Площадь** $S=\pi r^2$", "source_ids": ["line-1"]}
        body = {"question": "Площадь круга?", "answer": answer, "image": "bad!"}
        assert client.post(path, json=body).status_code == 422
        assert client.post(path, json={**body, "image": "bm90IGEgcG5n"}).status_code == 422
        assert client.post(path, json={**body, "answer": None}).status_code == 422
        source = io.BytesIO()
        Image.new("RGBA", (2560, 480), (0, 0, 0, 0)).save(source, "PNG")
        body["image"] = base64.b64encode(source.getvalue()).decode("ascii")
        client.post(path, json=body).raise_for_status()
        for _ in range(8):
            event = ws.receive_json()
            if event["type"] == "answer":
                break
        assert event["type"] == "answer"
        payload = event["payload"]
        assert payload["short"] == answer["short"] and payload["image"] is True
        assert {"sources", "basis", "source_ids", "latency_ms"}.isdisjoint(payload)
    history = client.get(url).json()["events"]
    saved = next(event["payload"] for event in history if event["type"] == "answer")
    assert saved["sources"][0]["id"] == "line-1" and saved["image"] is True
    image_url = f"{url}/images/{turn['id']}"
    assert client.get(image_url, headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get(f"/sessions/other/images/{turn['id']}").status_code == 404
    result = client.get(image_url)
    assert result.headers["content-type"] == "image/jpeg"
    with Image.open(io.BytesIO(result.content)) as output:
        assert output.size == (1280, 240)
        assert output.getpixel((0, 0)) == (255, 255, 255)
    client.post(url + "/stop").raise_for_status()
    client.portal.call(lecture.cleanup_done.wait)
    client.delete(url).raise_for_status()
    assert client.get(image_url).status_code == 404


async def test_google_selected_only_when_requested(monkeypatch):
    engines = []

    def capture(request):
        engines.append(request.url.params.get("engines"))
        return httpx.Response(
            200, json={"results": [], "unresponsive_engines": [["google", "denied"]]}
        )

    client_type = httpx.AsyncClient
    monkeypatch.setattr(
        "smartstudent.search.httpx.AsyncClient",
        lambda **kw: client_type(transport=httpx.MockTransport(capture), **kw),
    )
    search = WebSearch("http://searx.test")
    general, google = await asyncio.gather(
        search.search("курс"), search.search("курс", google=True)
    )
    assert engines == [None, "google"]
    assert "Google" in google[1] and "Google" not in general[1]


def test_live_audio_urgent_preserves_pending_and_shares_slide(chat):
    client, lecture = chat
    client.portal.call(lecture.start_stt)
    pcm = struct.pack("<hh", 1200, -1200) * 2000
    lecture.tab_active = True
    lecture.tab_frame = (time.monotonic(), b"screen")
    for i in range(32):
        client.portal.call(lecture.stt.send, pcm, i * 250)
    initial = receive(client)
    assert initial["kind"] == "speech" and initial["has_audio"] and initial["has_frame"]
    client.portal.call(lecture.stt.send, pcm, 8000)
    client.post(f"/sessions/{lecture.id}/answer-now").raise_for_status()
    assert client.get(f"/chat/{initial['id']}/audio").status_code == 409
    urgent = receive(client)
    path = f"/chat/{urgent['id']}"
    assert urgent["kind"] == "urgent"
    assert client.get(path + "/audio", headers={"X-Forwarded-For": "127.0.0.1"}).status_code == 403
    assert client.get(path + "/audio").content == pcm * 33
    assert client.get(path + "/frame").content == b"screen"
    assert client.post(path + "/reply", json={"answer": {"short": "X"}}).status_code == 422
    client.post(
        path + "/reply", json={"transcript": "Вопрос?", "answer": {"short": "X"}}
    ).raise_for_status()
    assert receive(client)["state"] == "waiting"
    assert client.get(path + "/audio").status_code == 409
    assert lecture.transcript[-1]["end"] == 8.25


def test_codex_microphone_one_call_to_transcript_and_answer(chat):
    client, lecture = chat
    pcm = struct.pack("<hh", 1300, -1300) * 2000
    with client.websocket_connect(f"/sessions/{lecture.id}/stream?view=compact") as ws:
        while ws.receive_json()["type"] != "ready":
            pass
        for i in range(32):
            sound = pcm if 16 <= i < 30 else bytes(8000)
            ws.send_bytes(struct.pack("<QQ", i + 1, i * 250) + sound)
            while ws.receive_json()["type"] != "ack":
                pass
            if i == 15:
                assert receive(client)["state"] == "waiting"
        task = receive(client)
        assert task["has_audio"] and not task["has_frame"]
        codex = Mock()
        codex.answer.return_value = '{"transcript":"Что такое ключ?","question":"Что такое ключ?","answer":{"short":"Идентификатор."}}'
        assert lecture_reader.process(client, codex, task, [])
        codex.answer.assert_called_once()
        with wave.open(io.BytesIO(codex.answer.call_args.kwargs["audio_wav"])) as clip:
            assert (clip.getnchannels(), clip.getframerate(), clip.getnframes()) == (
                1,
                16000,
                64000,
            )
        assert [ws.receive_json()["type"] for _ in range(3)] == ["transcript", "question", "answer"]
        assert receive(client)["state"] == "waiting"


def test_audio_reuses_slide_but_refreshes_on_formula_change_and_urgent(chat, reader):
    client, lecture = chat
    codex, requests, children = reader
    lecture.tab_active = True

    def send(image, urgent=False):
        jpeg = io.BytesIO()
        image.save(jpeg, "JPEG", quality=95)
        lecture.tab_frame = (time.monotonic(), jpeg.getvalue())
        client.portal.call(lecture.chat.audio, b"12" * 16000, 0)
        if urgent:
            client.post(f"/sessions/{lecture.id}/answer-now").raise_for_status()
        assert lecture_reader.process(client, codex, receive(client), [])
        inputs = requests[-1]["params"]["input"]
        assert json.loads(inputs[0]["text"])["kind"] == ("urgent" if urgent else "speech")
        return [part["type"] for part in inputs]

    image = Image.new("RGB", (320, 200), "white")
    full = ["text", "audio", "image"]
    assert send(image) == full
    assert send(Image.new("RGB", image.size, (254, 254, 254))) == ["text", "audio"]
    image.paste("black", (100, 100, 103, 103))
    assert send(image) == full
    assert send(image, True) == full
    codex.slide_time -= 46
    assert send(image) == full
    assert len(children) == 1
    setup = [r for r in requests if r["method"] == "thread/start"]
    assert len(setup) == 1 and "transcript" in setup[0]["params"]["developerInstructions"]


def test_busy_reader_combines_short_clips_until_ready_or_hard_limit(chat):
    client, lecture = chat
    client.portal.call(lecture.start_stt)
    speech = struct.pack("<hh", 1300, -1300) * 8000
    quiet = bytes(32000)
    for i in range(8):
        client.portal.call(lecture.stt.send, speech if i % 4 < 3 else quiet, i * 1000)
    first = receive(client)
    assert len(lecture.chat.queue) == 1
    assert client.post(
        f"/chat/{first['id']}/reply", json={"transcript": "Речь", "answer": None}
    ).is_success
    client.portal.call(lecture.stt.send, quiet, 8000)
    second = receive(client)
    assert len(client.get(f"/chat/{second['id']}/audio").content) == 5 * 32000
    for i in range(9, 17):
        client.portal.call(lecture.stt.send, speech if i % 2 else quiet, i * 1000)
    assert [len(t.audio) for t in lecture.chat.queue] == [5 * 32000, 8 * 32000]


def test_turbo_tap_flushes_tail_and_sends_slide_without_audio(chat, monkeypatch):
    from smartstudent.stt import TurboStream

    client, lecture = chat
    lecture.settings.chat_whisper = True
    monkeypatch.setattr(TurboStream, "recognize", lambda self, pcm: "Где минимум?")
    client.portal.call(lecture.start_stt)
    lecture.tab_active = True
    lecture.tab_frame = (time.monotonic(), b"slide")
    client.portal.call(lecture.stt.send, b"\x00\x10\x00\xf0" * 8000, 0)
    assert client.post(f"/sessions/{lecture.id}/answer-now").status_code == 202
    item = client.get("/chat/next?wait=0").json()
    assert item["kind"] == "urgent"
    assert item["has_frame"] and not item["has_audio"]
    assert [line["text"] for line in item["speech"]] == ["Где минимум?"]
    assert len(lecture.chat.queue) == 1
    assert client.post(f"/sessions/{lecture.id}/stop").is_success


def test_turbo_failure_does_not_answer_stale_speech(chat, monkeypatch):
    from smartstudent.stt import TurboStream

    client, lecture = chat
    lecture.settings.chat_whisper = True
    monkeypatch.setattr(TurboStream, "recognize", Mock(side_effect=RuntimeError("CUDA")))
    client.portal.call(lecture.start_stt)
    say(client, lecture, "Предыдущая тема")
    client.portal.call(lecture.stt.send, b"\x00\x10\x00\xf0" * 8000, 0)
    assert client.post(f"/sessions/{lecture.id}/answer-now").status_code == 503
    assert all(turn.kind != "urgent" for turn in lecture.chat.queue)


@pytest.mark.parametrize("before_tap", [True, False])
@pytest.mark.parametrize("automatic", [True, False])
def test_turbo_draft_and_tap_publish_once(chat, before_tap, automatic):
    client, lecture = chat
    lecture.settings.chat_whisper = True
    client.portal.call(lecture.start_stt)
    say(client, lecture, "Находим минимум")
    item = receive(client)
    assert item["anticipate"]
    path = f"/chat/{item['id']}/reply"
    tap = f"/sessions/{lecture.id}/answer-now"
    body = (
        {"answer": {"short": "x=0"}, "question": "Условие?"}
        if automatic
        else {"answer": None, "draft": "x=0"}
    )
    if before_tap:
        assert client.post(path, json=body).is_success
        assert not lecture.chat.queue
    assert client.post(tap).is_success
    if not before_tap:
        poll = client.get("/chat/next?poll=true").json()
        assert poll == {"id": item["id"], "speech": item["speech"]}
        assert client.post(path, json=body).is_success
    assert client.post(tap).is_success
    assert client.post(path, json=body).status_code == 409
    assert not lecture.chat.queue
    events = client.get(f"/sessions/{lecture.id}").json()["events"]
    assert [e["type"] for e in events if e["type"] in ("question", "answer")] == [
        "question",
        "answer",
    ]
    assert next(e for e in events if e["type"] == "answer")["payload"]["short"] == "x=0"


@pytest.mark.parametrize("change", ["frame", "speech"])
def test_turbo_new_context_rejects_inflight_draft(chat, change):
    client, lecture = chat
    lecture.settings.chat_whisper = True
    client.portal.call(lecture.start_stt)
    lecture.tab_active = True
    lecture.tab_frame = (time.monotonic(), b"old")
    say(client, lecture, "Минимум функции")
    item = receive(client)
    if change == "frame":
        lecture.tab_frame = (time.monotonic(), b"new")
    else:
        say(client, lecture, "Максимум функции", index=2)
    assert client.post(f"/sessions/{lecture.id}/answer-now").is_success
    assert (
        client.post(f"/chat/{item['id']}/reply", json={"answer": None, "draft": "old"}).status_code
        == 409
    )
    fresh = receive(client)
    assert fresh["kind"] == "urgent" and fresh["id"] != item["id"]
    assert len(lecture.chat.queue) == 1


def test_turbo_reply_during_whisper_flush_waits_for_new_context(chat, monkeypatch):
    from smartstudent.chat import Reply

    client, lecture = chat
    lecture.settings.chat_whisper = True
    client.portal.call(lecture.start_stt)
    say(client, lecture, "Минимум функции")
    old = receive(client)

    async def race():
        entered, release = asyncio.Event(), asyncio.Event()

        async def drain():
            entered.set()
            await release.wait()
            await lecture.segment(dict(old["speech"][0], id="new", text="Уточнение"))

        monkeypatch.setattr(lecture.stt, "drain", drain)
        tap = asyncio.create_task(lecture.answer_now())
        await entered.wait()
        reply = asyncio.create_task(
            lecture.chat.reply(old["id"], Reply(answer={"short": "old"}, question="Старая?"))
        )
        await asyncio.sleep(0)
        assert not reply.done()
        release.set()
        assert await tap
        from fastapi import HTTPException

        with pytest.raises(HTTPException) as exc:
            await reply
        assert exc.value.status_code == 409

    client.portal.call(race)
    item = receive(client)
    assert item["kind"] == "urgent" and item["speech"][-1]["text"] == "Уточнение"
    events = client.get(f"/sessions/{lecture.id}").json()["events"]
    assert not any(e["type"] == "answer" for e in events)


@pytest.mark.parametrize("confirm", [False, True])
def test_turbo_changed_tail_requires_model_validation(chat, confirm):
    client, lecture = chat
    lecture.settings.chat_whisper = True
    client.portal.call(lecture.start_stt)
    say(client, lecture, "Координата вершины")
    old = receive(client)
    client.post(
        f"/chat/{old['id']}/reply", json={"answer": None, "draft": "x=0"}
    ).raise_for_status()
    say(client, lecture, "Уточнение", index=2)
    client.post(f"/sessions/{lecture.id}/answer-now").raise_for_status()
    fresh = receive(client)
    assert fresh["kind"] == "urgent" and fresh["candidate"] == "x=0"
    codex = Mock()
    codex.answer.return_value = "1" if confirm else '{"answer":{"short":"x=2"}}'
    assert lecture_reader.process(client, codex, fresh, [])
    events = client.get(f"/sessions/{lecture.id}").json()["events"]
    assert [e["payload"]["short"] for e in events if e["type"] == "answer"] == [
        "x=0" if confirm else "x=2"
    ]


def test_meeting_indicator_does_not_invalidate_slide_but_new_symbol_does():
    from smartstudent.chat import same_frame

    def frame(indicator, symbol):
        image = Image.new("RGB", (640, 400), "#101010")
        image.paste("white", (70, 48, 570, 390))
        image.paste(indicator, (280, 5, 320, 30))
        if symbol:
            image.paste("black", (280, 222, 283, 225))
        buf = io.BytesIO()
        image.save(buf, "JPEG", quality=95)
        return buf.getvalue()

    before = frame("black", False)
    assert same_frame(before, frame("green", False))
    assert not same_frame(before, frame("green", True))


def test_turbo_no_draft_during_promotion_retries_as_urgent(chat):
    client, lecture = chat
    lecture.settings.chat_whisper = True
    client.portal.call(lecture.start_stt)
    say(client, lecture, "Допущение")
    speech = receive(client)
    client.post(f"/sessions/{lecture.id}/answer-now").raise_for_status()
    path = f"/chat/{speech['id']}/reply"
    client.post(path, json={"answer": None}).raise_for_status()
    urgent = receive(client)
    assert urgent["kind"] == "urgent" and urgent["id"] == speech["id"]
    client.post(path, json={"answer": {"short": "Готово"}}).raise_for_status()
    assert not lecture.chat.queue


def test_reader_refreshes_removed_cli_after_store_update(reader, tmp_path, monkeypatch):
    codex, _, children = reader
    stale = tmp_path / "previous" / "codex.exe"
    codex.cli = str(stale)
    fresh = tmp_path / "updated" / "codex.exe"
    fresh.parent.mkdir()
    fresh.touch()
    monkeypatch.setattr(lecture_reader, "resolve_cli", lambda: str(fresh))
    codex.connect(uuid4().hex)
    assert codex.cli == str(fresh)
    assert len(children) == 1
