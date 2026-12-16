"""Windows desktop startup; reuse healthy services and own only processes we create."""

import asyncio
import json
import os
import shutil
import socket
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path

import httpx

from .config import Settings
from .llm import Models
from .schemas import Analysis
from .stt import WhisperStream

APP_VERSION = "0.2.0"


class LauncherError(RuntimeError):
    pass


def hidden_options() -> dict:
    if os.name != "nt":
        return {}
    info = subprocess.STARTUPINFO()
    info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    info.wShowWindow = 0
    return {"creationflags": subprocess.CREATE_NO_WINDOW, "startupinfo": info}


class DesktopRuntime:
    def __init__(self, root: Path, settings: Settings, report: Callable[[str, str], None]):
        self.root, self.settings, self.report = root, settings, report
        self.runtime = root / "runtime"
        self.runtime.mkdir(exist_ok=True)
        self.python = root / ".venv/Scripts/python.exe"
        self.client = httpx.Client(timeout=3, trust_env=False)
        self.owned: dict[str, subprocess.Popen] = {}
        self.cancel = threading.Event()
        self.operation = threading.Lock()
        self.address = ""

    def emit(self, component: str, message: str) -> None:
        self.report(component, message)
        with (self.runtime / "desktop.log").open("a", encoding="utf-8") as output:
            output.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {component}: {message}\n")

    def command(self, args: list[str], timeout: float = 10) -> subprocess.CompletedProcess:
        return subprocess.run(
            args,
            cwd=self.root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            **hidden_options(),
        )

    def api(self, path: str, method: str = "GET") -> httpx.Response:
        return self.client.request(
            method,
            "http://127.0.0.1:8000" + path,
            headers={"Authorization": "Bearer " + self.settings.app_token.get_secret_value()},
        )

    def health(self) -> dict | None:
        try:
            response = self.api("/health")
            response.raise_for_status()
            value = response.json()
            return value if value.get("status") == "ok" else None
        except (httpx.HTTPError, ValueError, TypeError):
            return None

    @staticmethod
    def port_open(port: int) -> bool:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.4):
                return True
        except OSError:
            return False

    def wait(self, ready: Callable[[], bool], timeout: float, component: str) -> None:
        deadline = time.monotonic() + timeout
        while not ready():
            if self.cancel.wait(0.5):
                raise LauncherError("Запуск остановлен")
            if time.monotonic() > deadline:
                raise LauncherError(f"{component}: время ожидания истекло. Откройте журнал.")
            process = self.owned.get(component)
            if process and process.poll() is not None:
                raise LauncherError(f"{component}: процесс завершился. Откройте журнал.")

    def spawn(self, component: str, args: list[str]) -> None:
        if self.cancel.is_set():
            raise LauncherError("Запуск остановлен")
        with (
            (self.runtime / f"desktop-{component}.out.log").open("w", encoding="utf-8") as out,
            (self.runtime / f"desktop-{component}.err.log").open("w", encoding="utf-8") as err,
        ):
            self.owned[component] = subprocess.Popen(
                args, cwd=self.root, stdout=out, stderr=err, **hidden_options()
            )

    def identity(self, port: int) -> dict:
        # Only numeric constants, never tokens or user text, enter this PowerShell expression.
        script = (
            f"$c=Get-NetTCPConnection -LocalPort {int(port)} -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1; "
            "if($c){Get-CimInstance Win32_Process -Filter ('ProcessId = '+$c.OwningProcess) | "
            "Select-Object ProcessId,CommandLine | ConvertTo-Json -Compress}"
        )
        result = self.command(["powershell.exe", "-NoProfile", "-Command", script])
        return json.loads(result.stdout) if result.returncode == 0 and result.stdout.strip() else {}

    def stop_process(self, process: subprocess.Popen) -> None:
        if process.poll() is None:
            if os.name == "nt":
                self.command(["taskkill.exe", "/PID", str(process.pid), "/T", "/F"])
            else:
                process.terminate()
            process.wait(timeout=10)

    def refresh_old_api(self, health: dict) -> bool:
        if health.get("version") == APP_VERSION:
            return True
        response = self.api("/sessions")
        response.raise_for_status()
        if any(s.get("ended") is None for s in response.json()):
            self.emit(
                "api", "Идёт лекция: используем работающий сервер, обновление после остановки"
            )
            return True
        identity = self.identity(8000)
        command = identity.get("CommandLine", "")
        if not identity.get("ProcessId") or not (
            "run_server.py" in command or "uvicorn smartstudent.app:create_app" in command
        ):
            raise LauncherError(
                "Сервер старой версии. Не удалось безопасно определить его процесс."
            )
        # Recheck immediately before replacing only the authenticated, idle application API.
        if any(s.get("ended") is None for s in self.api("/sessions").json()):
            self.emit("api", "Лекция началась: обновление отложено")
            return True
        self.emit("api", "Обновляю остановленный сервер до текущей версии…")
        result = self.command(["taskkill.exe", "/PID", str(int(identity["ProcessId"])), "/T", "/F"])
        if result.returncode:
            raise LauncherError(
                "Не удалось обновить сервер. Закройте его прежнее окно и повторите запуск."
            )
        self.wait(lambda: not self.port_open(8000), 10, "api")
        # An older start.ps1 may now release its own model processes in finally.
        if self.cancel.wait(2):
            raise LauncherError("Запуск остановлен")
        return False

    def llm_ready(self) -> bool:
        try:
            response = self.client.get(self.settings.local_llm_url.rstrip("/") + "/models")
            return response.is_success and any(
                m.get("id") == self.settings.local_model for m in response.json().get("data", [])
            )
        except (httpx.HTTPError, ValueError, TypeError):
            return False

    def warm_llm(self) -> None:
        response = self.client.post(
            self.settings.local_llm_url.rstrip("/") + "/chat/completions",
            json={
                "model": self.settings.local_model,
                "max_tokens": 150,
                "messages": Models.messages(
                    "Определи тип фразы", {"new": "Что такое ключ?"}, Analysis
                ),
                "response_format": {"type": "json_object", "schema": Analysis.model_json_schema()},
            },
            timeout=120,
        )
        response.raise_for_status()

    def warm_stt(self) -> None:
        async def warm():
            async def ignore(_):
                pass

            stream = WhisperStream(self.settings.stt_url, self.settings.stt_model, ignore)
            try:
                await stream.start()
            finally:
                await stream.close()

        asyncio.run(warm())

    def start(self, lan: bool, search: bool) -> None:
        if not self.operation.acquire(blocking=False):
            raise LauncherError("Запуск уже выполняется")
        self.cancel.clear()
        for name, process in list(self.owned.items()):
            if process.poll() is not None:
                self.owned.pop(name, None)
        previous_owned = dict(self.owned)
        try:
            self.emit("overall", "Проверяю компоненты…")
            if not self.python.is_file():
                raise LauncherError(
                    "Нет Python-окружения. Выполните scripts/setup.ps1 -DownloadModels один раз."
                )
            existing = self.health()
            if existing:
                existing = existing if self.refresh_old_api(existing) else None
            if not existing and self.port_open(8000):
                raise LauncherError(
                    "Порт 8000 занят или токен не совпадает. Другой процесс не остановлен."
                )
            if existing:
                response = self.client.get("http://127.0.0.1:8000/discovery")
                if response.is_success != lan:
                    raise LauncherError(
                        "Работающий сервер использует другой режим подключения (без LAN или с LAN). Нажмите «Остановить» перед сменой режима."
                    )

            new_llm = not self.port_open(8081)
            if new_llm:
                binary = next((self.root / "runtime/llama").rglob("llama-server.exe"), None)
                model = self.root / "models/Qwen3-4B-Instruct-2507-Q4_K_M.gguf"
                if not binary or not model.is_file():
                    raise LauncherError(
                        "Модель не найдена. Выполните scripts/setup.ps1 -DownloadModels один раз."
                    )
                self.emit("llm", "Загружаю Qwen на видеокарту…")
                self.spawn(
                    "llm",
                    [
                        str(binary),
                        "-m",
                        str(model),
                        "--alias",
                        self.settings.local_model,
                        "-c",
                        "8192",
                        "-ngl",
                        "99",
                        "--parallel",
                        "1",
                        "--host",
                        "127.0.0.1",
                        "--port",
                        "8081",
                    ],
                )
            else:
                identity = self.identity(8081)
                if "llama-server" not in identity.get("CommandLine", ""):
                    raise LauncherError("Порт 8081 занят неизвестным процессом; он не изменён.")

            new_stt = not self.port_open(9090)
            if new_stt:
                self.emit("stt", "Запускаю Whisper…")
                self.spawn("stt", [str(self.python), "scripts/run_whisper.py"])
            else:
                if "run_whisper.py" not in self.identity(9090).get("CommandLine", ""):
                    raise LauncherError("Порт 9090 занят неизвестным процессом; он не изменён.")
            self.wait(self.llm_ready, 120, "llm")
            if new_llm:
                self.warm_llm()
            self.emit("llm", "Готова" + (" · уже работала" if not new_llm else " · прогрета"))
            self.wait(lambda: self.port_open(9090), 120, "stt")
            if new_stt:
                self.emit("stt", "Прогреваю распознавание…")
                self.warm_stt()
            self.emit("stt", "Готов" + (" · уже работал" if not new_stt else " · прогрет"))
            if not existing:
                self.emit("api", "Запускаю сервер…")
                self.spawn(
                    "api", [str(self.python), "scripts/run_server.py"] + (["--lan"] if lan else [])
                )
                self.wait(lambda: self.health() is not None, 30, "api")
            self.emit("api", "Готов" + (" · уже работал" if existing else ""))
            self.address = ""
            self.configure_connection(lan)
            if self.cancel.is_set():
                raise LauncherError("Запуск остановлен")
            self.emit("overall", "ПК готов. Проверяю интернет-поиск…")
            self.configure_search(search)
            if self.cancel.is_set():
                raise LauncherError("Запуск остановлен")
            self.emit(
                "overall",
                "Готово. Можно начинать лекцию на телефоне."
                if self.address
                else "ПК готов. Завершите настройку подключения ниже.",
            )
        except Exception as exc:
            self.emit(
                "overall",
                str(exc)
                if isinstance(exc, LauncherError)
                else f"Ошибка запуска ({type(exc).__name__}). Откройте журнал.",
            )
            created = {
                name
                for name, process in self.owned.items()
                if previous_owned.get(name) is not process
            }
            self.stop_owned(only=created)
            raise
        finally:
            self.operation.release()

    def recover_docker_sockets(self) -> bool:
        """Repair only the observed stale-socket crash with Docker's VM already stopped."""
        base = Path(os.environ.get("LOCALAPPDATA", "")) / "Docker"
        log = base / "log/host/com.docker.backend.exe.log"
        runtime = base / "run"
        # A corrupt AF_UNIX reparse point raises WinError 1920 even on exists().
        # Enumerate its directory entry without dereferencing the socket itself.
        if (
            not log.is_file()
            or not runtime.is_dir()
            or not any(entry.name == "dockerInference" for entry in runtime.iterdir())
        ):
            return False
        with log.open("rb") as source:
            source.seek(max(0, log.stat().st_size - 65536))
            tail = source.read().decode("utf-8", errors="replace")
        if not any(
            "initializing Inference manager" in line and "The file cannot be accessed" in line
            for line in tail.splitlines()
        ):
            return False
        running = self.command(["wsl.exe", "--list", "--running", "--quiet"], timeout=10)
        if running.returncode or "docker-desktop" in running.stdout.replace("\x00", "").lower():
            return False
        base = base.resolve()
        if runtime.is_symlink() or runtime.is_junction() or runtime.resolve().parent != base:
            raise LauncherError(
                "Неожиданный путь Docker runtime; автоматическое восстановление отменено"
            )
        self.emit("search", "Восстанавливаю зависшие служебные сокеты Docker…")
        script = "$base=(Join-Path $env:ProgramFiles 'Docker\\Docker\\'); $filter={ $_.Name -in @('Docker Desktop.exe','com.docker.backend.exe') -and $_.ExecutablePath -and $_.ExecutablePath.StartsWith($base,[StringComparison]::OrdinalIgnoreCase) }; Get-CimInstance Win32_Process | Where-Object $filter | ForEach-Object {Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue}; if(Get-CimInstance Win32_Process | Where-Object $filter){exit 1}"
        result = self.command(["powershell.exe", "-NoProfile", "-Command", script], timeout=20)
        if result.returncode:
            raise LauncherError("Не удалось остановить зависшие процессы Docker")
        preserved = base / ("run.stale-" + str(time.time_ns()))
        if preserved.resolve().parent != base:
            raise LauncherError("Небезопасный путь резервной копии Docker runtime")
        runtime.rename(preserved)
        runtime.mkdir()
        return True

    def search_ready(self) -> bool:
        try:
            response = self.client.get(self.settings.searxng_url.rstrip("/") + "/config", timeout=2)
            return response.is_success and bool(response.json().get("engines"))
        except (httpx.HTTPError, httpx.InvalidURL, ValueError, AttributeError):
            return False

    def configure_search(self, enabled: bool) -> None:
        if not enabled or not self.settings.searxng_url:
            self.emit("search", "Автозапуск отключён")
            return
        try:
            docker = shutil.which("docker")
            if not docker:
                self.emit("search", "Docker не установлен · локальные ответы работают")
                return
            self.emit("search", "Проверяю Docker…")
            local_docker = [docker, "--context", "desktop-linux"]

            def docker_ready() -> bool:
                try:
                    return (
                        self.command(
                            local_docker + ["info", "--format", "{{.ServerVersion}}"], timeout=4
                        ).returncode
                        == 0
                    )
                except subprocess.SubprocessError:
                    return False

            if not docker_ready():
                desktop = (
                    Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
                    / "Docker/Docker/Docker Desktop.exe"
                )
                if not desktop.is_file():
                    self.emit("search", "Docker Desktop недоступен · локальные ответы работают")
                    return
                self.recover_docker_sockets()
                subprocess.Popen([str(desktop)], **hidden_options())
                self.emit("search", "Ожидаю Docker Desktop…")
                self.wait(
                    docker_ready,
                    120,
                    "search",
                )
            result = self.command(
                local_docker
                + ["compose", "--env-file", ".env", "-f", "deploy/compose.yaml", "up", "-d"],
                timeout=180,
            )
            if result.returncode:
                raise LauncherError("SearXNG не запустился")
            self.emit("search", "Проверяю готовность SearXNG…")
            self.wait(self.search_ready, 30, "search")
            self.emit("search", "Готов · SearXNG")
        except (OSError, subprocess.SubprocessError, LauncherError):
            self.emit("search", "Недоступен · лекция и локальные ответы работают")

    def configure_connection(self, lan: bool) -> None:
        if lan:
            result = self.command(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-Command",
                    r"Get-NetIPAddress -AddressFamily IPv4 | Where-Object {$_.IPAddress -match '^(10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[01])\.)' -and $_.InterfaceAlias -notmatch 'WSL|vEthernet|Docker|Hyper-V|VMware|VirtualBox|Loopback'} | Sort-Object @{Expression={if($_.IPAddress -like '192.168.*'){0}elseif($_.IPAddress -like '10.*'){1}else{2}}} | Select-Object -ExpandProperty IPAddress",
                ]
            )
            addresses = result.stdout.strip().splitlines()
            if not addresses:
                self.emit("connection", "Нет подходящего LAN-адреса. Используйте Tailscale.")
                return
            self.address = "http://" + addresses[0].strip() + ":8000"
            self.emit("connection", "LAN включён · нужен доступ через брандмауэр")
            self.emit("address", self.address)
            return
        tailscale = (
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Tailscale/tailscale.exe"
        )
        if not tailscale.is_file():
            self.emit("connection", "Установите Tailscale или выберите LAN")
            return
        try:
            result = self.command([str(tailscale), "status", "--json"])
            status = json.loads(result.stdout) if result.stdout.strip() else {}
            if status.get("BackendState") != "Running":
                self.emit("connection", "Войдите в Tailscale на ПК и телефоне")
                return
            name = status.get("Self", {}).get("DNSName", "").rstrip(".")
            if not name:
                raise LauncherError("Нет адреса Tailscale")
            result = self.command([str(tailscale), "serve", "--bg", "http://127.0.0.1:8000"])
            if result.returncode:
                self.emit("connection", "Включите HTTPS / Serve в настройках Tailscale")
                return
            self.address = "https://" + name
            self.emit("address", self.address)
            try:
                response = self.client.get(
                    self.address + "/health",
                    headers={
                        "Authorization": "Bearer " + self.settings.app_token.get_secret_value()
                    },
                    timeout=4,
                )
                response.raise_for_status()
                self.emit("connection", "Tailscale готов · HTTPS проверен")
            except httpx.HTTPError:
                self.emit("connection", "Tailscale включён · проверьте адрес с телефона")
        except (OSError, subprocess.SubprocessError, ValueError, LauncherError):
            self.emit("connection", "Tailscale недоступен · проверьте вход и подключение")

    def stop_owned(self, only: set[str] | None = None) -> None:
        # Never stop pre-existing model processes, Docker Desktop, or Tailscale.
        selected = set(self.owned) if only is None else only
        if "api" in selected and "api" in self.owned and self.owned["api"].poll() is None:
            try:
                response = self.api("/sessions")
                response.raise_for_status()
                for session in response.json():
                    if session.get("ended") is None:
                        self.api(f"/sessions/{session['id']}/stop", "POST")
            except (httpx.HTTPError, ValueError, TypeError):
                pass
        for component in ("api", "stt", "llm"):
            if component not in selected:
                continue
            process = self.owned.get(component)
            if process:
                try:
                    self.stop_process(process)
                    self.owned.pop(component, None)
                    self.emit(component, "Остановлен этим окном")
                except (OSError, subprocess.SubprocessError):
                    self.emit(component, "Не удалось остановить процесс; проверьте журнал")

    def stop(self) -> None:
        self.cancel.set()
        with self.operation:
            self.stop_owned()
            if self.owned:
                raise LauncherError("Не удалось остановить все компоненты; повторите остановку")
            self.emit("overall", "Компоненты этого окна остановлены")
