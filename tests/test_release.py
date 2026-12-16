import runpy
from pathlib import Path


def test_distribution_excludes_local_files(tmp_path):
    release = runpy.run_path(str(Path(__file__).parents[1] / "scripts" / "release_files.py"))
    assert {"LICENSE", "android/LICENSE", "backend/LICENSE", "NOTICE.md"} <= set(release["FILES"])
    for name in (
        *release["FILES"],
        "scripts/start.ps1",
        "backend/smartstudent/app.py",
        ".env",
        "docs/reports/local.json",
        "data/course.pdf",
        ".codex-attachments/a.png",
        "android/local.properties",
        "android/app/upload.jks",
        "runtime/chat.log",
        "scripts/study_pages.py",
        "scripts/index_study.py",
        "scripts/credentials.json",
    ):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    assert set(release["source_files"](tmp_path)) == {
        *release["FILES"],
        "scripts/start.ps1",
        "backend/smartstudent/app.py",
    }
