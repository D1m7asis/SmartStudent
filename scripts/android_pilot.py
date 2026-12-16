"""Provision a private emulator-only connection without putting secrets on the command line."""

import json
import os
import subprocess

from smartstudent.config import Settings

adb = os.path.expandvars(r"%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe")
device = os.environ.get("ANDROID_SERIAL", "emulator-5590")
package = "ru.smartstudent.app"
payload = json.dumps(
    {"url": "http://127.0.0.1:8000", "token": Settings().app_token.get_secret_value()}
).encode()
subprocess.run([adb, "-s", device, "reverse", "tcp:8000", "tcp:8000"], check=True)
subprocess.run([adb, "-s", device, "shell", "run-as", package, "mkdir", "-p", "files"], check=True)
subprocess.run(
    [adb, "-s", device, "shell", "run-as", package, "sh", "-c", "'cat > files/pilot.json'"],
    input=payload,
    check=True,
)
print("Private pilot configuration provisioned; token not printed.")
