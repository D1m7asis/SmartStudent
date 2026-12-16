import json
import os
import runpy
import subprocess
import time
from pathlib import Path

import httpx
import pytest
from smartstudent.desktop_runtime import DesktopRuntime, LauncherError


class Process:
    pid = 12345

    def __init__(self):
        self.code = None

    def poll(self):
        return self.code


@pytest.fixture
def desktop(tmp_path, settings, monkeypatch):
    settings.searxng_url = "http://127.0.0.1:8082"
    root = tmp_path / "Project with spaces"
    root.mkdir()
    monkeypatch.setenv("LOCALAPPDATA", str(root / "UserData"))
    for name in [
        ".venv/Scripts/python.exe",
        "runtime/llama/llama-server.exe",
        "models/Qwen3-4B-Instruct-2507-Q4_K_M.gguf",
    ]:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    messages = []
    manager = DesktopRuntime(root, settings, lambda *message: messages.append(message))
    state = {"api": False, "llm": False, "stt": False, "active": False, "version": "0.2.0"}
    calls = []

    def handler(request):
        calls.append(request)
        if request.url.path == "/health":
            assert request.headers["Authorization"] == "Bearer " + "t" * 40
            return httpx.Response(
                200 if state["api"] else 503, json={"status": "ok", "version": state["version"]}
            )
        if request.url.path == "/sessions":
            return httpx.Response(
                200, json=[{"id": "session", "ended": None}] if state["active"] else []
            )
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "qwen3-4b"}]})
        if request.url.path == "/discovery":
            return httpx.Response(404)
        if request.url.path == "/config":
            return httpx.Response(200, json={"engines": [{"name": "test"}]})
        return httpx.Response(200, json={})

    manager.client.close()
    manager.client = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(
        manager, "port_open", lambda port: state[{8000: "api", 8081: "llm", 9090: "stt"}[port]]
    )
    monkeypatch.setattr(
        manager,
        "identity",
        lambda port: {
            "ProcessId": 50,
            "CommandLine": {
                8000: "scripts/run_server.py",
                8081: "llama-server.exe",
                9090: "scripts/run_whisper.py",
            }[port],
        },
    )
    spawned = []

    def spawn(name, args):
        spawned.append((name, args))
        state[name] = True
        manager.owned[name] = Process()

    stopped = []

    def stop(process):
        stopped.append(process)
        process.code = 0

    monkeypatch.setattr(manager, "spawn", spawn)
    monkeypatch.setattr(manager, "stop_process", stop)
    monkeypatch.setattr(manager, "warm_stt", lambda: None)
    monkeypatch.setattr(
        manager, "configure_search", lambda enabled: manager.emit("search", "Test search")
    )

    def connection(lan):
        manager.address = "https://test.ts.net"
        manager.emit("address", manager.address)

    monkeypatch.setattr(manager, "configure_connection", connection)
    yield manager, state, spawned, stopped, messages, calls
    manager.client.close()


def test_cold_start_and_stop_own_processes(desktop):
    manager, state, spawned, stopped, messages, calls = desktop
    manager.start(False, False)
    assert [name for name, _ in spawned] == ["llm", "stt", "api"]
    assert all(isinstance(args, list) for _, args in spawned)
    assert "Project with spaces" in spawned[0][1][0]
    assert any(r.url.path == "/v1/chat/completions" for r in calls)
    assert messages[-1][0] == "overall" and messages[-1][1].startswith("Готово")
    manager.stop()
    assert len(stopped) == 3 and not manager.owned
    assert "t" * 40 not in (manager.runtime / "desktop.log").read_text(encoding="utf-8")


def test_repeat_start_reuses_running_services(desktop):
    manager, state, spawned, stopped, _, calls = desktop
    state.update(api=True, llm=True, stt=True)
    manager.start(False, False)
    manager.start(False, False)
    manager.stop()
    assert not spawned and not stopped
    assert not any(r.method == "POST" for r in calls)


def test_dead_api_is_restarted_without_restarting_models(desktop):
    manager, state, spawned, stopped, _, _ = desktop
    state.update(api=False, llm=True, stt=True)
    llm, stt, api = Process(), Process(), Process()
    api.code = 1
    manager.owned.update(llm=llm, stt=stt, api=api)
    manager.start(False, False)
    assert [name for name, _ in spawned] == ["api"]
    assert manager.owned["llm"] is llm and manager.owned["stt"] is stt
    assert not stopped


def test_failed_retry_does_not_stop_previously_owned_models(desktop, monkeypatch):
    manager, state, _, stopped, _, _ = desktop
    state.update(api=False, llm=True, stt=True)
    manager.owned.update(llm=Process(), stt=Process())
    monkeypatch.setattr(
        manager, "spawn", lambda *args: (_ for _ in ()).throw(OSError("failed API"))
    )
    with pytest.raises(OSError):
        manager.start(False, False)
    assert set(manager.owned) == {"llm", "stt"} and not stopped


def test_active_lecture_blocks_old_api_replacement(desktop, monkeypatch):
    manager, state, spawned, stopped, messages, _ = desktop
    state.update(api=True, llm=True, stt=True, active=True, version="0.1.0")
    monkeypatch.setattr(
        manager,
        "command",
        lambda *_args, **_kwargs: pytest.fail("No process control during a lecture"),
    )
    manager.start(False, False)
    assert not spawned and not stopped
    assert any("Идёт лекция" in message for _, message in messages)


def test_idle_old_api_is_replaced_before_startup(desktop, monkeypatch):
    manager, state, spawned, _, _, _ = desktop
    state.update(api=True, llm=True, stt=True, version="0.1.0")
    commands = []

    def command(args, **_kwargs):
        commands.append(args)
        state["api"] = False
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(manager, "command", command)
    monkeypatch.setattr(manager.cancel, "wait", lambda _: False)
    manager.start(False, False)
    assert commands == [["taskkill.exe", "/PID", "50", "/T", "/F"]]
    assert [name for name, _ in spawned] == ["api"]


def test_unknown_service_port_is_never_killed(desktop, monkeypatch):
    manager, state, spawned, stopped, _, _ = desktop
    state.update(api=True, llm=True, stt=True)
    monkeypatch.setattr(
        manager, "identity", lambda port: {"ProcessId": 9, "CommandLine": "other application"}
    )
    with pytest.raises(LauncherError, match="неизвестным"):
        manager.start(False, False)
    assert not spawned and not stopped


def test_partial_start_failure_rolls_back_only_created_components(desktop, monkeypatch):
    manager, state, spawned, stopped, _, _ = desktop
    original = manager.spawn

    def fail_api(name, args):
        if name == "api":
            raise OSError("synthetic failure")
        original(name, args)

    monkeypatch.setattr(manager, "spawn", fail_api)
    with pytest.raises(OSError):
        manager.start(False, False)
    assert len(stopped) == 2 and not manager.owned


def test_stop_during_optional_search_cleans_up_and_does_not_report_ready(desktop, monkeypatch):
    manager, _, _, stopped, messages, _ = desktop
    monkeypatch.setattr(manager, "configure_search", lambda enabled: manager.cancel.set())
    with pytest.raises(LauncherError, match="остановлен"):
        manager.start(False, True)
    assert len(stopped) == 3 and not manager.owned
    assert not any(message.startswith("Готово.") for _, message in messages)


def test_lan_requires_correctly_configured_existing_api(desktop):
    manager, state, spawned, stopped, _, _ = desktop
    state.update(api=True, llm=True, stt=True)
    with pytest.raises(LauncherError, match="без LAN"):
        manager.start(True, False)
    assert not spawned and not stopped


def test_failed_stop_does_not_claim_success(desktop, monkeypatch):
    manager, _, _, _, messages, _ = desktop
    manager.owned["llm"] = Process()
    monkeypatch.setattr(manager, "stop_process", lambda process: (_ for _ in ()).throw(OSError()))
    with pytest.raises(LauncherError, match="Не удалось остановить"):
        manager.stop()
    assert "llm" in manager.owned
    assert not any("окна остановлены" in message for _, message in messages)


def test_docker_timeout_still_attempts_desktop_start(desktop, monkeypatch):
    manager, _, _, _, messages, _ = desktop
    programs = manager.root / "Programs"
    desktop_exe = programs / "Docker/Docker/Docker Desktop.exe"
    desktop_exe.parent.mkdir(parents=True)
    desktop_exe.touch()
    monkeypatch.setenv("ProgramFiles", str(programs))
    monkeypatch.setattr("smartstudent.desktop_runtime.shutil.which", lambda _: "docker.exe")
    attempts = []

    def command(args, **_kwargs):
        attempts.append(args)
        if len(attempts) == 1:
            raise subprocess.TimeoutExpired(args, 4)
        return subprocess.CompletedProcess(args, 0, "", "")

    launched = []
    monkeypatch.setattr(manager, "command", command)
    monkeypatch.setattr(
        "smartstudent.desktop_runtime.subprocess.Popen",
        lambda args, **kwargs: launched.append(args),
    )
    DesktopRuntime.configure_search(manager, True)
    assert launched == [[str(desktop_exe)]]
    assert any("compose" in args for args in attempts)
    assert all(args[:3] == ["docker.exe", "--context", "desktop-linux"] for args in attempts)
    assert messages[-1] == ("search", "Готов · SearXNG")


def seed_docker_socket_failure(manager):
    base = Path(os.environ["LOCALAPPDATA"]) / "Docker"
    runtime = base / "run"
    runtime.mkdir(parents=True)
    (runtime / "dockerInference").touch()
    log = base / "log/host/com.docker.backend.exe.log"
    log.parent.mkdir(parents=True)
    log.write_text(
        "starting services: initializing Inference manager: dockerInference: The file cannot be accessed by the system."
    )
    disk = base / "wsl/disk/docker_data.vhdx"
    disk.parent.mkdir(parents=True)
    disk.write_bytes(b"existing-container-data")
    return base, runtime, disk


def test_recover_stale_sockets_preserves_data_and_runtime(desktop, monkeypatch):
    manager, _, _, _, _, _ = desktop
    base, runtime, disk = seed_docker_socket_failure(manager)
    commands = []

    def command(args, **kwargs):
        commands.append(args)
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(manager, "command", command)
    assert manager.recover_docker_sockets()
    assert runtime.is_dir() and not list(runtime.iterdir())
    assert len(list(base.glob("run.stale-*/dockerInference"))) == 1
    assert disk.read_bytes() == b"existing-container-data"
    assert commands[0] == ["wsl.exe", "--list", "--running", "--quiet"]
    assert len(commands) == 2 and commands[1][0] == "powershell.exe"


def test_recovery_does_not_touch_running_docker_vm(desktop, monkeypatch):
    manager, _, _, _, _, _ = desktop
    base, runtime, disk = seed_docker_socket_failure(manager)
    monkeypatch.setattr(
        manager,
        "command",
        lambda args, **kwargs: subprocess.CompletedProcess(
            args, 0, "d\x00o\x00c\x00k\x00e\x00r\x00-\x00d\x00e\x00s\x00k\x00t\x00o\x00p\x00", ""
        ),
    )
    assert not manager.recover_docker_sockets()
    assert (runtime / "dockerInference").exists() and not list(base.glob("run.stale-*"))
    assert disk.read_bytes() == b"existing-container-data"


def test_corrupt_socket_can_be_detected_without_stat(desktop, monkeypatch):
    manager, _, _, _, _, _ = desktop
    base, runtime, disk = seed_docker_socket_failure(manager)
    exists = Path.exists

    def broken_socket(path):
        if path.name == "dockerInference":
            raise OSError(1920, "The file cannot be accessed by the system")
        return exists(path)

    monkeypatch.setattr(Path, "exists", broken_socket)
    monkeypatch.setattr(
        manager, "command", lambda args, **kwargs: subprocess.CompletedProcess(args, 0, "", "")
    )
    assert manager.recover_docker_sockets()
    assert runtime.is_dir() and disk.read_bytes() == b"existing-container-data"


def test_search_is_not_ready_just_because_compose_exited_zero(desktop, monkeypatch):
    manager, _, _, _, messages, _ = desktop
    monkeypatch.setattr("smartstudent.desktop_runtime.shutil.which", lambda _: "docker.exe")
    monkeypatch.setattr(
        manager, "command", lambda args, **kwargs: subprocess.CompletedProcess(args, 0, "", "")
    )
    monkeypatch.setattr(manager, "search_ready", lambda: False)
    monkeypatch.setattr(
        manager,
        "wait",
        lambda *args: (_ for _ in ()).throw(LauncherError("SearXNG readiness timeout")),
    )
    DesktopRuntime.configure_search(manager, True)
    assert not any(message == "Готов · SearXNG" for _, message in messages)


@pytest.mark.skipif(os.name != "nt", reason="Native Windows Tk smoke test")
def test_native_window_buttons_are_responsive(desktop, monkeypatch):
    import tkinter as tk

    manager, _, _, _, _, _ = desktop
    module = runpy.run_path(
        str(Path(__file__).resolve().parents[1] / "scripts/desktop_launcher.py")
    )
    root = tk.Tk()
    root.withdraw()
    window = module["LauncherWindow"](root, manager)

    def start(*_):
        manager.report("overall", "Готово")
        manager.report("address", "https://test.ts.net")

    monkeypatch.setattr(manager, "start", start)
    try:
        window.start_button.invoke()
        deadline = time.monotonic() + 2
        while window.busy and time.monotonic() < deadline:
            root.update()
            time.sleep(0.01)
        assert not window.busy
        assert window.overall.get() == "Готово"
        assert window.address.get() == "https://test.ts.net"
        copied = []
        monkeypatch.setattr(root, "clipboard_clear", lambda: None)
        monkeypatch.setattr(root, "clipboard_append", copied.append)
        window.copy("test-clipboard-value")
        assert copied == ["test-clipboard-value"]
        failed = Process()
        failed.code = 1
        manager.owned["api"] = failed
        window.pump()
        assert "Сервер остановился" in window.overall.get()
        assert "Не работает" in window.components["api"].get()
        manager.owned.clear()
        saved = json.loads((manager.runtime / "desktop-settings.json").read_text())
        assert set(saved) == {"lan", "search"}
    finally:
        for timer in root.tk.call("after", "info"):
            root.after_cancel(timer)
        root.destroy()
