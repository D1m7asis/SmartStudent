"""A disposable guest browser for one phone-requested meeting."""

import asyncio
import re
import secrets
import time
from contextlib import AsyncExitStack
from urllib.parse import unquote, urlsplit

from .engine import Lecture
from .jazz_proxy import jazz_proxy

JAZZ = "salutejazz.ru"
HOSTS = {
    JAZZ,
    "telemost.yandex.ru",
    "telemost.yandex.com",
    "telemost.360.yandex.ru",
    "telemost.360.yandex.com",
}
NAME = "SmartStudent"
WAIT = re.compile(
    "ожидайте|ожидание допуска|организатор разрешит|запрос отправлен|ожидаем подтверждения", re.I
)


def allowed(url):
    parts = urlsplit(url)
    return parts.scheme == "https" and parts.netloc in HOSTS


def room(page):
    return next(
        (frame for frame in page.frames if frame != page.main_frame and allowed(frame.url)), None
    )


def jazz_leave(page):
    return page.locator(
        '[data-testid="endButton"], [data-testid="leaveConf"], [data-testid="leaveButton"], [data-testid="leaveCall"], '
        'button[aria-label*="Покинуть"], button[aria-label*="Выйти"], '
        'button[aria-label*="Завершить звонок"]'
    )


async def enter_jazz(page, url, notify):
    from playwright.async_api import TimeoutError as BrowserTimeout

    deadline = time.monotonic() + 65
    submitted = waiting = False
    password = unquote(urlsplit(url).query.removeprefix("psw="))
    name = page.get_by_test_id("name")
    join = page.get_by_test_id("joinConf")
    while time.monotonic() < deadline:
        await asyncio.sleep(0.4)
        if not page.url.startswith("https://salutejazz.ru/"):
            return "Требуется вход в SaluteJazz"
        try:
            dismiss = page.get_by_role(
                "button", name=re.compile("^(Позже|Понятно|Не сейчас)$")
            ).last
            if await dismiss.is_visible():
                await dismiss.click(timeout=1200)
                continue
            if await page.get_by_text(
                re.compile(
                    "неверный пароль|неправильный пароль|встреча не найдена|встреча завершена|отклонил запрос|доступ запрещён",
                    re.I,
                )
            ).first.is_visible():
                return "Jazz недоступен. Проверь ссылку с паролем и допуск"
            if await page.get_by_text(WAIT).first.is_visible():
                if not waiting:
                    notify("Жду допуска организатора Jazz")
                    deadline = time.monotonic() + 300
                    waiting = True
                continue
            if submitted and not await join.is_visible():
                if (
                    await jazz_leave(page).count()
                    or await page.get_by_test_id("micButton").is_visible()
                ):
                    return ""
                continue
            if not submitted and await name.is_visible() and await join.is_visible():
                await name.fill(NAME, timeout=2000)
                field = page.get_by_test_id("pass")
                if await field.is_visible() and not await field.input_value():
                    if not password:
                        return "Вставь полную ссылку Jazz с паролем"
                    await field.fill(password, timeout=2000)
                if await name.input_value() == NAME and await join.is_enabled():
                    await join.click(timeout=2000)
                    submitted = True
        except BrowserTimeout:
            continue
    return "Нет допуска в Jazz" if waiting else "Не удалось войти в Jazz"


async def enter(page, notify):
    from playwright.async_api import TimeoutError as BrowserTimeout

    deadline = time.monotonic() + 60
    waiting = False
    submitted = False
    while time.monotonic() < deadline:
        await asyncio.sleep(0.5)
        if not allowed(page.url):
            return "Требуется вход в Яндекс"
        web = page.get_by_role("button", name="Продолжить в браузере", exact=True).first
        if await web.is_visible():
            await web.click(timeout=5000)
            continue
        frame = room(page)
        if not frame:
            continue
        if await frame.get_by_role("button", name="Выйти из встречи").count():
            return ""
        if await frame.get_by_text(WAIT).first.is_visible():
            if not waiting:
                notify("Жду допуска организатора")
                deadline = time.monotonic() + 300
                waiting = True
            continue
        if await frame.get_by_text(
            re.compile(
                "встреча завершена|звонок завершён|отказано в доступе|отклонил запрос|встреча не найдена",
                re.I,
            )
        ).first.is_visible():
            return "Встреча недоступна"
        warning = frame.get_by_text(re.compile("Включить (звук|видео) не удалось")).first
        if (
            await warning.is_visible()
            or await frame.get_by_role("button", name="Понятно").last.is_visible()
        ):
            await frame.get_by_role("button", name="Понятно").last.click(timeout=4000)
            continue
        name = frame.locator("input:visible")
        join = frame.get_by_role("button", name="Подключиться", exact=True)
        if not submitted and await name.count() == 1 and await join.is_visible():
            await name.fill(NAME)
            if await name.input_value() == NAME and await join.is_enabled():
                try:
                    await join.click(timeout=1500)
                except BrowserTimeout:
                    # The browser device warning may appear after the name field.
                    if await frame.get_by_role("button", name="Понятно").last.is_visible():
                        continue
                    raise
                submitted = True
    return "Нет допуска" if waiting else "Не удалось войти гостем"


async def run_browser(url, sid, base, notify, jazz_interface=""):
    from playwright.async_api import async_playwright

    title = "SmartStudent-" + secrets.token_hex(12)
    jazz = urlsplit(url).netloc == JAZZ
    async with async_playwright() as pw, AsyncExitStack() as stack:
        flags = []
        if jazz and jazz_interface:
            pac = await stack.enter_async_context(jazz_proxy(jazz_interface))
            flags = [pac, "--disable-quic"]
        browser = await pw.chromium.launch(
            channel="chrome",
            headless=True,
            ignore_default_args=["--mute-audio"],
            args=[
                "--auto-select-tab-capture-source-by-title=" + title,
                "--enable-usermedia-screen-capturing",
                "--autoplay-policy=no-user-gesture-required",
                "--disable-background-timer-throttling",
                *flags,
            ],
        )
        try:
            context = await browser.new_context(
                locale="ru-RU", permissions=[], viewport={"width": 1280, "height": 720}
            )
            guest = await context.new_page()
            await guest.goto(url, wait_until="domcontentloaded", timeout=25000)
            reason = await enter_jazz(guest, url, notify) if jazz else await enter(guest, notify)
            if reason:
                return reason
            notify("Подключаю звук")
            await guest.evaluate("(name)=>document.title=name", title)
            capture = await context.new_page()
            await capture.goto(base + "/capture", timeout=10000)
            await capture.wait_for_function("id=>session===id", arg=sid, timeout=8000)
            await capture.locator("button").click(timeout=5000)
            await capture.wait_for_function(
                "()=>document.querySelector('#status').textContent.includes('поступает')",
                timeout=65000,
            )
            absent = 0
            while True:
                await asyncio.sleep(2)
                if (
                    guest.is_closed()
                    or not allowed(guest.url)
                    or not await capture.evaluate("!!active")
                ):
                    break
                if jazz:
                    if urlsplit(guest.url).netloc != JAZZ:
                        break
                    if (
                        await guest.get_by_test_id("joinConf").is_visible()
                        or await guest.get_by_text(
                            re.compile(
                                "Встреча завершена|Вы покинули встречу|Вернуться во встречу", re.I
                            )
                        ).first.is_visible()
                    ):
                        break
                    continue
                frame = room(guest)
                leave = (
                    frame
                    and await frame.get_by_role(
                        "button", name="Выйти из встречи", include_hidden=True
                    ).count()
                )
                absent = 0 if leave else absent + 1
                if absent >= 6:
                    break
            return "Встреча отключена"
        finally:
            await browser.close()


async def connect(lecture: Lecture, url: str, base: str):
    def notify(message):
        if not lecture.closed:
            lecture.emit("capture", {"pending": True, "message": message}, lecture.id + "-capture")

    result = "Встреча отключена"
    try:
        result = await run_browser(url, lecture.id, base, notify, lecture.settings.jazz_interface)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        result = "Нет Playwright на ПК" if isinstance(exc, ImportError) else "Сбой входа или звука"
    finally:
        if not lecture.closed and not lecture.tab_active:
            lecture.emit("capture", {"message": result}, lecture.id + "-capture")
