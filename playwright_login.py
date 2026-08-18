"""
Standalone Playwright script: log into the Amadeus Nevio UAT app.

The app's "Simple Auth" login (Name / Email / Office / Role) accepts dummy
data with no validation -- confirmed directly against the live environment.
This script fills it in and leaves the browser open so you can continue
manually (e.g. to do a real flight search for record_manual.py), or closes
it immediately with --close.

Run:
    py -3 playwright_login.py
    py -3 playwright_login.py --name "Jane Doe" --office "AB12"
    py -3 playwright_login.py --headless --close

The actual fill/submit logic lives in server/engine/browser_agent.py's
login() (also used by record_manual.py and the live-crawl pipeline) --
this script is a thin, standalone runner around it, not a second copy.
"""
import argparse
import asyncio
import os
import sys

sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from playwright.async_api import async_playwright

from server.engine import browser_agent

APP_URL = "https://app-aai-uat-wapp-neu-01.azurewebsites.net/"

DUMMY_NAME = "QA Tester"
DUMMY_EMAIL = "qa.tester@example.com"
DUMMY_OFFICE = "TEST01"
DUMMY_ROLE = "Agent"


async def main():
    parser = argparse.ArgumentParser(description="Log into the Nevio UAT app with dummy Simple Auth data.")
    parser.add_argument("--url", default=APP_URL)
    parser.add_argument("--name", default=DUMMY_NAME)
    parser.add_argument("--email", default=DUMMY_EMAIL)
    parser.add_argument("--office", default=DUMMY_OFFICE)
    parser.add_argument("--role", default=DUMMY_ROLE, choices=["Agent", "Admin"])
    parser.add_argument("--headless", action="store_true", help="run without a visible window")
    parser.add_argument("--close", action="store_true", help="close the browser immediately after login")
    args = parser.parse_args()

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=args.headless, args=["--start-maximized"])
        context = await browser.new_context(no_viewport=True)
        page = await context.new_page()

        print(f"Opening {args.url} ...")
        await page.goto(args.url, wait_until="domcontentloaded", timeout=30000)
        await browser_agent.settle(page)

        print(f"Logging in as name={args.name!r} email={args.email!r} office={args.office!r} role={args.role!r} ...")
        result = await browser_agent.login(page, args.name, args.email, args.office, args.role)

        if result["ok"]:
            print(f"Login succeeded. Current URL: {page.url}")
        else:
            print(f"Login problem: {result['error']}")
            print(f"Current URL: {page.url}")

        if args.close:
            await browser.close()
            return 0 if result["ok"] else 1

        print("\nBrowser left open for you to continue manually. Press Ctrl+C here to close it.")
        try:
            await asyncio.sleep(6 * 3600)
        except (KeyboardInterrupt, asyncio.CancelledError):
            pass
        await browser.close()
        return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
