import struct
import time

import pytest
from fastapi.testclient import TestClient
from smartstudent.app import create_app
from smartstudent.engine import Lecture

AUTH = {"Authorization": "Bearer " + "t" * 40}


@pytest.fixture
def client(settings, fake_models):
    app = create_app(settings, fake_models)
    with TestClient(app) as client:
        yield client


def course(client):
    return client.post("/courses", json={"name": "Базы данных"}, headers=AUTH).json()["id"]


def test_auth_and_course_lifecycle(client):
    assert client.get("/courses").status_code == 401
    assert client.get("/health", headers={"Authorization": "Bearer bad"}).status_code == 401
    cid = course(client)
    assert client.get("/courses", headers=AUTH).json()[0]["name"] == "Базы данных"
    assert client.delete(f"/courses/{cid}", headers=AUTH).status_code == 200
    assert client.get("/courses", headers=AUTH).json() == []


def test_thin_client_starts_without_course_or_history(client, settings):
    active = "/sessions?active=true"
    assert client.get(active, headers=AUTH).json() == []
    first = client.post("/sessions", json={}, headers=AUTH)
    assert first.status_code == 201
    sid = first.json()["id"]
    assert client.get(active, headers=AUTH).json() == [{"id": sid, "ended": None}]
    assert client.get("/courses", headers=AUTH).json() == [
        {"id": first.json()["course_id"], "name": "Лекции"}
    ]
    client.post(f"/sessions/{sid}/stop", headers=AUTH).raise_for_status()
    assert client.get(active, headers=AUTH).json() == []
    other = course(client)
    current = client.post("/sessions", json={}, headers=AUTH).json()
    assert current["course_id"] == first.json()["course_id"]
    client.post(f"/sessions/{current['id']}/stop", headers=AUTH).raise_for_status()
    settings.active_course_id = other
    assert client.post("/sessions", json={}, headers=AUTH).json()["course_id"] == other


def test_session_stop_history_and_delete(client):
    cid = course(client)
    response = client.post("/sessions", json={"course_id": cid}, headers=AUTH)
    assert response.status_code == 201
    sid = response.json()["id"]
    assert client.post("/sessions", json={"course_id": cid}, headers=AUTH).status_code == 409
    assert client.delete(f"/sessions/{sid}", headers=AUTH).status_code == 409
    assert (
        client.post(
            f"/sessions/{sid}/question", json={"text": "Что такое транзакция?"}, headers=AUTH
        ).status_code
        == 202
    )
    for _ in range(50):
        events = client.get(f"/sessions/{sid}", headers=AUTH).json()["events"]
        if any(e["type"] == "answer" for e in events):
            break
        time.sleep(0.01)
    assert any(e["type"] == "answer" for e in events)
    assert client.post(f"/sessions/{sid}/stop", headers=AUTH).json()["ended"] is not None
    assert (
        client.post(f"/sessions/{sid}/question", json={"text": "Ещё?"}, headers=AUTH).status_code
        == 409
    )
    assert client.delete(f"/sessions/{sid}", headers=AUTH).status_code == 200
    assert client.get(f"/sessions/{sid}", headers=AUTH).status_code == 404


def test_upload_index_retrieve_delete_and_course_isolation(client):
    cid = course(client)
    other = course(client)
    response = client.post(
        f"/courses/{cid}/documents",
        files={"file": ("конспект.txt", "Транзакция обеспечивает атомарность операций.".encode())},
        headers=AUTH,
    )
    assert response.status_code == 202
    did = response.json()["id"]
    for _ in range(100):
        documents = client.get(f"/courses/{cid}/documents", headers=AUTH).json()
        if documents[0]["status"] != "processing":
            break
        time.sleep(0.01)
    assert documents[0]["status"] == "ready"
    assert client.app.state.materials.search(cid, "атомарность")[0]["title"] == "конспект.txt"
    assert client.app.state.materials.search(other, "атомарность") == []
    assert "Транзакция" in client.get(f"/documents/{did}/file", headers=AUTH).text
    assert client.delete(f"/documents/{did}", headers=AUTH).status_code == 200
    assert client.app.state.materials.search(cid, "атомарность") == []


@pytest.mark.parametrize(
    "filename,data,status", [("virus.exe", b"a", 415), ("empty.txt", b"", 400)]
)
def test_rejected_upload(client, filename, data, status):
    cid = course(client)
    assert (
        client.post(
            f"/courses/{cid}/documents", files={"file": (filename, data)}, headers=AUTH
        ).status_code
        == status
    )


def test_upload_size_limit(settings, fake_models):
    settings.max_upload_bytes = 10
    with TestClient(create_app(settings, fake_models)) as client:
        cid = course(client)
        assert (
            client.post(
                f"/courses/{cid}/documents", files={"file": ("big.txt", b"a" * 11)}, headers=AUTH
            ).status_code
            == 413
        )
        assert list((settings.data_dir / "documents").iterdir()) == []


def test_audio_reconnect_dedup_and_gap(client, monkeypatch):
    sent = []

    class Stream:
        async def send(self, pcm, timestamp):
            sent.append((pcm, timestamp))

        async def close(self):
            pass

    async def start(self):
        self.stt = Stream()

    monkeypatch.setattr(Lecture, "start_stt", start)
    cid = course(client)
    sid = client.post("/sessions", json={"course_id": cid}, headers=AUTH).json()["id"]

    def ready(ws):
        while True:
            event = ws.receive_json()
            if event["type"] == "ready":
                return event

    with client.websocket_connect(f"/sessions/{sid}/stream", headers=AUTH) as ws:
        assert ready(ws)["payload"]["last_seq"] == -1
        packet = struct.pack("<QQ", 0, 0) + b"\0\0" * 100
        ws.send_bytes(packet)
        assert ws.receive_json()["payload"]["seq"] == 0
        ws.send_bytes(packet)
        assert ws.receive_json()["payload"]["seq"] == 0
    with client.websocket_connect(f"/sessions/{sid}/stream", headers=AUTH) as ws:
        assert ready(ws)["payload"]["last_seq"] == 0
        ws.send_bytes(struct.pack("<QQ", 3, 20) + b"\0\0" * 100)
        events = [ws.receive_json(), ws.receive_json()]
        assert {e["type"] for e in events} == {"ack", "gap"}
    assert len(sent) == 2
    assert any(
        e["type"] == "gap" for e in client.get(f"/sessions/{sid}", headers=AUTH).json()["events"]
    )
