import asyncio

import httpx
from smartstudent.search import WebSearch


async def test_slow_page_does_not_discard_other_sources(monkeypatch):
    client_type = httpx.AsyncClient
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            json={
                "results": [
                    {"url": "https://fast.example", "title": "Fast source"},
                    {"url": "https://slow.example", "title": "Slow source"},
                ]
            },
        )
    )
    monkeypatch.setattr(
        "smartstudent.search.httpx.AsyncClient",
        lambda **kwargs: client_type(transport=transport, **kwargs),
    )
    monkeypatch.setattr("smartstudent.search.SEARCH_BUDGET_SECONDS", 0.05)
    cancelled = asyncio.Event()

    async def fetch(url):
        if "fast" in url:
            return url, "Verified page text"
        try:
            await asyncio.sleep(60)
        finally:
            cancelled.set()

    monkeypatch.setattr("smartstudent.search.fetch_public", fetch)
    sources, error = await WebSearch("http://searx.test").search("question")
    assert not error and len(sources) == 1
    assert sources[0]["url"] == "https://fast.example" and cancelled.is_set()


async def test_malformed_search_response_is_visible_failure(monkeypatch):
    client_type = httpx.AsyncClient
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=[]))
    monkeypatch.setattr(
        "smartstudent.search.httpx.AsyncClient",
        lambda **kwargs: client_type(transport=transport, **kwargs),
    )
    sources, error = await WebSearch("http://searx.test").search("question")
    assert not sources and error


async def test_invalid_result_does_not_leave_background_page_requests(monkeypatch):
    client_type = httpx.AsyncClient
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200, json={"results": [{"url": "https://fast.example"}, {"title": "Missing URL"}]}
        )
    )
    monkeypatch.setattr(
        "smartstudent.search.httpx.AsyncClient",
        lambda **kwargs: client_type(transport=transport, **kwargs),
    )
    fetched = []

    async def fetch(url):
        fetched.append(url)
        return url, "page"

    monkeypatch.setattr("smartstudent.search.fetch_public", fetch)
    sources, error = await WebSearch("http://searx.test").search("question")
    await asyncio.sleep(0)
    assert not sources and error and not fetched
