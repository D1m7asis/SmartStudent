"""Transcribe lecture videos locally, in bounded resumable windows."""

import argparse
import os
import site
import subprocess
from pathlib import Path

import numpy as np
from smartstudent.stt import clean_transcript


def timestamp(t):
    seconds = int(t)
    return f"{seconds // 3600:02}:{seconds // 60 % 60:02}:{seconds % 60:02}"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    handles = []
    if os.name == "nt":
        for root in site.getsitepackages():
            for folder in (Path(root) / "nvidia").glob("*/bin"):
                os.environ["PATH"] = str(folder) + os.pathsep + os.environ["PATH"]
                handles.append(os.add_dll_directory(str(folder)))
    from faster_whisper import BatchedInferencePipeline, WhisperModel

    model = BatchedInferencePipeline(
        WhisperModel("large-v3-turbo", device="cuda", compute_type="float16", local_files_only=True)
    )
    args.output.mkdir(parents=True, exist_ok=True)
    for video in sorted(args.folder.rglob("*.mp4")):
        length = float(
            subprocess.check_output(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-show_entries",
                    "format=duration",
                    "-of",
                    "csv=p=0",
                    str(video),
                ]
            )
        )
        cache = args.output / (".parts-" + video.name)
        cache.mkdir(exist_ok=True)
        parts = []
        for offset in range(0, int(length + 0.999), 300):
            dest = cache / f"{offset:06}.txt"
            if not dest.exists():
                pcm = subprocess.check_output(
                    [
                        "ffmpeg",
                        "-nostdin",
                        "-v",
                        "error",
                        "-ss",
                        str(offset),
                        "-i",
                        str(video),
                        "-t",
                        "300",
                        "-vn",
                        "-ac",
                        "1",
                        "-ar",
                        "16000",
                        "-f",
                        "s16le",
                        "-",
                    ]
                )
                audio = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768
                lines = []
                if len(audio):
                    segments, _ = model.transcribe(
                        audio, language="ru", batch_size=6, beam_size=3, vad_filter=True
                    )
                    for segment in segments:
                        text = clean_transcript(segment.text)
                        if text:
                            lines.append(f"[{timestamp(segment.start + offset)}] {text}")
                dest.write_text("\n".join(lines), encoding="utf-8")
            parts.append(dest.read_text(encoding="utf-8"))
            print(video.name, offset, len(parts[-1]), flush=True)
        (args.output / (video.name + ".txt")).write_text(
            video.name + "\n" + "\n".join(parts), encoding="utf-8"
        )


if __name__ == "__main__":
    main()
