"""Export searchable material as text and render PowerPoint locally."""

import os
import subprocess
import tempfile
from pathlib import Path

from smartstudent.config import Settings
from smartstudent.slides import build
from smartstudent.store import Store


def prepare(store):
    for row in store.rows("""SELECT d.id,l.path,d.name,c.name subject FROM library_files l
        JOIN documents d ON d.id=l.document_id JOIN courses c ON c.id=d.course_id
        WHERE l.active=1 AND d.status='ready'"""):
        if row["name"].lower().endswith(".txt"):
            continue
        did = row["id"]
        slides = store.root / "slides" / did
        target = store.root / "База знаний" / Path(row["path"]).with_suffix(".txt")
        if not target.resolve().is_relative_to((store.root / "База знаний").resolve()):
            raise ValueError("Invalid subject path")
        target.parent.mkdir(parents=True, exist_ok=True)
        pages = {}
        for part in store.rows(
            "SELECT page,text FROM chunks WHERE document_id=? ORDER BY page,rowid", (did,)
        ):
            page = pages.setdefault(part["page"], [])
            text = part["text"]
            if page and len(page[-1]) >= 1200 and text.startswith(page[-1][-200:]):
                text = text[200:]
            page.append(text)
        text = f"{row['subject']} — {row['name']}\n"
        for number, parts in pages.items():
            text += f"\n## {number}\n" + "\n".join(parts) + "\n"
        target.write_text(text, encoding="utf-8")
        if row["name"].lower().endswith(".pptx") and not slides.exists():
            slides.parent.mkdir(exist_ok=True)
            source = store.root / "documents" / did / "original.pptx"
            with tempfile.TemporaryDirectory(dir=slides.parent) as tmp:
                subprocess.run(
                    [
                        "powershell.exe",
                        "-NoProfile",
                        "-File",
                        str(Path(__file__).with_name("export_slides.ps1")),
                        str(source.resolve()),
                        str(Path(tmp).resolve()),
                    ],
                    check=True,
                    timeout=300,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
                if not (Path(tmp) / "1.jpg").exists():
                    raise RuntimeError("No slide rendered")
                os.rename(tmp, slides)
        print(did[:6], len(pages), len(list(slides.glob("*.jpg"))), flush=True)


if __name__ == "__main__":
    db = Store(Settings().data_dir, recover=False)
    try:
        prepare(db)
        build(db.root / "slides")
    finally:
        db.close()
