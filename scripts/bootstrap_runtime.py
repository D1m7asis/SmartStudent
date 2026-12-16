"""Download pinned local runtime assets; no credentials or paid APIs involved."""

import hashlib
import json
import subprocess
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "runtime"
MODEL_REPO = "unsloth/Qwen3-4B-Instruct-2507-GGUF"
MODEL_FILE = "Qwen3-4B-Instruct-2507-Q4_K_M.gguf"


def get_json(url: str):
    with urllib.request.urlopen(
        urllib.request.Request(url, headers={"User-Agent": "SmartStudent-bootstrap"}), timeout=60
    ) as response:
        return json.load(response)


def download(url: str, target: Path, digest: str | None = None) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() and (
        not digest or hashlib.file_digest(target.open("rb"), "sha256").hexdigest() == digest
    ):
        return
    partial = target.with_suffix(target.suffix + ".partial")
    print(f"Downloading {target.name}", flush=True)
    with urllib.request.urlopen(url, timeout=120) as response, partial.open("wb") as output:
        while block := response.read(1024 * 1024):
            output.write(block)
    if digest and hashlib.file_digest(partial.open("rb"), "sha256").hexdigest() != digest:
        raise RuntimeError(f"Checksum mismatch: {target.name}")
    partial.replace(target)


def main() -> None:
    RUNTIME.mkdir(exist_ok=True)
    manifest_path = RUNTIME / "manifest.json"
    lock = ROOT / "runtime-assets.lock.json"
    manifest = json.loads(lock.read_text(encoding="utf-8"))
    if "llama_release" not in manifest:
        releases = get_json("https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=10")
        release = next(
            r
            for r in releases
            if any(
                "bin-win-cuda-12.4-x64.zip" in a["name"] and a["name"].startswith("llama-")
                for a in r["assets"]
            )
        )
        manifest["llama_release"] = release["tag_name"]
    else:
        release = get_json(
            "https://api.github.com/repos/ggml-org/llama.cpp/releases/tags/"
            + manifest["llama_release"]
        )
    llama = RUNTIME / "llama"
    llama.mkdir(exist_ok=True)
    for asset in release["assets"]:
        if "bin-win-cuda-12.4-x64.zip" not in asset["name"]:
            continue
        target = RUNTIME / asset["name"]
        digest = (asset.get("digest") or "").removeprefix("sha256:") or None
        download(asset["browser_download_url"], target, digest)
        with zipfile.ZipFile(target) as archive:
            archive.extractall(llama)
    model = get_json(f"https://huggingface.co/api/models/{MODEL_REPO}?blobs=true")
    model_revision = manifest.setdefault("model_revision", model["sha"])
    if model_revision != model["sha"]:
        model = get_json(
            f"https://huggingface.co/api/models/{MODEL_REPO}/revision/{model_revision}?blobs=true"
        )
    sibling = next(s for s in model["siblings"] if s["rfilename"] == MODEL_FILE)
    sha = sibling.get("lfs", {}).get("sha256")
    manifest["model_sha256"] = sha
    manifest["model_repo"] = MODEL_REPO
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    download(
        f"https://huggingface.co/{MODEL_REPO}/resolve/{model_revision}/{MODEL_FILE}",
        ROOT / "models" / MODEL_FILE,
        sha,
    )
    whisper = RUNTIME / "WhisperLive"
    if not whisper.exists():
        subprocess.run(
            [
                "git",
                "clone",
                "--depth",
                "1",
                "https://github.com/collabora/WhisperLive.git",
                str(whisper),
            ],
            check=True,
        )
    actual_commit = subprocess.check_output(
        ["git", "-C", str(whisper), "rev-parse", "HEAD"], text=True
    ).strip()
    if actual_commit != manifest["whisper_commit"]:
        if subprocess.check_output(
            ["git", "-C", str(whisper), "status", "--porcelain"], text=True
        ).strip():
            raise RuntimeError("WhisperLive checkout has local modifications")
        subprocess.run(
            [
                "git",
                "-C",
                str(whisper),
                "fetch",
                "--depth",
                "1",
                "origin",
                manifest["whisper_commit"],
            ],
            check=True,
        )
        subprocess.run(
            ["git", "-C", str(whisper), "checkout", "--detach", manifest["whisper_commit"]],
            check=True,
        )
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    from faster_whisper.utils import download_model

    download_model("large-v3-turbo")
    print("Local runtime downloaded; see runtime/manifest.json", flush=True)


if __name__ == "__main__":
    main()
