"""Real OCR + semantic retrieval smoke test on generated non-private Russian text."""

import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from smartstudent.config import Settings
from smartstudent.materials import Materials
from smartstudent.store import Store


def main():
    settings = Settings(data_dir=Path("runtime/material-check"))
    store = Store(settings.data_dir)
    store.execute("INSERT OR IGNORE INTO courses VALUES('test','Тест')")
    store.execute("DELETE FROM documents WHERE id='scan'")
    store.execute("INSERT INTO documents VALUES('scan','test','scan.png','processing','',0)")
    image = Image.new("RGB", (1400, 600), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 40)
    draw.multiline_text(
        (40, 80),
        "Транзакция — единая группа операций.\nАтомарность означает выполнение всех\nопераций или отмену всех изменений.\nПервичный ключ определяет запись таблицы.",
        fill="black",
        font=font,
        spacing=25,
    )
    path = settings.data_dir / "scan.png"
    image.save(path)
    materials = Materials(settings, store)
    materials.index("scan", path)
    document = store.one("SELECT status,error FROM documents WHERE id='scan'")
    matches = materials.search("test", "Что означает атомарность транзакции?")
    report = {
        "document": document,
        "matches": len(matches),
        "has_expected_text": bool(matches and "атомар" in matches[0]["text"].lower()),
        "embedding_warning": materials.embedding_warning,
    }
    Path("runtime/material-report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False))
    store.close()


if __name__ == "__main__":
    main()
