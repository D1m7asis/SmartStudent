import asyncio
import socket
import time

import pytest
from smartstudent.engine import Lecture
from smartstudent.materials import Materials
from smartstudent.schemas import Answer
from smartstudent.search import WebSearch, fetch_public, public_addresses
from smartstudent.store import Store


@pytest.mark.parametrize(
    "url", ["file:///etc/passwd", "http://user:pass@example.com", "http://example.com:8080"]
)
async def test_ssrf_invalid_urls(url):
    with pytest.raises(ValueError):
        await fetch_public(url)


@pytest.mark.parametrize(
    "address", ["127.0.0.1", "::1", "10.0.0.1", "169.254.169.254", "192.168.1.1"]
)
async def test_ssrf_non_public_dns(monkeypatch, address):
    async def resolve(*args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 443))]

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", resolve)
    with pytest.raises(ValueError):
        await public_addresses("rebind.example", 443)


async def test_unavailable_search():
    sources, error = await WebSearch("").search("вопрос")
    assert not sources and error


async def test_dedup_sources_and_historical_answer(settings, fake_models):
    store = Store(settings.data_dir)
    store.execute("INSERT INTO courses VALUES('c','Курс')")
    store.execute("INSERT INTO sessions(id,course_id,started) VALUES('s','c',?)", (time.time(),))
    session = store.one("SELECT * FROM sessions WHERE id='s'")
    lecture = Lecture(
        session, settings, store, fake_models, Materials(settings, store), WebSearch("")
    )
    await lecture.question("Что такое транзакция?", historical=True)
    await lecture.answer_task
    await lecture.question("Что такое транзакция?")
    assert len([e for e in store.events("s") if e["type"] == "question"]) == 1
    assert next(e for e in store.events("s") if e["type"] == "answer")["payload"]["historical"]
    lecture.publish_answer(
        "q",
        "Вопрос",
        Answer(short="Ответ", source_ids=["invented", "good"]),
        [{"id": "good", "kind": "material", "text": "Источник"}],
        False,
        "local",
        1,
        time.monotonic(),
    )
    answer = store.events("s")[-1]["payload"]
    assert answer["source_ids"] == ["good"]
    assert "удалена" in answer["limitation"]
    await lecture.finish()
    store.close()


def test_restart_marks_interrupted_sessions(settings):
    store = Store(settings.data_dir)
    store.execute("INSERT INTO courses VALUES('c','Курс')")
    store.execute("INSERT INTO sessions(id,course_id,started) VALUES('s','c',?)", (time.time(),))
    store.close()
    restarted = Store(settings.data_dir)
    assert restarted.one("SELECT ended FROM sessions WHERE id='s'")["ended"] is not None
    restarted.close()


def test_scan_without_ocr_is_visible_error(settings):
    from PIL import Image

    store = Store(settings.data_dir)
    store.execute("INSERT INTO courses VALUES('c','Курс')")
    store.execute("INSERT INTO documents VALUES('d','c','scan.png','processing','',0)")
    path = settings.data_dir / "scan.png"
    Image.new("RGB", (100, 100), "white").save(path)
    Materials(settings, store).index("d", path)
    document = store.one("SELECT * FROM documents WHERE id='d'")
    assert document["status"] == "error" and "OCR" in document["error"]
    store.close()


async def test_retrieval_failure_ends_pending_answer(settings, fake_models, monkeypatch):
    store = Store(settings.data_dir)
    store.execute("INSERT INTO courses VALUES('c','Курс')")
    store.execute("INSERT INTO sessions(id,course_id,started) VALUES('s','c',?)", (time.time(),))
    materials = Materials(settings, store)

    def fail(*args):
        raise RuntimeError("index unavailable")

    monkeypatch.setattr(materials, "search", fail)
    lecture = Lecture(
        store.one("SELECT * FROM sessions WHERE id='s'"),
        settings,
        store,
        fake_models,
        materials,
        WebSearch(""),
    )
    await lecture.question("Что такое ключ?")
    await lecture.answer_task
    error = next(e for e in store.events("s") if e["type"] == "answer_error")
    assert error["payload"]["question"] == "Что такое ключ?"
    await lecture.finish()
    store.close()
