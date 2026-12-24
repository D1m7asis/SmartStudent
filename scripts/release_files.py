"""Source files for a clean distribution. Never walk a user data directory."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = (
    "README.md",
    "LICENSE",
    "android/LICENSE",
    "android/third-party/Apache-2.0.txt",
    "android/third-party/CommonMark.txt",
    "android/third-party/components.txt",
    "android/third-party/JLaTeXMath.txt",
    "backend/LICENSE",
    ".gitattributes",
    "NOTICE.md",
    "SECURITY.md",
    "CONTRIBUTING.md",
    ".env.example",
    ".gitignore",
    "pyproject.toml",
    "uv.lock",
    "runtime-assets.lock.json",
    "Запустить.cmd",
    "Слушать лекции.cmd",
    "eval/questions.json",
    "android/gradlew",
    "android/gradlew.bat",
    "android/gradle.properties",
    "android/gradle/wrapper/gradle-wrapper.jar",
    "android/gradle/wrapper/gradle-wrapper.properties",
    "android/app/proguard-rules.pro",
    "docs/guide.md",
    "docs/showcase/gallery.png",
    "docs/showcase/cover.svg",
    "docs/showcase/start.png",
    "docs/showcase/answers.png",
    "docs/showcase/math.png",
)
PATTERNS = (
    "backend/smartstudent/*.py",
    "backend/smartstudent/capture.html",
    "scripts/*.py",
    "scripts/*.ps1",
    "tests/test_*.py",
    "tests/conftest.py",
    "deploy/*.yaml",
    "android/*.gradle.kts",
    "android/app/*.gradle.kts",
    "android/app/src/**/*.kt",
    "android/app/src/**/*.xml",
)


def source_files(root: Path = ROOT) -> dict[str, Path]:
    paths = {root / name for name in FILES}
    for pattern in PATTERNS:
        paths.update(root.glob(pattern))
    result = {}
    for path in paths:
        if path.name in {"index_study.py", "study_pages.py"}:
            continue
        if (
            not path.is_file()
            or path.is_symlink()
            or not path.resolve().is_relative_to(root.resolve())
        ):
            raise ValueError(f"Invalid distribution path: {path.name}")
        result[path.relative_to(root).as_posix()] = path
    return result
