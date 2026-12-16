"""Default loopback for Tailscale; --lan explicitly enables private-network access."""

import argparse
import os

import uvicorn

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--lan", action="store_true")
    parser.add_argument("--chat", action="store_true")
    args = parser.parse_args()
    if args.lan:
        os.environ["SS_LAN_ENABLED"] = "true"
    if args.chat:
        import run_whisper  # noqa: F401  # Register the same CUDA DLL paths as WhisperLive.

    from smartstudent.app import create_app

    uvicorn.run(
        lambda: create_app(live_chat=args.chat),
        factory=True,
        host="0.0.0.0" if args.lan else "127.0.0.1",
        port=8000,
        ws_max_size=1048576,
        access_log=False,
    )
