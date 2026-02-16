"""Playwright browser manager for scraping."""

import asyncio
import logging
import random
from contextlib import asynccontextmanager

from playwright.async_api import async_playwright, Page, Browser

logger = logging.getLogger(__name__)


class BrowserManager:
    """Singleton-ish async Playwright browser manager."""

    _playwright = None
    _browser: Browser | None = None

    @classmethod
    async def _ensure_browser(cls) -> Browser:
        if cls._browser is None or not cls._browser.is_connected():
            cls._playwright = await async_playwright().start()
            cls._browser = await cls._playwright.chromium.launch(
                headless=True,
                args=[
                    "--disable-blink-features=AutomationControlled",
                    "--no-sandbox",
                ],
            )
            logger.info("Browser launched")
        return cls._browser

    @classmethod
    @asynccontextmanager
    async def new_page(cls):
        browser = await cls._ensure_browser()
        context = await browser.new_context(
            viewport={"width": 1366, "height": 768},
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            locale="ru-RU",
        )
        page = await context.new_page()
        try:
            yield page
        finally:
            await page.close()
            await context.close()

    @classmethod
    async def close(cls):
        if cls._browser:
            await cls._browser.close()
            cls._browser = None
        if cls._playwright:
            await cls._playwright.stop()
            cls._playwright = None


async def human_delay(page: Page, lo: float = 1.0, hi: float = 3.0):
    """Random sleep to mimic human behaviour."""
    await asyncio.sleep(random.uniform(lo, hi))


async def human_scroll(page: Page, times: int = 2):
    """Scroll down like a human would."""
    for _ in range(times):
        await page.evaluate("window.scrollBy(0, window.innerHeight * 0.7)")
        await human_delay(page, 0.5, 1.5)
