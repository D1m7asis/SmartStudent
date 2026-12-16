"""Per-browser HTTPS tunnels for Jazz on a selected Windows interface."""

import asyncio
import base64
import ipaddress
import os
import re
import socket
import struct
import subprocess
from contextlib import asynccontextmanager


async def pipe(r, w):
    while chunk := await r.read(65536):
        w.write(chunk)
        await w.drain()


async def client(r, w, idx, ip):
    remote = None
    try:
        msg = await asyncio.wait_for(r.readuntil(b"\r\n\r\n"), 8)
        verb, dest, _ = msg.split(b"\r\n")[0].decode("ascii").split()
        host, port = dest.rsplit(":", 1)
        if (
            verb != "CONNECT"
            or port != "443"
            or not re.fullmatch(r"(?:[a-z0-9-]+\.)*salutejazz\.ru", host)
        ):
            return
        loop = asyncio.get_running_loop()
        targets = await loop.getaddrinfo(host, 443, family=socket.AF_INET, type=socket.SOCK_STREAM)
        for *_, addr in targets:
            if not ipaddress.ip_address(addr[0]).is_global:
                continue
            s = socket.socket()
            try:
                s.setblocking(False)
                # Windows IP_UNICAST_IF expects an interface index in network byte order.
                s.setsockopt(socket.IPPROTO_IP, 31, struct.pack("!I", idx))
                s.bind((ip, 0))
                await asyncio.wait_for(loop.sock_connect(s, addr), 6)
                peer, remote = await asyncio.open_connection(sock=s)
                break
            except OSError:
                s.close()
            except asyncio.CancelledError:
                s.close()
                raise
        if not remote:
            return
        w.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
        tasks = [asyncio.create_task(pipe(r, remote)), asyncio.create_task(pipe(peer, w))]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
    except (ValueError, OSError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
        return
    finally:
        w.close()
        if remote:
            remote.close()


def interface_address(alias):
    command = (
        "$a=Get-NetIPAddress -AddressFamily IPv4 -AddressState Preferred | "
        "Where-Object {$_.InterfaceAlias -eq $env:SS_JAZZ_INTERFACE} | Select-Object -First 1; "
        "if (!$a) {exit 1}; $a.InterfaceIndex; $a.IPAddress"
    )
    index, ip = subprocess.check_output(
        ["powershell.exe", "-NoProfile", "-Command", command],
        env={**os.environ, "SS_JAZZ_INTERFACE": alias},
        creationflags=subprocess.CREATE_NO_WINDOW,
        timeout=10,
        text=True,
    ).split()
    return int(index), ip


@asynccontextmanager
async def jazz_proxy(alias):
    idx, ip = await asyncio.to_thread(interface_address, alias)
    server = await asyncio.start_server(lambda r, w: client(r, w, idx, ip), "127.0.0.1", 0)
    async with server:
        port = server.sockets[0].getsockname()[1]
        pac = (
            'function FindProxyForURL(url,host){return (host=="salutejazz.ru" || '
            'dnsDomainIs(host,".salutejazz.ru"))?'
            f'"PROXY 127.0.0.1:{port}":"DIRECT";}}'
        )
        yield (
            "--proxy-pac-url=data:application/x-ns-proxy-autoconfig;base64,"
            + base64.b64encode(pac.encode()).decode()
        )
