"""Trình duyệt headless Playwright theo mô hình trendradar-main (vượt JS challenge & đọc DOM đã render)."""

from __future__ import annotations

import asyncio
import logging
import random
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, TypeVar

from app.config import settings

logger = logging.getLogger(__name__)
T = TypeVar("T")


@dataclass
class ScrapeContext:
    """Ngữ cảnh chạy cào dữ liệu: cô lập lỗi từng nguồn và nghỉ ngẫu nhiên giữa các request."""

    warnings: list[str] = field(default_factory=list)

    async def polite_pause(self, low: float = 1.5, high: float = 3.5) -> None:
        await asyncio.sleep(random.uniform(low, high))

    async def each(
        self,
        units: list[T],
        fetch: Callable[[T], Awaitable[Any]],
    ) -> list[Any]:
        results: list[Any] = []
        for unit in units:
            try:
                results.append(await fetch(unit))
            except Exception as exc:
                msg = f"{unit}: {type(exc).__name__}: {exc}"[:220]
                logger.warning("Unit scrape warning (%s)", msg)
                self.warnings.append(msg)
        return results


@dataclass
class RenderedPage:
    url: str
    html: str
    captured_json: list[dict[str, Any]] = field(default_factory=list)


async def fetch_rendered_page(
    url: str,
    wait_selector: str | None = None,
    settle_ms: int | None = None,
    capture_json_substrings: tuple[str, ...] = (),
) -> RenderedPage:
    """Mở trang bằng Chromium headless, chờ JS render xong và gom cả HTML lẫn JSON API nền."""
    from playwright.async_api import async_playwright

    wait_ms = settings.browser_timeout_ms
    settle = settle_ms if settle_ms is not None else settings.browser_settle_ms
    captured: list[dict[str, Any]] = []

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            headless=True,
            args=[
                "--no-sandbox",
                "--disable-setuid-sandbox",
                "--disable-dev-shm-usage",
                "--disable-blink-features=AutomationControlled",
            ],
        )
        context = await browser.new_context(
            locale="vi-VN",
            timezone_id=settings.timezone,
            viewport={"width": 1280, "height": 800},
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
        )
        page = await context.new_page()

        if capture_json_substrings:
            async def _on_response(resp) -> None:
                try:
                    resp_url = resp.url.lower()
                    if resp.status == 200 and any(sub in resp_url for sub in capture_json_substrings):
                        ctype = (resp.headers.get("content-type") or "").lower()
                        if "json" in ctype:
                            data = await resp.json()
                            captured.append({"url": resp.url, "data": data})
                except Exception:
                    pass

            page.on("response", _on_response)

        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=wait_ms)
            if wait_selector:
                try:
                    await page.wait_for_selector(wait_selector, state="attached", timeout=12000)
                except Exception:
                    pass
            await page.wait_for_timeout(settle)
            html = await page.content()
            return RenderedPage(url=url, html=html, captured_json=captured)
        finally:
            await context.close()
            await browser.close()
