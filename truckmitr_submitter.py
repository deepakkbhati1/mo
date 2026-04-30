"""
truckmitr_submitter.py — Submits leads to TruckMitr dashboard via browser automation.

No API or webhook used. Logs into the TruckMitr admin dashboard with your
credentials, navigates to the lead creation / call log entry form, and fills
in lead details for each missed call / voicemail.

Session is saved to truckmitr_session.json so re-login only happens when the
session expires.
"""

import os
import time
from dataclasses import dataclass
from typing import Optional

from playwright.sync_api import (
    BrowserContext,
    Page,
    sync_playwright,
    TimeoutError as PlaywrightTimeout,
)

from logger_config import get_logger

log = get_logger()

TM_STORAGE_FILE = "truckmitr_session.json"
TM_LOGIN_INDICATORS = ["/login", "/signin", "/auth"]


# ──────────────────────────────────────────────────────────────────────────────
# Data model
# ──────────────────────────────────────────────────────────────────────────────

@dataclass
class LeadPayload:
    """Represents a lead to be submitted to TruckMitr dashboard."""
    session_id: str
    phone: str
    call_type: str          # "missed_call" or "voicemail"
    assigned_to: str
    timestamp: str
    is_priority: bool = False
    repeat_count: int = 1


# ──────────────────────────────────────────────────────────────────────────────
# TruckMitr Session Management
# ──────────────────────────────────────────────────────────────────────────────

def _is_tm_login_page(page: Page) -> bool:
    url = page.url.lower()
    has_login_form = (
        page.query_selector('form[action*="admin_signin"]') is not None
        or (
            page.query_selector('input[name="mobile"]') is not None
            and page.query_selector('input[name="password"]') is not None
        )
    )
    return any(ind in url for ind in TM_LOGIN_INDICATORS) or has_login_form


def _do_tm_login(page: Page, username: str, password: str, login_url: str) -> bool:
    """
    Perform TruckMitr credential login (no OTP — standard email/password).
    Returns True on success.
    """
    try:
        mobile = username.strip()
        if not mobile or not password:
            log.error("TruckMitr: mobile/password not set.")
            return False

        log.info(f"Navigating to TruckMitr login: {login_url}")
        page.goto(login_url, wait_until="domcontentloaded", timeout=30_000)
        page.wait_for_timeout(1500)

        mobile_field = page.wait_for_selector(
            'form[action*="admin_signin"] input[name="mobile"], input[name="mobile"]',
            timeout=10_000,
            state="visible",
        )
        mobile_field.fill(mobile)
        if mobile_field.input_value().strip() != mobile:
            log.error("TruckMitr: mobile field was not filled correctly.")
            return False

        pass_field = page.wait_for_selector(
            'form[action*="admin_signin"] input[name="password"], input[name="password"]',
            timeout=10_000,
            state="visible",
        )
        pass_field.fill(password)
        if pass_field.input_value() != password:
            log.error("TruckMitr: password field was not filled correctly.")
            return False

        submit_btn = page.wait_for_selector(
            'form[action*="admin_signin"] button[type="submit"], button[type="submit"]',
            timeout=10_000,
            state="visible",
        )
        submit_btn.click()

        page.wait_for_load_state("networkidle", timeout=20_000)
        page.wait_for_function(
            """() => !(document.querySelector('input[name="mobile"]') &&
                       document.querySelector('input[name="password"]'))""",
            timeout=20_000,
        )
        if _is_tm_login_page(page):
            log.error("TruckMitr login failed: still on login page after submit.")
            return False
        log.info("✔ TruckMitr login successful.")
        return True

    except Exception as e:
        log.error(f"TruckMitr login error: {e}")
        return False


def ensure_tm_session(
    context: BrowserContext,
    config: dict,
    username: str,
    password: str,
) -> Optional[Page]:
    """
    Return an authenticated TruckMitr page.
    Reuses saved session; re-logs in if expired.
    Returns None if login fails.
    """
    tm_cfg = config.get("truckmitr", {})
    login_url = tm_cfg.get("login_url", "https://truckmitr.com/admin")
    leads_url = tm_cfg.get("leads_url", "https://admin.truckmitr.com/leads")

    page = context.new_page()

    # Try navigating directly to leads page (session may still be valid)
    try:
        page.goto(leads_url, wait_until="domcontentloaded", timeout=20_000)
        page.wait_for_timeout(1500)
        if not _is_tm_login_page(page):
            log.info("TruckMitr session still valid — skipping login.")
            return page
    except Exception:
        pass

    # Session expired or not set — login
    log.info("TruckMitr session expired or not found. Logging in…")
    success = _do_tm_login(page, username, password, login_url)
    if not success:
        page.close()
        return None

    # Save session
    context.storage_state(path=TM_STORAGE_FILE)
    log.info(f"TruckMitr session saved to '{TM_STORAGE_FILE}'.")

    # Navigate to leads page
    try:
        page.goto(leads_url, wait_until="domcontentloaded", timeout=20_000)
    except Exception as e:
        log.warning(f"Could not navigate to leads page post-login: {e}")

    return page


# ──────────────────────────────────────────────────────────────────────────────
# Lead Submission
# ──────────────────────────────────────────────────────────────────────────────

class TruckMitrSubmitter:
    """
    Submits missed call / voicemail leads to the TruckMitr admin dashboard
    via browser automation. One Playwright context is shared across all
    submissions in a monitoring cycle to minimize overhead.
    """

    def __init__(self, config: dict, username: str, password: str) -> None:
        self.config = config
        self.username = username
        self.password = password
        self.tm_cfg = config.get("truckmitr", {})
        self.submit_timeout = self.tm_cfg.get("submit_timeout_ms", 15_000)
        self.max_retries = config.get("submission", {}).get("max_retries", 3)
        self.retry_delay = config.get("submission", {}).get("retry_delay_seconds", 5)

        self._playwright = None
        self._browser = None
        self._context: Optional[BrowserContext] = None
        self._page: Optional[Page] = None

    def start(self, headless: bool = True) -> None:
        """Initialize the Playwright browser for TruckMitr submissions."""
        self._playwright = sync_playwright().start()
        self._browser = self._playwright.chromium.launch(
            headless=headless,
            args=["--disable-blink-features=AutomationControlled"],
        )

        # Restore saved TruckMitr session if available
        if os.path.exists(TM_STORAGE_FILE):
            self._context = self._browser.new_context(
                storage_state=TM_STORAGE_FILE,
                viewport={"width": 1280, "height": 800},
            )
            log.info(f"TruckMitr session restored from '{TM_STORAGE_FILE}'.")
        else:
            self._context = self._browser.new_context(
                viewport={"width": 1280, "height": 800},
            )

        self._page = ensure_tm_session(
            self._context, self.config, self.username, self.password
        )
        if not self._page:
            raise RuntimeError("Failed to authenticate with TruckMitr dashboard.")

    def submit_lead(self, lead: LeadPayload) -> bool:
        """
        Submit a single lead to TruckMitr dashboard.
        Retries up to max_retries times on failure.
        Returns True on success.
        """
        for attempt in range(1, self.max_retries + 1):
            try:
                success = self._try_submit(lead)
                if success:
                    return True

                log.warning(
                    f"TruckMitr submission attempt {attempt}/{self.max_retries} "
                    f"failed for {lead.phone}."
                )
                if attempt < self.max_retries:
                    time.sleep(self.retry_delay)

                    # Re-validate session before retry
                    if self._page and _is_tm_login_page(self._page):
                        log.info("TruckMitr session expired during retry — re-logging in…")
                        self._page = ensure_tm_session(
                            self._context, self.config, self.username, self.password
                        )

            except Exception as e:
                log.error(f"Unexpected error submitting lead (attempt {attempt}): {e}")
                if attempt < self.max_retries:
                    time.sleep(self.retry_delay)

        log.error(
            f"❌ Lead submission FAILED after {self.max_retries} attempts: {lead.phone}"
        )
        return False

    def _try_submit(self, lead: LeadPayload) -> bool:
        """
        Core submission logic. Navigates to the lead creation page and
        fills in all required fields.

        NOTE: The exact selectors and flow below are based on common TruckMitr
        dashboard patterns. Run with --headed on first use to verify and update
        selectors to match your live dashboard layout.
        """
        page = self._page
        if not page:
            return False

        leads_url = self.tm_cfg.get("leads_url", "https://admin.truckmitr.com/leads")

        # ── Navigate to leads / new lead page ─────────────────────────────────
        try:
            # Look for "Add Lead" / "New Lead" button first
            add_btn_selectors = [
                'button:has-text("Add Lead")',
                'button:has-text("New Lead")',
                'a:has-text("Add Lead")',
                'a:has-text("New Lead")',
                '[data-action="add-lead"]',
                '.add-lead-btn',
            ]
            add_btn = None
            for sel in add_btn_selectors:
                try:
                    add_btn = page.wait_for_selector(sel, timeout=3000, state="visible")
                    if add_btn:
                        break
                except Exception:
                    continue

            if add_btn:
                add_btn.click()
                page.wait_for_timeout(1500)
            else:
                # Navigate directly to create/new page
                create_url = leads_url.rstrip("/") + "/create"
                page.goto(create_url, wait_until="domcontentloaded", timeout=self.submit_timeout)
                page.wait_for_timeout(1500)

        except PlaywrightTimeout:
            log.warning(f"Timeout navigating to lead form for {lead.phone}.")
            return False

        # ── Fill lead form ─────────────────────────────────────────────────────
        field_map = [
            # (field description, value, list of selectors to try)
            ("source", "TollFree", [
                'select[name="source"]',
                'input[name="source"]',
                '#source',
            ]),
            ("phone", lead.phone, [
                'input[name="phone"]',
                'input[name="mobile"]',
                'input[name="contact"]',
                'input[placeholder*="phone" i]',
                'input[placeholder*="mobile" i]',
                '#phone', '#mobile', '#contact',
            ]),
            ("call_type", lead.call_type, [
                'input[name="type"]',
                'input[name="call_type"]',
                'input[placeholder*="type" i]',
                'select[name="type"]',
                '#type', '#call_type',
            ]),
            ("assigned_to", lead.assigned_to, [
                'select[name="assigned_id"]',
                'input[name="assigned_to"]',
                'input[name="assignee"]',
                'input[placeholder*="assign" i]',
                'select[name="assigned_to"]',
                '#assigned_to', '#assignee',
            ]),
            ("role", "driver", [
                'select[name="role"]',
                'input[name="role"]',
                '#role',
            ]),
            ("timestamp", lead.timestamp, [
                'input[name="chat_date_time"]',
                'input[name="timestamp"]',
                'input[name="call_time"]',
                'input[name="datetime"]',
                'input[type="datetime-local"]',
                '#chat_date_time', '#timestamp', '#call_time',
            ]),
            ("session_id", lead.session_id, [
                'input[name="session_id"]',
                'input[name="reference_id"]',
                'input[name="ref_id"]',
                '#session_id', '#reference_id',
            ]),
        ]

        filled_any = False
        for field_name, value, selectors in field_map:
            for sel in selectors:
                try:
                    el = page.query_selector(sel)
                    if el and el.is_visible():
                        tag = el.evaluate("el => el.tagName.toLowerCase()")
                        if tag == "select":
                            # For dropdowns: find option by text or value
                            self._select_option(page, sel, value)
                        elif field_name == "timestamp":
                            el.evaluate(
                                "(node, val) => { node.removeAttribute('readonly'); node.value = val; node.dispatchEvent(new Event('input', { bubbles: true })); node.dispatchEvent(new Event('change', { bubbles: true })); }",
                                value,
                            )
                        else:
                            el.click()
                            el.fill("")
                            el.fill(value)
                        log.debug(f"Filled '{field_name}': {value[:30] if value else ''}")
                        filled_any = True
                        break
                except Exception:
                    continue

        if not filled_any:
            log.warning(
                f"Could not fill any form fields for {lead.phone}. "
                f"Run with --headed to inspect the TruckMitr lead form layout."
            )
            return False

        for sel in []:
            try:
                el = page.query_selector(sel)
                if el and el.is_visible():
                    el.fill(f"MyOperator {lead.call_type}. Session: {lead.session_id}")
                    break
            except Exception:
                continue

        # Priority note
        if False and lead.is_priority:
            for sel in ['textarea[name="notes"]', 'textarea[name="remarks"]',
                        'textarea[name="comments"]', '#notes', '#remarks']:
                try:
                    el = page.query_selector(sel)
                    if el and el.is_visible():
                        priority_note = (
                            f"PRIORITY: Repeat caller ({lead.repeat_count} calls). "
                            f"Source: MyOperator. Ref: {lead.session_id[:12]}"
                        )
                        el.fill(priority_note)
                        log.debug("Filled priority note.")
                        break
                except Exception:
                    continue

        # ── Submit the form ────────────────────────────────────────────────────
        submit_selectors = [
            'button[type="submit"]',
            'button:has-text("Save")',
            'button:has-text("Submit")',
            'button:has-text("Create")',
            'button:has-text("Add")',
            'input[type="submit"]',
        ]
        submitted = False
        for sel in submit_selectors:
            try:
                btn = page.query_selector(sel)
                if btn and btn.is_visible():
                    btn.click()
                    log.debug(f"Clicked submit: {sel}")
                    submitted = True
                    break
            except Exception:
                continue

        if not submitted:
            log.warning(f"Could not find submit button for {lead.phone}.")
            return False

        # ── Verify success (wait for redirect or success message) ──────────────
        try:
            page.wait_for_timeout(2000)
            success_indicators = [
                ".success", ".alert-success",
                '[class*="success"]',
                'text="Lead added"',
                'text="Saved"',
                'text="Created"',
            ]
            for ind in success_indicators:
                try:
                    el = page.query_selector(ind)
                    if el and el.is_visible():
                        log.info(
                            f"✅ Lead submitted to TruckMitr: {lead.phone} "
                            f"→ {lead.assigned_to} [{lead.call_type}]"
                        )
                        return True
                except Exception:
                    continue

            # If no explicit success indicator, assume success if we navigated away from form
            current_url = page.url
            if "/create" not in current_url and "/new" not in current_url:
                log.info(
                    f"✅ Lead likely submitted (URL changed): {lead.phone} → {lead.assigned_to}"
                )
                return True

            log.warning(
                f"Submission for {lead.phone} — could not confirm success. "
                f"Still on: {current_url}"
            )
            return False

        except Exception as e:
            log.error(f"Error verifying submission for {lead.phone}: {e}")
            return False

    def _select_option(self, page: Page, selector: str, value: str) -> None:
        """Select a dropdown option by text match or value."""
        try:
            page.select_option(selector, label=value)
        except Exception:
            try:
                page.select_option(selector, value=value)
            except Exception:
                # Last resort: type into select (custom dropdowns)
                el = page.query_selector(selector)
                if el:
                    el.click()
                    page.wait_for_timeout(500)
                    option_sels = [f'li:has-text("{value}")', f'[data-value="{value}"]']
                    for o_sel in option_sels:
                        try:
                            opt = page.query_selector(o_sel)
                            if opt:
                                opt.click()
                                break
                        except Exception:
                            continue

    def navigate_to_leads(self) -> None:
        """Go back to the leads listing page (cleanup between submissions)."""
        leads_url = self.tm_cfg.get("leads_url", "https://admin.truckmitr.com/leads")
        try:
            if self._page:
                self._page.goto(leads_url, wait_until="domcontentloaded", timeout=15_000)
                self._page.wait_for_timeout(1000)
        except Exception as e:
            log.debug(f"Navigate to leads: {e}")

    def close(self) -> None:
        """Release all browser resources."""
        try:
            if self._page:
                self._page.close()
            if self._context:
                self._context.close()
            if self._browser:
                self._browser.close()
            if self._playwright:
                self._playwright.stop()
        except Exception as e:
            log.debug(f"Cleanup error: {e}")


def build_submitter_from_config(config: dict) -> TruckMitrSubmitter:
    """Factory: build TruckMitrSubmitter from config + .env credentials."""
    username = os.getenv("TM_USERNAME") or os.getenv("DASHBOARD_MOBILE", "")
    password = os.getenv("TM_PASSWORD") or os.getenv("DASHBOARD_PASSWORD", "")

    if not username or not password:
        log.warning(
            "TM_USERNAME/TM_PASSWORD or DASHBOARD_MOBILE/DASHBOARD_PASSWORD not set in .env. "
            "TruckMitr submissions will fail until credentials are provided."
        )

    return TruckMitrSubmitter(config=config, username=username, password=password)
