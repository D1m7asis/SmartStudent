"""Create an allowlisted transport ZIP without models, data, logs or credentials."""

import hashlib
import json
import re
import shutil
import zipfile
from pathlib import Path

from release_files import source_files

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
DIST.mkdir(exist_ok=True)
apk = ROOT / "android/app/build/outputs/apk/debug/app-debug.apk"
if not apk.is_file():
    raise SystemExit("Build assembleDebug first")
shutil.copy2(apk, DIST / "SmartStudent-preview.apk")
files = source_files()
files["SmartStudent-preview.apk"] = DIST / "SmartStudent-preview.apk"
manifest = {}
for name, path in files.items():
    if path.is_symlink() or path.name == ".env":
        raise RuntimeError(f"Unsafe package entry: {name}")
    data = path.read_bytes()
    if re.search(rb"sk-or-v1-[A-Za-z0-9]{20,}", data):
        raise RuntimeError(f"Possible credential in {name}")
    manifest[name] = hashlib.sha256(data).hexdigest()
target = DIST / "SmartStudent-pilot.zip"
with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
    for name, path in sorted(files.items()):
        archive.write(path, name)
    archive.writestr("SHA256SUMS.json", json.dumps(manifest, indent=2))
with zipfile.ZipFile(target) as archive:
    assert archive.testzip() is None
    assert set(archive.namelist()) == set(manifest) | {"SHA256SUMS.json"}
    for name, digest in manifest.items():
        assert hashlib.sha256(archive.read(name)).hexdigest() == digest
(DIST / "SHA256SUMS.json").write_text(
    json.dumps(
        {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in [target, DIST / "SmartStudent-preview.apk"]
        },
        indent=2,
    ),
    encoding="utf-8",
)
print(f"Verified {len(files)} files; ZIP {target.stat().st_size} bytes")
