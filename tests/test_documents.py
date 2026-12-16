from docx import Document
from pptx import Presentation
from pptx.util import Inches
from smartstudent.materials import Materials
from smartstudent.store import Store


def test_docx_tables_and_pptx_slide_numbers(settings):
    store = Store(settings.data_dir)
    materials = Materials(settings, store)
    docx = settings.data_dir / "table.docx"
    document = Document()
    document.add_paragraph("Первичный ключ")
    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Транзакция"
    table.cell(0, 1).text = "Атомарность"
    document.save(docx)
    pages = materials.extract(docx)
    assert "Транзакция | Атомарность" in pages[0]["text"]
    pptx = settings.data_dir / "slides.pptx"
    deck = Presentation()
    for text in ["Введение", "Внешний ключ"]:
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        slide.shapes.add_textbox(Inches(1), Inches(1), Inches(5), Inches(1)).text = text
    deck.save(pptx)
    pages = materials.extract(pptx)
    assert pages[1]["page"] == 2
    assert pages[1]["text"] == "Внешний ключ"
    store.close()
