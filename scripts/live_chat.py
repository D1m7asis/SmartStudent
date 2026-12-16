"""Local client for a running SmartStudent -Chat lecture."""

import argparse
import base64
import json
import re
import sys
import time
from pathlib import Path

import httpx
from smartstudent.config import Settings


def listen(client: httpx.Client, session: str, seconds: int) -> dict:
    deadline = time.monotonic() + seconds
    while True:
        remaining = max(0.0, deadline - time.monotonic())
        response = client.get("/chat/next", params={"session": session, "wait": min(25, remaining)})
        response.raise_for_status()
        result = response.json()
        session = result.get("session", session)
        if result["state"] in ("ready", "ended") or time.monotonic() >= deadline:
            return result
        if result["state"] == "idle":
            time.sleep(min(1, remaining))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    receive = commands.add_parser("next")
    receive.add_argument("--session", default="")
    receive.add_argument("--timeout", type=int, default=90)
    search = commands.add_parser("search", help="Read a search query from stdin")
    search.add_argument("id")
    search.add_argument("kind", choices=["materials", "web", "google"])
    reply = commands.add_parser("reply", help="Read a JSON reply from stdin")
    reply.add_argument("id")
    reply.add_argument("--image", type=Path, help="Attach a local PNG, JPEG or WebP (up to 8 MiB)")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    headers = {"Authorization": "Bearer " + Settings().app_token.get_secret_value()}
    with httpx.Client(
        base_url="http://127.0.0.1:8000", headers=headers, trust_env=False, timeout=60
    ) as client:
        if args.action == "next":
            result = listen(client, args.session, args.timeout)
        else:
            if not re.fullmatch("[0-9a-f]{32}", args.id):
                parser.error("Invalid request ID")
            text = sys.stdin.buffer.read().decode("utf-8-sig").strip()
            body = (
                {"kind": args.kind, "query": text} if args.action == "search" else json.loads(text)
            )
            if args.action == "reply" and args.image:
                if not args.image.is_file() or args.image.stat().st_size > 8 * 1024 * 1024:
                    parser.error("Expected a local image up to 8 MiB")
                body["image"] = base64.b64encode(args.image.read_bytes()).decode("ascii")
            response = client.post(f"/chat/{args.id}/{args.action}", json=body)
            response.raise_for_status()
            result = response.json()
        print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except httpx.HTTPStatusError as exc:
        raise SystemExit(
            f"SmartStudent HTTP {exc.response.status_code}. Check -Chat and request ID."
        ) from None
    except httpx.HTTPError:
        raise SystemExit(
            "SmartStudent unavailable on loopback. Check scripts/start.ps1 -Chat."
        ) from None
