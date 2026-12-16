"""Opt-in LAN discovery. Replies contain no token, course names or lecture contents."""

import asyncio
import ipaddress
import json
import socket

QUERY = b"SMARTSTUDENT_DISCOVER_V1"


def discovery_payload() -> dict:
    return {"service": "smartstudent", "protocol": 1, "name": socket.gethostname(), "port": 8000}


class DiscoveryProtocol(asyncio.DatagramProtocol):
    transport: asyncio.DatagramTransport

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data: bytes, addr: tuple) -> None:
        address = ipaddress.ip_address(addr[0])
        if data == QUERY and (
            address.is_private or address in ipaddress.ip_network("100.64.0.0/10")
        ):
            self.transport.sendto(json.dumps(discovery_payload()).encode(), addr)
