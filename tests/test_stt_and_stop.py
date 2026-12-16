import asyncio
import json
import socket
import time
from unittest.mock import AsyncMock

import numpy as np
from fastapi.testclient import TestClient
from smartstudent.app import create_app
from smartstudent.discovery import QUERY, DiscoveryProtocol
from smartstudent.schemas import Preparation
from smartstudent.stt import WhisperStream, clean_transcript

AUTH = {"Authorization": "Bearer " + "t" * 40}


def test_outro_does_not_hide_real_speech():
    assert not clean_transcript("Продолжение следует...")
    assert not clean_transcript("Субтитры подогнал «Симон»")
    assert clean_transcript("Ответ — пять. Продолжение следует…") == "Ответ — пять."
    assert clean_transcript("Продолжение следует из формулы.") == "Продолжение следует из формулы."


async def test_credit_is_removed_without_losing_speech_or_blocking_a_revision():
    collect = AsyncMock()
    stream = WhisperStream("", "", collect)
    for prefix in (
        "Субтитры создал",
        "Субтитры сделал",
        "Субтитры создавал",
        "Субтитры делал",
        "Добавил субтитры",
    ):
        await stream.accept_segments([{"start": 1, "end": 3, "text": prefix + " DimaTorzok."}])
    collect.assert_not_awaited()
    await stream.accept_segments(
        [
            {
                "start": 1,
                "end": 4,
                "completed": True,
                "text": "Ответ равен пяти. Субтитры создал DimaTorzok",
            }
        ]
    )
    assert collect.await_args.args[0]["text"] == "Ответ равен пяти."
    await stream.accept_segments([{"start": 6, "end": 8, "text": "Кто создал субтитры?"}])
    assert collect.await_args.args[0]["text"] == "Кто создал субтитры?"


async def test_quiet_audio_gain_preserves_timing_silence_and_loud_peaks():
    stream = WhisperStream("", "", AsyncMock())
    stream.socket = AsyncMock()
    quiet = np.zeros(4000, dtype="<i2")
    quiet[::8] = 120
    loud = quiet.copy()
    loud[::8] = -32768
    for n, samples in enumerate([quiet, quiet, loud, quiet * 0]):
        await stream.send(samples.tobytes(), n * 250)
    packets = [
        np.frombuffer(call.args[0], dtype=np.float32) for call in stream.socket.send.await_args_list
    ]
    assert packets[0][320] == packets[1][320]
    assert packets[1].max() > 5 * 120 / 32768
    assert packets[2].min() == -1 and not packets[3].any()
    assert stream.samples == 16000
    assert stream.lecture_time(1) == 1


async def test_asr_revisions_share_one_id_but_real_repetitions_survive():
    events = []

    async def collect(event):
        events.append(event)

    stream = WhisperStream("", "", collect)
    await stream.accept_segments(
        [
            {"start": 1, "end": 3, "text": "Мы тянули время и ждали", "completed": False},
            {
                "start": 1.3,
                "end": 4,
                "text": "Мы тянули время и ждали результата.",
                "completed": True,
            },
            {
                "start": 1.5,
                "end": 4,
                "text": "Мы тянули время и ждали результата.",
                "completed": True,
            },
            {
                "start": 9,
                "end": 12,
                "text": "Мы тянули время и ждали результата.",
                "completed": True,
            },
        ]
    )
    assert len(events) == 3
    assert events[0]["id"] == events[1]["id"] != events[2]["id"]
    assert events[1]["final"]
    await stream.accept_segments(
        [
            {"start": 20, "end": 21, "text": "Но если…", "completed": False},
            {"start": 20.3, "end": 24, "text": "Но если вытерпеть эти полчаса", "completed": True},
        ]
    )
    assert len(events) == 5 and events[3]["id"] == events[4]["id"]


async def test_shifted_start_then_corrected_word_keeps_one_draft():
    events = []

    async def collect(event):
        events.append(event)

    stream = WhisperStream("", "", collect)
    await stream.accept_segments(
        [
            {"start": 3.78, "end": 5.18, "text": "Её"},
            {"start": 4.37, "end": 5.50, "text": "Её график"},
            {"start": 4.37, "end": 7.00, "text": "Её график называется «Парафон»."},
            {"start": 4.37, "end": 7.25, "text": "Её график называется «Парабол...»"},
            {
                "start": 3.78,
                "end": 7.49,
                "text": "Её график называется параболой.",
                "completed": True,
            },
            {"start": 8, "end": 11, "text": "Её график называется прямой.", "completed": True},
        ]
    )
    assert len({e["id"] for e in events[:-1]}) == 1
    assert events[-2]["final"] and events[-2]["text"] == "Её график называется параболой."
    assert events[-1]["id"] != events[-2]["id"]


def test_stop_returns_before_slow_summary_and_history_keeps_versions(settings, fake_models):
    original = fake_models.local

    async def slow_summary(task, data, schema, max_tokens=800):
        if schema is Preparation:
            await asyncio.sleep(0.5)
        return await original(task, data, schema, max_tokens)

    fake_models.local = slow_summary
    with TestClient(create_app(settings, fake_models)) as client:
        cid = client.post("/courses", json={"name": "Курс"}, headers=AUTH).json()["id"]
        sid = client.post("/sessions", json={"course_id": cid}, headers=AUTH).json()["id"]
        started = time.monotonic()
        response = client.post(f"/sessions/{sid}/stop", headers=AUTH)
        assert time.monotonic() - started < 0.4
        assert response.json()["ended"] is not None
        assert client.delete(f"/sessions/{sid}", headers=AUTH).status_code == 409
        assert client.delete(f"/courses/{cid}", headers=AUTH).status_code == 409
        for _ in range(100):
            events = client.get(f"/sessions/{sid}", headers=AUTH).json()["events"]
            if any(e["type"] == "ended" and not e["payload"]["summarizing"] for e in events):
                break
            time.sleep(0.01)
        ended = [e for e in events if e["type"] == "ended"]
        assert len(ended) == 2 and ended[0]["id"] == ended[1]["id"]
        assert client.delete(f"/sessions/{sid}", headers=AUTH).status_code == 200


def test_discovery_is_opt_in_and_never_contains_secrets(settings, fake_models):
    with TestClient(create_app(settings, fake_models)) as client:
        assert client.get("/discovery").status_code == 404
    replies = []

    class Transport:
        def sendto(self, data, addr):
            replies.append((json.loads(data), addr))

    protocol = DiscoveryProtocol()
    protocol.connection_made(Transport())
    protocol.datagram_received(QUERY, ("192.168.1.10", 1234))
    protocol.datagram_received(QUERY, ("8.8.8.8", 1234))
    protocol.datagram_received(b"unrelated", ("192.168.1.10", 1234))
    assert len(replies) == 1
    assert set(replies[0][0]) == {"service", "protocol", "name", "port"}


def test_lan_udp_roundtrip_and_http_identity(settings, fake_models, monkeypatch):
    # Keep the production discovery port free when the desktop launcher is running.
    original_endpoint = asyncio.BaseEventLoop.create_datagram_endpoint
    discovery_ports = []

    async def isolated_endpoint(loop, factory, *args, **kwargs):
        kwargs["local_addr"] = ("127.0.0.1", 0)
        transport, protocol = await original_endpoint(loop, factory, *args, **kwargs)
        discovery_ports.append(transport.get_extra_info("sockname")[1])
        return transport, protocol

    monkeypatch.setattr(asyncio.BaseEventLoop, "create_datagram_endpoint", isolated_endpoint)
    settings.lan_enabled = True
    with TestClient(create_app(settings, fake_models)) as client:
        identity = client.get("/discovery").json()
        assert identity["service"] == "smartstudent"
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as peer:
            peer.settimeout(2)
            peer.sendto(QUERY, ("127.0.0.1", discovery_ports[0]))
            packet, _ = peer.recvfrom(2048)
            assert json.loads(packet) == identity
