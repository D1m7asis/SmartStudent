import asyncio
import ipaddress
import socket
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup

SEARCH_BUDGET_SECONDS = 8.0


async def public_addresses(host: str, port: int) -> list[str]:
    addresses = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    result = list({str(item[4][0]) for item in addresses})
    if not result or any(not ipaddress.ip_address(ip).is_global for ip in result):
        raise ValueError("Non-public address")
    return result


async def fetch_public(url: str) -> tuple[str, str]:
    """Resolve, validate and pin each hop; disable proxies and automatic redirects."""
    async with httpx.AsyncClient(trust_env=False, timeout=4) as client:
        for _ in range(4):
            parsed = urlsplit(url)
            if (
                parsed.scheme not in ("http", "https")
                or not parsed.hostname
                or parsed.username
                or parsed.password
            ):
                raise ValueError("Invalid public URL")
            port = parsed.port or (443 if parsed.scheme == "https" else 80)
            if port not in (80, 443):
                raise ValueError("Unsupported port")
            addresses = await public_addresses(parsed.hostname, port)
            target = httpx.URL(url).copy_with(host=addresses[0])
            async with client.stream(
                "GET",
                target,
                headers={"Host": parsed.netloc},
                extensions={"sni_hostname": parsed.hostname},
            ) as response:
                if response.is_redirect:
                    url = urljoin(url, response.headers["location"])
                    continue
                response.raise_for_status()
                content_type = response.headers.get("content-type", "")
                if "text/html" not in content_type and "text/plain" not in content_type:
                    raise ValueError("Unsupported web content")
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > 1_000_000:
                        raise ValueError("Web page too large")
                soup = BeautifulSoup(bytes(body), "html.parser")
                for tag in soup(["script", "style", "nav", "footer"]):
                    tag.decompose()
                return url, soup.get_text(" ", strip=True)[:12000]
    raise ValueError("Too many redirects")


class WebSearch:
    def __init__(self, url: str):
        self.url = url.rstrip("/")

    async def search(self, query: str, *, google: bool = False) -> tuple[list[dict], str]:
        if not self.url:
            return [], "Интернет-поиск отключён"
        started = asyncio.get_running_loop().time()
        try:
            async with asyncio.timeout(4):
                async with httpx.AsyncClient(timeout=4, trust_env=False) as client:
                    response = await client.get(
                        self.url + "/search",
                        params={
                            "q": query[:400],
                            "format": "json",
                            "language": "ru",
                            "safesearch": 1,
                            **({"engines": "google"} if google else {}),
                        },
                    )
                    response.raise_for_status()
                    payload = response.json()
                    results = payload.get("results", [])[:3]
                    if google and not results and payload.get("unresponsive_engines"):
                        return [], "Google недоступен через SearXNG. Попробуйте общий веб-поиск."
            urls = [result["url"] for result in results]
            tasks = [asyncio.create_task(fetch_public(url)) for url in urls]
            sources = []
            if tasks:
                try:
                    remaining = max(
                        0, SEARCH_BUDGET_SECONDS - (asyncio.get_running_loop().time() - started)
                    )
                    done, _ = await asyncio.wait(tasks, timeout=remaining)
                    for i, (result, task) in enumerate(zip(results, tasks, strict=True)):
                        if task not in done or task.cancelled() or task.exception() is not None:
                            continue
                        url, text = task.result()
                        sources.append(
                            {
                                "id": f"web-{i}",
                                "kind": "web",
                                "title": result.get("title", url),
                                "url": url,
                                "text": text[:4500],
                            }
                        )
                finally:
                    for task in tasks:
                        if not task.done():
                            task.cancel()
                    await asyncio.gather(*tasks, return_exceptions=True)
            return sources, "" if sources else "Подтверждённые веб-страницы не получены"
        except (TimeoutError, httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
            return [], "Интернет-поиск недоступен; ответ по доступному контексту"
