"""
session_manager.py — Handles Playwright browser session: login, save, restore, expiry detection.

MyOperator login flow:
  Step 1 → Enter ID (email / phone)
  Step 2 → Enter Password
  Step 3 → Enter OTP (manual — no way to automate this)

The script fills ID + password automatically, then PAUSES and prompts you
to type the OTP in the terminal. After successful login, the session is
saved to storage.json for all future headless runs.
"""

import os
from http.cookies import SimpleCookie
import time
from typing import Optional

from playwright.sync_api import BrowserContext, Page, sync_playwright

from logger_config import get_logger

log = get_logger()

STORAGE_FILE = "storage.json"
LOGIN_URL = "https://in.app.myoperator.com/users/login"
CALL_LOGS_URL = "https://in.app.myoperator.com/logs"
LOGIN_INDICATORS = ["/login", "/signin", "/auth", "/otp"]
SESSION_COOKIE_NAME_ENV = "MYOPERATOR_SESSION_COOKIE_NAME"
SESSION_ID_ENV = "MYOPERATOR_SESSION_ID"
COOKIE_HEADER_ENV = "MYOPERATOR_COOKIE_HEADER"
SESSION_COOKIE_DOMAIN_ENV = "MYOPERATOR_SESSION_COOKIE_DOMAIN"
DEFAULT_SESSION_COOKIE_NAME = "ci_session"
DEFAULT_SESSION_COOKIE_DOMAIN = "in.app.myoperator.com"


# ──────────────────────────────────────────────────────────────────────────────
# Internal helpers
# ──────────────────────────────────────────────────────────────────────────────

def _is_login_page(page: Page) -> bool:
    """Return True if current URL looks like a login/auth/otp page."""
    url = page.url.lower()
    return any(ind in url for ind in LOGIN_INDICATORS)


def has_session_cookie_env() -> bool:
    """Return True when a MyOperator session cookie was supplied via .env."""
    return bool(os.getenv(COOKIE_HEADER_ENV) or os.getenv(SESSION_ID_ENV))


def _cookie_header_to_storage(cookie_header: str, domain: str) -> dict:
    """Convert a copied browser Cookie header into Playwright storage_state."""
    if cookie_header.lower().startswith("cookie:"):
        cookie_header = cookie_header.split(":", 1)[1].strip()

    cookies = []

    for part in cookie_header.split(";"):
        part = part.strip()
        if not part or "=" not in part:
            continue
        name, value = part.split("=", 1)
        name = name.strip()
        value = value.strip()
        if not name:
            continue
        cookies.append({
            "name": name,
            "value": value,
            "domain": domain,
            "path": "/",
            "secure": True,
            "httpOnly": False,
            "sameSite": "Lax",
        })

    return {"cookies": cookies, "origins": []}


def _read_raw_env_value(name: str, env_file: str = ".env") -> str:
    """Read an env value without interpolation so Cookie headers keep '$' chars."""
    if not os.path.exists(env_file):
        return ""

    with open(env_file, "r", encoding="utf-8") as f:
        for line in f:
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            if not stripped.startswith(f"{name}="):
                continue

            value = stripped.split("=", 1)[1].strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
                value = value[1:-1]
            return value

    return ""


def session_storage_from_env() -> Optional[dict]:
    """
    Build a Playwright storage_state dict from .env session values.

    Supported options:
      MO_COOKIE_HEADER="cookie1=value1; cookie2=value2"
      or
      MO_SESSION_COOKIE_NAME=ci_session
      MO_SESSION_ID=the_cookie_value
    """
    domain = os.getenv(SESSION_COOKIE_DOMAIN_ENV,
                       DEFAULT_SESSION_COOKIE_DOMAIN)
    cookie_header = os.getenv(COOKIE_HEADER_ENV, "").strip()
    raw_cookie_header = _read_raw_env_value(COOKIE_HEADER_ENV)
    if len(raw_cookie_header) > len(cookie_header):
        cookie_header = raw_cookie_header

    session_id = os.getenv(SESSION_ID_ENV, "").strip()
    cookie_name = os.getenv(SESSION_COOKIE_NAME_ENV,
                            DEFAULT_SESSION_COOKIE_NAME).strip()

    if cookie_header:
        if "=" not in cookie_header:
            session_id = session_id or cookie_header
        else:
            if cookie_header.lower().startswith("cookie:"):
                cookie_header = cookie_header.split(":", 1)[1].strip()

        storage = _cookie_header_to_storage(cookie_header, domain)
        if storage["cookies"]:
            return storage
        log.warning(
            f"{COOKIE_HEADER_ENV} is set but no cookies could be parsed. "
            f"Trying {SESSION_ID_ENV} fallback.")

    if not session_id:
        return None

    return {
        "cookies": [{
            "name": cookie_name,
            "value": session_id,
            "domain": domain,
            "path": "/",
            "secure": True,
            "httpOnly": True,
            "sameSite": "Lax",
        }],
        "origins": [],
    }


def save_session_from_env(path: str = STORAGE_FILE) -> bool:
    """Persist .env session cookie values into a Playwright storage_state file."""
    storage = session_storage_from_env()
    if not storage:
        return False
    import json
    with open(path, "w", encoding="utf-8") as f:
        json.dump(storage, f, indent=2)
    log.info(f"✔ MyOperator session created from .env and saved to '{path}'.")
    return True


def _try_fill_credentials(page: Page, username: str, password: str) -> bool:
    """
    Fill ID and password fields automatically.
    Returns True if both fields were found and filled.
    The OTP step is intentionally NOT automated — handled separately.
    """
    try:
        # ── ID / Username field ───────────────────────────────────────────────
        id_selectors = [
            'input[type="email"]',
            'input[name="email"]',
            'input[name="phone"]',
            'input[name="mobile"]',
            'input[name="username"]',
            'input[type="text"]',
        ]
        id_input = None
        for sel in id_selectors:
            try:
                id_input = page.wait_for_selector(
                    sel, timeout=500, state="visible")
                if id_input:
                    log.debug(f"Found ID field with selector: {sel}")
                    break
            except Exception:
                continue

        if not id_input:
            log.warning("Could not find ID/email field.")
            return False

        id_input.click()
        id_input.fill("")
        id_input.type(username, delay=60)
        log.info("✔ Filled username/ID field.")

        # Some sites show password only after clicking Next
        next_selectors = [
            'button:has-text("Next")',
            'button:has-text("Continue")',
            'button[type="submit"]:not([data-otp])',
        ]
        for sel in next_selectors:
            try:
                btn = page.query_selector(sel)
                if btn and btn.is_visible():
                    btn.click()
                    log.debug("Clicked Next/Continue after username.")
                    page.wait_for_timeout(1500)
                    break
            except Exception:
                continue

        # ── Password field ────────────────────────────────────────────────────
        pass_selectors = [
            'input[type="password"]',
            'input[name="password"]',
        ]
        pass_input = None
        for sel in pass_selectors:
            try:
                pass_input = page.wait_for_selector(
                    sel, timeout=500, state="visible")
                if pass_input:
                    log.debug(f"Found password field with selector: {sel}")
                    break
            except Exception:
                continue

        if not pass_input:
            log.warning("Could not find password field.")
            return False

        pass_input.click()
        pass_input.fill("")
        pass_input.type(password, delay=60)
        log.info("✔ Filled password field.")

        # ── Submit login form ─────────────────────────────────────────────────
        submit_selectors = [
            'button[type="submit"]',
            'input[type="submit"]',
            'button:has-text("Login")',
            'button:has-text("Sign in")',
            'button:has-text("Log in")',
            'button:has-text("Send OTP")',
        ]
        for sel in submit_selectors:
            try:
                btn = page.query_selector(sel)
                if btn and btn.is_visible():
                    btn.click()
                    log.debug(f"Clicked submit button: {sel}")
                    break
            except Exception:
                continue

        return True

    except Exception as e:
        log.error(f"Error during credential fill: {e}")
        return False


def _wait_for_otp_and_complete(page: Page, timeout_seconds: int = 120) -> bool:
    """
    After credentials are submitted, MyOperator shows an OTP screen.
    Prompts the user to enter the OTP in the terminal, types it into
    the browser, and waits for successful login.

    Returns True if login completed successfully.
    """
    print("\n" + "=" * 60)
    print("  OTP STEP — MyOperator sent an OTP to your registered")
    print("  mobile number or email.")
    print("=" * 60)

    otp = input("  >> Enter the OTP here and press ENTER: ").strip()

    if not otp:
        log.warning("No OTP entered — waiting for manual browser completion.")
        print("  No OTP entered. Please complete login manually in the browser.")
        print("  Press ENTER here once you are fully logged in…")
        input("  >> Press ENTER after logging in: ")
        return not _is_login_page(page)

    # Type OTP into browser
    otp_selectors = [
        'input[type="number"]',
        'input[name="otp"]',
        'input[name="code"]',
        'input[placeholder*="otp" i]',
        'input[placeholder*="code" i]',
        'input[maxlength="6"]',
        'input[maxlength="4"]',
        '.otp-input',
        '#otp',
    ]

    otp_input = None
    for sel in otp_selectors:
        try:
            otp_input = page.wait_for_selector(
                sel, timeout=3000, state="visible")
            if otp_input:
                log.debug(f"Found OTP field: {sel}")
                break
        except Exception:
            continue

    if otp_input:
        otp_input.click()
        otp_input.fill("")
        otp_input.type(otp, delay=80)
        log.info("✔ OTP entered in browser.")

        # Submit OTP
        submit_selectors = [
            'button[type="submit"]',
            'button:has-text("Verify")',
            'button:has-text("Submit")',
            'button:has-text("Confirm")',
            'button:has-text("Login")',
        ]
        for sel in submit_selectors:
            try:
                btn = page.query_selector(sel)
                if btn and btn.is_visible():
                    btn.click()
                    log.debug(f"Clicked OTP submit: {sel}")
                    break
            except Exception:
                continue
    else:
        # OTP field not auto-detected — fall back to manual
        log.warning("OTP input field not found automatically.")
        print("\n  Could not find OTP field automatically.")
        print(f"  Please type '{otp}' in the browser OTP field and submit.")
        print("  Press ENTER here once you are fully logged in…")
        input("  >> Press ENTER after logging in: ")

    # Wait for navigation away from OTP/login page
    try:
        page.wait_for_url(
            lambda url: not any(ind in url.lower()
                                for ind in LOGIN_INDICATORS),
            timeout=timeout_seconds * 1000,
        )
        log.info("✔ OTP verified — successfully logged in.")
        return True
    except Exception:
        # Check one more time
        time.sleep(2)
        if not _is_login_page(page):
            log.info("✔ Login completed (detected by URL check).")
            return True
        log.error("Login did not complete after OTP. Check the browser window.")
        return False


# ──────────────────────────────────────────────────────────────────────────────
# Public API
# ──────────────────────────────────────────────────────────────────────────────

def manual_login(username: Optional[str] = None, password: Optional[str] = None) -> None:
    """
    Open a HEADED browser for first-time login.

    Full flow:
      1. Fills ID + password automatically (if credentials provided in .env)
      2. Pauses and prompts user to enter OTP in the terminal
      3. Types OTP into browser and submits
      4. Saves authenticated session to storage.json

    Run via:  python monitor.py --login
    """
    log.info("Starting login session (headed browser)…")

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, slow_mo=80)
        context = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1280, "height": 800},
        )
        page = context.new_page()

        page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=30_000)
        log.info(f"Opened MyOperator login page: {LOGIN_URL}")

        logged_in = False

        if username and password:
            log.info("Filling ID and password automatically…")
            filled = _try_fill_credentials(page, username, password)

            if filled:
                # Wait for OTP screen to appear
                page.wait_for_timeout(2000)
                logged_in = _wait_for_otp_and_complete(page)
            else:
                log.warning(
                    "Auto-fill failed — please log in manually in the browser.")

        if not logged_in:
            # Pure manual fallback
            print("\n" + "=" * 60)
            print("  MANUAL LOGIN REQUIRED")
            print("  Please complete the full login (ID → Password → OTP)")
            print("  in the browser window that just opened.")
            print("=" * 60)
            input("\n  >> Press ENTER here once you are fully logged in: ")

        # Save session to disk
        context.storage_state(path=STORAGE_FILE)
        log.info(f"✔ Session saved to '{STORAGE_FILE}'.")
        log.info(
            "You can now run 'python monitor.py' for headless background monitoring.")

        browser.close()


def create_context(playwright_instance, headless: bool = True) -> BrowserContext:
    """
    Create a Playwright browser context, restoring saved session if available.
    """
    browser = playwright_instance.chromium.launch(
        headless=headless,
        args=["--disable-blink-features=AutomationControlled"],
    )

    env_storage = session_storage_from_env()

    if env_storage:
        log.info("Restoring MyOperator session from .env session cookie…")
        context = browser.new_context(
            storage_state=env_storage,
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1280, "height": 800},
        )
    elif os.path.exists(STORAGE_FILE):
        log.info(f"Restoring MyOperator session from '{STORAGE_FILE}'…")
        context = browser.new_context(
            storage_state=STORAGE_FILE,
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1280, "height": 800},
        )
    else:
        log.warning(
            f"No session file at '{STORAGE_FILE}'. Run with --login first.")
        context = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1280, "height": 800},
        )

    return context


def is_session_valid(page: Page, timeout: int = 15_000) -> bool:
    """
    Navigate to call logs and check if still authenticated.
    Returns True if on the real logs page, False if redirected to login/OTP.
    """
    try:
        page.goto(CALL_LOGS_URL, wait_until="domcontentloaded", timeout=timeout)
        time.sleep(2)
        result = not _is_login_page(page)
        if result:
            log.debug("MyOperator session: valid ✔")
        else:
            log.warning("MyOperator session: EXPIRED — need re-login.")
        return result
    except Exception as e:
        log.error(f"Session validation error: {e}")
        return False


def ensure_authenticated(
    page: Page,
    username: Optional[str] = None,
    password: Optional[str] = None,
    context: Optional[BrowserContext] = None,
) -> bool:
    """
    Validate session. If expired and credentials available, attempts re-login.
    Because MyOperator requires OTP, re-login opens a headed browser for OTP entry.
    Returns True if authenticated.
    """
    if is_session_valid(page):
        return True

    log.warning("Session expired. Need to re-login (OTP required)…")

    if not username or not password:
        log.critical(
            "Session expired but MO_USERNAME / MO_PASSWORD not set in .env. "
            "Please run: python monitor.py --login"
        )
        return False

    # OTP-required re-login: must open a headed browser temporarily
    log.info("Opening headed browser for OTP re-login…")
    manual_login(username=username, password=password)

    # Reload session state into current context
    if context and os.path.exists(STORAGE_FILE):
        try:
            # No direct reload API; session_manager relies on restart
            context.add_cookies([])
        except Exception:
            pass

    return is_session_valid(page)
