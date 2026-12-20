"""Log in to Lidl Plus by hand in a browser and store the refresh token.

Lidl's login page changes often, so instead of automating it, this script only
opens the page and waits for the OAuth redirect at the end. The password is
typed directly into Lidl's page and never passes through this code.

The token is saved in iLidl's config file, so the `ilidl` CLI can use it too.
"""

import argparse
import re

from ilidl.auth import _build_auth_url, _exchange_code, _generate_pkce
from ilidl.config import Config
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

# After a successful login Lidl redirects to the app's custom URL scheme,
# with the one-time authorization code as a query parameter.
CALLBACK_PREFIX = "com.lidlplus.app://"


def wait_for_code(auth_url: str, timeout_minutes: int, channel: str | None) -> str:
    """Open the login page and return the authorization code, or "" if none came."""
    code = ""

    def check(url: str) -> None:
        nonlocal code
        if code or not url.startswith(CALLBACK_PREFIX):
            return
        match = re.search(r"[?&]code=([^&]+)", url)
        if match:
            code = match.group(1)

    with sync_playwright() as p:
        # channel=None uses Playwright's bundled Chromium; "chrome" or "msedge"
        # use the installed browser, which the login page accepts more reliably.
        browser = p.chromium.launch(
            headless=False,
            channel=channel,
            # You log in by hand in this window. Start it like a normal browser,
            # without the "controlled by automated software" mode, as the login page
            # rejects that mode.
            ignore_default_args=["--enable-automation"],
            args=["--disable-blink-features=AutomationControlled"],
        )
        page = browser.new_page()
        # The redirect can show up as a request or as a Location header,
        # depending on how the browser handles the unknown URL scheme.
        page.on("request", lambda request: check(request.url))
        page.on("response", lambda response: check(response.headers.get("location", "")))
        page.goto(auth_url)
        print("Log in in the browser window. It closes by itself when you are done.")

        waited_ms = 0
        while not code and waited_ms < timeout_minutes * 60_000:
            try:
                page.wait_for_timeout(500)
            except PlaywrightError:
                break  # browser window was closed by hand
            waited_ms += 500
        browser.close()

    return code


def main() -> None:
    parser = argparse.ArgumentParser(description="Log in to Lidl Plus and store the refresh token.")
    parser.add_argument("--country", default="DE")
    parser.add_argument("--language", default="de")
    parser.add_argument("--timeout", type=int, default=10, help="minutes to wait for the login")
    parser.add_argument(
        "--browser",
        choices=["chromium", "chrome", "msedge"],
        default="chromium",
        help="chromium is bundled with Playwright; chrome and msedge must be installed",
    )
    args = parser.parse_args()

    # PKCE: only this script knows the verifier, so an intercepted code is useless to others.
    verifier, challenge = _generate_pkce()
    auth_url = _build_auth_url(challenge, args.country, args.language)

    channel = None if args.browser == "chromium" else args.browser
    code = wait_for_code(auth_url, args.timeout, channel)
    if not code:
        raise SystemExit("No login code received. Was the login finished in the browser?")

    tokens = _exchange_code(code, verifier)

    config = Config()
    config.country = args.country.upper()
    config.language = args.language.lower()
    config.refresh_token = tokens["refresh_token"]
    config.save()
    print(f"Logged in. Refresh token saved to {config.path}")


if __name__ == "__main__":
    main()
