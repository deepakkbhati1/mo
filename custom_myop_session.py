"""
MyOperator session management — login, save, restore.
Handles phone + OTP login with manual OTP entry.
"""

import os
import json
from http.cookies import SimpleCookie
import time
from typing import Optional

from playwright.sync_api import BrowserContext, Page, sync_playwright
from custom_logger import get_logger

log = get_logger()

MYOP_STORAGE_FILE = "myop_session.json"
MYOP_LOGIN_URL = "https://in.app.myoperator.com/users/login"
MYOP_LOGS_URL = "https://in.app.myoperator.com/logs"
LOGIN_INDICATORS = ["/login", "/signin", "/auth", "/otp"]
MYOP_SESSION_COOKIE_NAME_ENV = "MYOPERATOR_SESSION_COOKIE_NAME"
MYOP_SESSION_ID_ENV = "MYOPERATOR_SESSION_ID"
MYOP_COOKIE_HEADER_ENV = "MYOPERATOR_COOKIE_HEADER"
MYOP_AUTH_BEARER_ENV = "MYOPERATOR_AUTH_BEARER"
MYOP_SESSION_COOKIE_DOMAIN_ENV = "MYOPERATOR_SESSION_COOKIE_DOMAIN"
DEFAULT_MYOP_SESSION_COOKIE_NAME = "ci_session"
DEFAULT_MYOP_SESSION_COOKIE_DOMAIN = "in.app.myoperator.com"


def is_login_page(page: Page) -> bool:
    """Check if current page is a login/auth page."""
    url = page.url.lower()
    return any(ind in url for ind in LOGIN_INDICATORS)


def has_session_cookie_env() -> bool:
    """Return True when a MyOperator session cookie was supplied via .env."""
    return bool(os.getenv(MYOP_COOKIE_HEADER_ENV) or os.getenv(MYOP_SESSION_ID_ENV))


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


def _add_access_token_cookie(storage: dict, token: str, domain: str) -> dict:
    token = (token or "").strip()
    if token.lower().startswith("bearer "):
        token = token.split(None, 1)[1].strip()
    if not token:
        return storage

    cookies = storage.setdefault("cookies", [])
    cookies[:] = [cookie for cookie in cookies if cookie.get("name") != "access_token"]
    cookies.append({
        "name": "access_token",
        "value": token,
        "domain": domain,
        "path": "/",
        "secure": True,
        "httpOnly": False,
        "sameSite": "Lax",
    })
    return storage


def _read_raw_env_value(name: str, env_file: str = ".env") -> str:
    """Read an env value without interpolation so Cookie headers keep '$' chars."""
    if not os.path.exists(env_file):
        return ""

    with open(env_file, "r", encoding="utf-8") as f:
        lines = list(f)

    for idx, line in enumerate(lines):
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            if not stripped.startswith(f"{name}="):
                continue

            value = stripped.split("=", 1)[1].strip()
            if value.startswith(("'", '"')):
                quote = value[0]
                parts = [value]
                while not parts[-1].endswith(quote) and idx + len(parts) < len(lines):
                    parts.append(lines[idx + len(parts)].strip())
                value = "\n".join(parts).strip()

            if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
                value = value[1:-1]
            return value

    return ""


def session_storage_from_env() -> Optional[dict]:
    """
    Build a Playwright storage_state dict from copied MyOperator session values.

    Supported .env options:
      MYOPERATOR_COOKIE_HEADER="cookie1=value1; cookie2=value2"
      or
      MYOPERATOR_SESSION_COOKIE_NAME=ci_session
      MYOPERATOR_SESSION_ID=the_cookie_value
    """
    domain = os.getenv(
        MYOP_SESSION_COOKIE_DOMAIN_ENV,
        DEFAULT_MYOP_SESSION_COOKIE_DOMAIN,
    )
    cookie_header = os.getenv(MYOP_COOKIE_HEADER_ENV, "").strip()
    raw_cookie_header = _read_raw_env_value(MYOP_COOKIE_HEADER_ENV)
    if len(raw_cookie_header) > len(cookie_header):
        cookie_header = raw_cookie_header

    bearer_token = os.getenv(MYOP_AUTH_BEARER_ENV, "").strip()
    raw_bearer_token = _read_raw_env_value(MYOP_AUTH_BEARER_ENV)
    if len(raw_bearer_token) > len(bearer_token):
        bearer_token = raw_bearer_token

    session_id = os.getenv(MYOP_SESSION_ID_ENV, "").strip()
    cookie_name = os.getenv(
        MYOP_SESSION_COOKIE_NAME_ENV,
        DEFAULT_MYOP_SESSION_COOKIE_NAME,
    ).strip()

    if cookie_header:
        if "=" not in cookie_header:
            session_id = session_id or cookie_header
        else:
            if cookie_header.lower().startswith("cookie:"):
                cookie_header = cookie_header.split(":", 1)[1].strip()

        storage = _cookie_header_to_storage(cookie_header, domain)
        if bearer_token:
            _add_access_token_cookie(storage, bearer_token, domain)
        if storage["cookies"]:
            return storage
        log.warning(
            f"{MYOP_COOKIE_HEADER_ENV} is set but no cookies could be parsed. "
            f"Trying {MYOP_SESSION_ID_ENV} fallback.")

    if not session_id:
        return None

    storage = {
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
    if bearer_token:
        _add_access_token_cookie(storage, bearer_token, domain)
    return storage


def save_session_from_env(path: str = MYOP_STORAGE_FILE) -> bool:
    """Persist .env session cookie values into a Playwright storage_state file."""
    storage = session_storage_from_env()
    if not storage:
        return False

    with open(path, "w", encoding="utf-8") as f:
        json.dump(storage, f, indent=2)
    log.info(f"MyOperator session created from .env and saved to {path}")
    return True


def fill_credentials(page: Page, phone: str, password: str) -> bool:
    """
    Fill phone and password fields automatically.
    Returns True if both filled successfully.
    """
    try:
        # Try phone/mobile field
        phone_selectors = [
            'input[type="tel"]',
            'input[type="number"]',
            'input[name="phone"]',
            'input[name="mobile"]',
            'input[placeholder*="phone" i]',
            'input[placeholder*="mobile" i]',
            'input[placeholder*="number" i]',
            'input[type="text"]',
        ]

        phone_found = False
        for selector in phone_selectors:
            try:
                phone_input = page.query_selector(selector)
                if phone_input:
                    phone_input.fill(phone)
                    phone_found = True
                    log.debug(
                        f"✓ Filled phone field using selector: {selector}")
                    break
            except Exception:
                continue

        if not phone_found:
            log.warning("Could not find phone field")
            return False

        page.wait_for_timeout(500)

        # Try password field
        password_selectors = [
            'input[type="password"]',
            'input[name="password"]',
            'input[name="pwd"]',
            'input[placeholder*="password" i]',
        ]

        password_found = False
        for selector in password_selectors:
            try:
                pwd_input = page.query_selector(selector)
                if pwd_input:
                    pwd_input.fill(password)
                    password_found = True
                    log.debug(
                        f"✓ Filled password field using selector: {selector}")
                    break
            except Exception:
                continue

        if not password_found:
            log.warning("Could not find password field")
            return False

        # Try to find and click submit button
        submit_selectors = [
            'button[type="submit"]',
            'button:has-text("Login")',
            'button:has-text("Sign In")',
            'button:has-text("Continue")',
            '.btn-primary',
            '[class*="submit"]',
        ]

        for selector in submit_selectors:
            try:
                submit_btn = page.query_selector(selector)
                if submit_btn:
                    submit_btn.click()
                    log.debug(f"✓ Clicked submit button")
                    break
            except Exception:
                continue

        return True

    except Exception as e:
        log.error(f"Error filling credentials: {e}")
        return False


def manual_login(phone: Optional[str] = None, password: Optional[str] = None, headless: bool = False) -> Optional[str]:
    """
    Perform manual login with OTP.
    Uses provided credentials if available, otherwise prompts the user.
    Returns storage path if successful.
    """
    log.info("Starting manual MyOperator login (headed browser)...")
    log.info("You will need to enter the OTP manually.")

    if not phone or not password:
        phone = input("Enter MyOperator phone: ").strip()
        password = input("Enter MyOperator password: ").strip()

    if not phone or not password:
        log.error("Phone and password required.")
        return None

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)  # Headed for manual OTP
        context = browser.new_context()
        page = context.new_page()

        try:
            log.info(f"Navigating to {MYOP_LOGIN_URL}")
            page.goto(MYOP_LOGIN_URL,
                      wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(1500)

            # Fill credentials
            if not fill_credentials(page, phone, password):
                log.error("Failed to fill credentials")
                browser.close()
                return None

            page.wait_for_timeout(2000)

            # Wait for OTP page and prompt user
            log.warning("\n" + "="*60)
            log.warning("⚠️  OTP ENTRY REQUIRED")
            log.warning("="*60)
            log.warning("The browser is open on the OTP page.")
            log.warning(
                "Please enter the OTP code you received via SMS/Email.")
            log.warning("Once you've successfully logged in, come back here.")
            log.warning("="*60 + "\n")

            input("Press ENTER after you've logged in...")

            # Wait for navigation to logs page
            page.wait_for_url("**/logs**", timeout=30000)

            # Save session
            storage = context.storage_state()
            with open(MYOP_STORAGE_FILE, "w", encoding="utf-8") as f:
                json.dump(storage, f, indent=2)

            log.info(f"✓ Session saved to {MYOP_STORAGE_FILE}")
            browser.close()
            return MYOP_STORAGE_FILE

        except Exception as e:
            log.error(f"Login failed: {e}")
            browser.close()
            return None


def restore_session(context: BrowserContext) -> bool:
    """Load saved session into browser context."""
    if not os.path.exists(MYOP_STORAGE_FILE):
        if save_session_from_env(MYOP_STORAGE_FILE):
            return True
        log.warning(f"No saved session found. Run with --login first.")
        return False

    try:
        with open(MYOP_STORAGE_FILE, "r", encoding="utf-8") as f:
            storage = json.load(f)
        context.add_init_script(
            f"window.localStorage.setItem('auth', JSON.stringify({json.dumps(storage)}))"
        )
        log.info(f"✓ Restored session from {MYOP_STORAGE_FILE}")
        return True
    except Exception as e:
        log.error(f"Failed to restore session: {e}")
        return False


def create_authenticated_context(headless: bool = True) -> Optional[BrowserContext]:
    """
    Create Playwright browser context with authentication.
    Returns None if session doesn't exist or auth fails.
    """
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)

        # Try to load saved session
        if os.path.exists(MYOP_STORAGE_FILE):
            try:
                with open(MYOP_STORAGE_FILE, "r", encoding="utf-8") as f:
                    storage = json.load(f)
                context = browser.new_context(storage_state=storage)
                log.info("✓ Loaded saved MyOperator session")
                return context
            except Exception as e:
                log.error(f"Failed to load session: {e}")
                return None
        env_storage = session_storage_from_env()
        if env_storage:
            context = browser.new_context(storage_state=env_storage)
            log.info("Loaded MyOperator session from .env session cookie")
            return context

        log.error(f"No session file '{MYOP_STORAGE_FILE}' found.")
        log.error("Run: python custom_monitor.py --login")
        return None
