"""Run the upstream WhisperLive server on loopback with installed CUDA libraries."""

import os
import site
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "runtime" / "WhisperLive"))
dll_handles = []
if os.name == "nt":
    for package_root in site.getsitepackages():
        for folder in (Path(package_root) / "nvidia").glob("*/bin"):
            os.environ["PATH"] = str(folder) + os.pathsep + os.environ["PATH"]
            dll_handles.append(os.add_dll_directory(str(folder)))
    for dll in (ROOT / "runtime" / "llama").rglob("cublas64_12.dll"):
        os.environ["PATH"] = str(dll.parent) + os.pathsep + os.environ["PATH"]
        dll_handles.append(os.add_dll_directory(str(dll.parent)))

if __name__ == "__main__":
    import logging

    import torch
    from faster_whisper.utils import download_model
    from whisper_live.server import TranscriptionServer

    if not torch.cuda.is_available():
        raise RuntimeError("WhisperLive requires the configured CUDA PyTorch build; run setup.ps1")
    logging.getLogger("faster_whisper").setLevel(logging.WARNING)
    model_path = download_model("large-v3-turbo", local_files_only=True)

    server = TranscriptionServer()
    server.run(
        host="127.0.0.1",
        port=9090,
        backend="faster_whisper",
        faster_whisper_custom_model_path=model_path,
        max_clients=1,
        single_model=True,
        max_connection_time=10800,
    )
