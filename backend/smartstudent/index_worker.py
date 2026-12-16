"""Index one document on one main thread; native OCR failures cannot terminate the API."""

import asyncio
import filecmp
import json
import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path

from pydantic import SecretStr

from .config import Settings
from .materials import Materials
from .store import Store


async def index_document(settings: Settings, store: Store, document: str, path: Path) -> None:
    document_path = await asyncio.to_thread(path.resolve)
    data_root = await asyncio.to_thread(settings.data_dir.resolve)
    payload = {
        "data_dir": str(data_root),
        "ocr_enabled": settings.ocr_enabled,
        "embeddings_enabled": settings.embeddings_enabled,
        "max_document_pages": settings.max_document_pages,
    }
    process = None
    failure = False
    try:
        with (path.parent / "index-worker.err.log").open("wb") as error:
            process = await asyncio.create_subprocess_exec(
                sys.executable,
                "-m",
                "smartstudent.index_worker",
                document,
                str(document_path),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=error,
                env={**os.environ, "OMP_NUM_THREADS": "1"},
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            async with asyncio.timeout(900):
                await process.communicate(json.dumps(payload).encode())
            if process.returncode:
                raise RuntimeError("Index worker failed")
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logging.getLogger(__name__).warning(
            "Index worker failed (%s, exit=%s, document=%s)",
            type(exc).__name__,
            process.returncode if process else None,
            document,
        )
        failure = True
    finally:
        if process is not None and process.returncode is None:
            if os.name == "nt":
                killer = await asyncio.create_subprocess_exec(
                    "taskkill.exe",
                    "/PID",
                    str(process.pid),
                    "/T",
                    "/F",
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
                await killer.wait()
            else:
                process.kill()
            await process.wait()
    if failure:
        store.execute(
            "UPDATE documents SET status='error',error=? WHERE id=?",
            (
                "Обработка файла завершилась с ошибкой. Сервер продолжает работать; попробуйте загрузить файл повторно.",
                document,
            ),
        )
    else:
        store.execute("UPDATE documents SET status='ready',error='' WHERE id=?", (document,))


def reuse_copy(store: Store, document: str, path: Path) -> bool:
    """Reuse OCR for a byte-identical upload in the same subject, keeping its own files."""
    matches = store.rows(
        """SELECT old.id FROM documents old JOIN documents new
           ON old.course_id=new.course_id AND old.name=new.name
           WHERE new.id=? AND old.id!=new.id AND old.status='ready'""",
        (document,),
    )
    for row in matches:
        folder = store.root / "documents" / row["id"]
        original = folder / path.name
        if not original.is_file() or not filecmp.cmp(original, path, shallow=False):
            continue
        chunks = store.rows(
            "SELECT page,text,image,vector FROM chunks WHERE document_id=?", (row["id"],)
        )
        if not chunks or not all(c["vector"] for c in chunks):
            continue
        for chunk in chunks:
            chunk["vector"] = json.loads(chunk["vector"])
            if chunk["image"]:
                name = Path(chunk["image"]).name
                dest = path.parent / name
                if dest.suffix.lower() != ".jpg" or not (folder / name).is_file():
                    break
                shutil.copyfile(folder / name, dest)
                chunk["image"] = str(dest.relative_to(store.root))
        else:
            store.add_chunks(document, chunks, publish_ready=False)
            return True
    return False


def main() -> None:
    if os.name == "nt":
        import ctypes

        ctypes.windll.kernel32.SetErrorMode(0x0001 | 0x0002)
    config = json.load(sys.stdin)
    config["_env_file"] = None
    settings = Settings(
        app_token=SecretStr("isolated-worker-without-api-access-0000"),
        **config,
    )
    store = Store(settings.data_dir, recover=False)
    try:
        document, path = sys.argv[1], Path(sys.argv[2])
        if not reuse_copy(store, document, path):
            Materials(settings, store).index(document, path, publish_status=False)
    finally:
        store.close()


if __name__ == "__main__":
    main()
