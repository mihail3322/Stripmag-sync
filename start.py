"""Запускает StripMag → Ozon Sync: Docker-контейнеры + браузер."""
import asyncio
import subprocess
import sys
import time

URL = "http://localhost:8020"
COMPOSE_PROJECT = "stripmag-ozon-sync"


def docker_up():
    """Поднимает docker-compose (postgres + app)."""
    print("[...] Поднимаю Docker-контейнеры...")
    result = subprocess.run(
        ["docker-compose", "up", "-d", "--build"],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        print("[ERR] docker-compose up failed:")
        print(result.stderr)
        sys.exit(1)
    print("[OK]  Контейнеры запущены")


def wait_for_app(timeout: int = 60):
    """Ждёт пока приложение ответит на HTTP."""
    import urllib.request
    import urllib.error

    print(f"[...] Жду готовность {URL} ...")
    start = time.time()
    while time.time() - start < timeout:
        try:
            urllib.request.urlopen(URL, timeout=3)
            print("[OK]  Приложение готово")
            return
        except (urllib.error.URLError, ConnectionError, OSError):
            time.sleep(1)
    print("[WARN] Таймаут ожидания приложения, открываю браузер всё равно...")


async def open_browser():
    """Открывает UI в Playwright браузере."""
    from playwright.async_api import async_playwright

    async with async_playwright() as pw:
        try:
            browser = await pw.chromium.launch(
                channel="chrome",
                headless=False,
                args=["--disable-blink-features=AutomationControlled"],
            )
        except Exception:
            browser = await pw.chromium.launch(
                headless=False,
                args=["--disable-blink-features=AutomationControlled"],
            )

        context = await browser.new_context(
            viewport={"width": 1400, "height": 900},
            locale="ru-RU",
        )
        page = await context.new_page()
        await page.goto(URL, timeout=30000)

        print(f"[OK]  Открыто: {URL}")
        print()
        print("  Нажмите Ctrl+C для закрытия.")
        print()

        try:
            while True:
                await asyncio.sleep(1)
        except KeyboardInterrupt:
            print("[...] Закрываю браузер...")
            await browser.close()

    print("[OK]  Браузер закрыт")


def main():
    print()
    print("=" * 50)
    print("  StripMag → Ozon Sync")
    print("=" * 50)
    print()

    docker_up()
    wait_for_app()

    print("[...] Запускаю браузер...")
    asyncio.run(open_browser())
    print("[OK]  Готово!")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n[OK]  Программа завершена")
