import asyncio

from smartstudent.library import Library
from smartstudent.materials import Materials
from smartstudent.store import Store


async def test_folder_import_search_and_update(settings):
    db = Store(settings.data_dir)
    lib = Library(settings, db, asyncio.Semaphore(1))
    search = Materials(settings, db)
    subject = lib.root / "Теория графов"
    subject.mkdir(parents=True)
    (subject / "~$draft.txt").write_text("draft")
    file = subject / "Занятие.txt"
    file.write_text("Дейкстра", encoding="utf-8")
    await lib.scan()
    assert not db.rows("SELECT * FROM documents")
    await lib.scan()
    await lib.scan()
    assert len(db.rows("SELECT * FROM documents")) == 1
    assert not search.search("other", "Дейкстра", lexical_only=True)
    hits = search.search("other", "Дейкстра", lexical_only=True, include_library=True)
    assert hits[0]["subject"] == "Теория графов"
    restarted = Library(settings, db, asyncio.Semaphore(1))
    await restarted.scan()
    await restarted.scan()
    assert len(db.rows("SELECT * FROM documents")) == 1
    file.write_text("Алгоритм Прима", encoding="utf-8")
    await restarted.scan()
    await restarted.scan()
    assert not search.search("other", "Дейкстра", lexical_only=True, include_library=True)
    assert search.search("other", "Прима", lexical_only=True, include_library=True)
    file.unlink()
    await restarted.scan()
    await restarted.scan()
    assert not search.search("other", "Прима", lexical_only=True, include_library=True)
    assert len(db.rows("SELECT * FROM documents")) == 2
    db.close()


async def test_reuses_existing_upload_and_recovers_interrupted_worker(settings):
    db = Store(settings.data_dir)
    db.execute("INSERT INTO courses VALUES('c','Алгебра')")
    lib = Library(settings, db, asyncio.Semaphore(1))
    subject = lib.root / "алгебра"
    subject.mkdir(parents=True)
    for did, status in (("a", "ready"), ("b", "error")):
        db.execute(
            "INSERT INTO documents VALUES(?,?,?,?,?,0)", (did, "c", did + ".txt", status, "")
        )
        file = settings.data_dir / "documents" / did / "original.txt"
        file.parent.mkdir(parents=True)
        file.write_text("lecture " + did)
        (subject / (did + ".txt")).write_bytes(file.read_bytes())
        db.add_chunks(did, [{"text": "lecture " + did, "page": 1}], publish_ready=False)
    await lib.scan()
    await lib.scan()
    assert len(db.rows("SELECT id FROM documents WHERE status='ready'")) == 2
    assert len(db.rows("SELECT id FROM chunks_fts")) == 2
    assert len(db.rows("SELECT * FROM courses")) == 1
    db.close()


async def test_identical_old_uploads_share_one_folder_entry(settings):
    db = Store(settings.data_dir)
    db.execute("INSERT INTO courses VALUES('c','Алгебра')")
    lib = Library(settings, db, asyncio.Semaphore(1))
    subject = lib.root / "алгебра"
    subject.mkdir(parents=True)
    source = subject / "duplicate.txt"
    source.write_bytes(b"duplicate")
    for did in ("one", "two"):
        db.execute("INSERT INTO documents VALUES(?,'c','duplicate.txt','ready','',0)", (did,))
        folder = settings.data_dir / "documents" / did
        folder.mkdir(parents=True)
        (folder / "original.txt").write_bytes(source.read_bytes())
        db.add_chunks(did, [{"text": "duplicate", "page": 1}])
    await lib.scan()
    await lib.scan()
    assert len(db.rows("SELECT * FROM library_files WHERE active=1")) == 1
    source.unlink()
    await lib.scan()
    await lib.scan()
    assert not Materials(settings, db).search("c", "duplicate", lexical_only=True)
    assert len(db.rows("SELECT * FROM documents")) == 2
    db.close()
