import time

from fastapi.testclient import TestClient
from smartstudent.app import create_app
from smartstudent.index_worker import reuse_copy
from smartstudent.store import Store

AUTH = {"Authorization": "Bearer " + "t" * 40}


def test_identical_upload_reuses_ocr_and_survives_removal_of_first_copy(settings):
    store = Store(settings.data_dir)
    store.execute("INSERT INTO courses VALUES('c','Физика')")
    for did in ("a", "b"):
        store.execute("INSERT INTO documents VALUES(?,'c','Лекция.pptx','processing','',0)", (did,))
        folder = store.root / "documents" / did
        folder.mkdir(parents=True)
        (folder / "original.pptx").write_bytes(b"presentation")
    source = store.root / "documents/a/slide-1.jpg"
    source.write_bytes(b"example")
    store.add_chunks(
        "a",
        [
            {
                "page": 1,
                "image": str(source.relative_to(store.root)),
                "text": "маятник",
                "vector": [0.5],
            }
        ],
    )
    dest = store.root / "documents/b/original.pptx"
    dest.write_bytes(b"changed")
    assert not reuse_copy(store, "b", dest)
    dest.write_bytes(b"presentation")
    assert reuse_copy(store, "b", dest)
    store.execute("DELETE FROM documents WHERE id='a'")
    source.unlink()
    row = store.one("SELECT * FROM chunks WHERE document_id='b'")
    assert (store.root / row["image"]).read_bytes() == b"example"
    assert row["vector"] == "[0.5]" and row["text"] == "маятник"
    store.close()


def test_worker_database_connection_keeps_active_lecture(settings):
    store = Store(settings.data_dir)
    store.execute("INSERT INTO courses VALUES('c','Курс')")
    store.execute("INSERT INTO sessions(id,course_id,started) VALUES('s','c',?)", (time.time(),))
    worker = Store(settings.data_dir, recover=False)
    worker.close()
    assert store.one("SELECT ended FROM sessions WHERE id='s'")["ended"] is None
    store.close()


def test_native_index_crash_does_not_kill_api(settings, fake_models, monkeypatch):
    class Crashed:
        returncode = -1073741819

        async def communicate(self, payload):
            return None, None

    async def create(*args, **kwargs):
        return Crashed()

    monkeypatch.setattr("smartstudent.index_worker.asyncio.create_subprocess_exec", create)
    with TestClient(create_app(settings, fake_models)) as client:
        cid = client.post("/courses", json={"name": "Курс"}, headers=AUTH).json()["id"]
        client.post(
            f"/courses/{cid}/documents", files={"file": ("scan.txt", b"test")}, headers=AUTH
        ).raise_for_status()
        for _ in range(100):
            document = client.get(f"/courses/{cid}/documents", headers=AUTH).json()[0]
            if document["status"] != "processing":
                break
            time.sleep(0.01)
        assert document["status"] == "error" and "Сервер продолжает работать" in document["error"]
        assert client.get("/health", headers=AUTH).status_code == 200
