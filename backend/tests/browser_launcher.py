from playwright.sync_api import Browser, Error as BrowserError, Playwright


def launch_available_browser(playwright: Playwright) -> Browser | None:
    for options in ({"args": ["--no-sandbox"]}, {"channel": "msedge"}):
        try:
            return playwright.chromium.launch(**options)
        except BrowserError:
            continue

    return None
