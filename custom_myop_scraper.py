"""
MyOperator call log scraper.
Extracts phone, timestamp, and status from call log cards.
"""

import re
import time
from typing import List, Dict, Optional

from playwright.sync_api import Page

from custom_logger import get_logger
from custom_myop_session import is_login_page

log = get_logger()

CALL_LOGS_URL = "https://in.app.myoperator.com/logs"

# CSS selectors for log containers (with fallbacks)
TABLE_SELECTORS = [
    "#log-container div[id^='log-row']",
    ".is-logs-available div[id^='log-row']",
    "div[id^='log-row']",
    "table.call-logs-table",
    "table[data-testid='call-logs']",
    ".call-logs-container table",
    "table",
]

ROW_SELECTORS = [
    "tbody tr",
    "tr[data-call-id]",
    "tr",
]

# Selectors for table cells by data field
CELL_SELECTORS = {
    "phone": [
        "td[data-field='phone']",
        "td[data-field='caller']",
        "td:nth-child(1)",
        "td:nth-child(2)",
    ],
    "timestamp": [
        "td[data-field='timestamp']",
        "td[data-field='datetime']",
        "td[data-field='date']",
        "td:nth-child(3)",
        "td:nth-child(4)",
    ],
    "status": [
        "td[data-field='status']",
        "td[data-field='call-status']",
        "td:nth-child(5)",
        "td:nth-child(6)",
    ],
}


def navigate_to_logs(page: Page, timeout_ms: int = 30000) -> bool:
    """Navigate to MyOperator call logs page with fallbacks."""
    urls = [
        CALL_LOGS_URL,
        "https://in.app.myoperator.com/logs",
        "https://app.myoperator.co/call-logs",
        "https://in.app.myoperator.com/call-logs"
    ]
    
    for url in urls:
        try:
            # If we are already on the correct URL, perform a hard reload to get fresh data
            if page.url.startswith(url.split('?')[0]):
                log.info(f"Already on logs page. Performing hard reload...")
                page.reload(wait_until="domcontentloaded", timeout=timeout_ms)
            else:
                log.info(f"Navigating to {url}...")
                page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            
            page.wait_for_timeout(2000)
            
            # Check if we landed on a login page
            if is_login_page(page):
                log.warning(
                    f"MyOperator session is not authenticated; redirected to {page.url}. "
                    "Refresh it with: python custom_monitor.py --login"
                )
                continue

            # If we landed on dashboard, try to find the logs link
            if "/dashboard" in page.url or page.locator("text='Logs'").count() > 0:
                log.info("Landed on dashboard. Looking for 'Logs' menu item...")
                logs_link = page.locator("a:has-text('Logs')").first
                if logs_link.count() > 0:
                    logs_link.click()
                    page.wait_for_timeout(2000)
            
            # Verify if logs container exists
            for selector in TABLE_SELECTORS[:3]:
                if page.locator(selector).count() > 0:
                    log.info(f"✓ Confirmed Call Logs screen on: {page.url}")
                    return True
                    
        except Exception as e:
            log.warning(f"Failed to load {url}: {e}")
            continue
            
    log.error("Could not reach Call Logs screen after trying all URLs and fallbacks.")
    return False


def wait_for_table(page: Page, timeout_ms: int = 15000) -> bool:
    """Wait briefly for call logs, reload once, then wait briefly again."""
    quick_timeout_ms = min(timeout_ms, 10_000)

    def has_logs() -> bool:
        for selector in TABLE_SELECTORS:
            try:
                if page.locator(selector).count() > 0:
                    log.info(f"Found call logs using selector: {selector}")
                    return True
            except Exception:
                continue
        return False

    def wait_once(wait_ms: int) -> bool:
        deadline = time.time() + (wait_ms / 1000)
        while time.time() < deadline:
            if has_logs():
                return True
            page.wait_for_timeout(500)
        return False

    try:
        if wait_once(quick_timeout_ms):
            return True

        log.warning("Call logs did not appear within 10s. Reloading page...")
        page.reload(wait_until="domcontentloaded", timeout=timeout_ms)
        page.wait_for_timeout(2000)

        if wait_once(quick_timeout_ms):
            return True

        log.error("Could not find call logs")
        return False
    except Exception as e:
        log.error(f"Error waiting for call logs: {e}")
        return False


def normalize_phone(phone: str) -> str:
    """
    Normalize phone number to consistent format.
    Handles: +91 9876543210, +919876543210, 09876543210, 9876543210
    Returns: 10-digit number without country code (e.g., "9876543210")
    """
    if not phone:
        return ""

    # Remove all spaces, dashes, parentheses
    cleaned = re.sub(r'[\s\-\(\)]+', '', phone)

    # Remove +91 prefix (Indian country code)
    if cleaned.startswith('+91'):
        cleaned = cleaned[3:]

    # Remove leading 0 if present
    if cleaned.startswith('0'):
        cleaned = cleaned[1:]

    # Extract only digits
    digits_only = re.sub(r'\D', '', cleaned)

    # Ensure we have a 10-digit number
    if len(digits_only) >= 10:
        return digits_only[-10:]  # Take last 10 digits

    return digits_only


def extract_text(element, selectors: List[str]) -> Optional[str]:
    """Try multiple selectors to extract text from element."""
    for selector in selectors:
        try:
            cell = element.query_selector(selector)
            if cell:
                text = cell.text_content().strip()
                if text:
                    return text
        except Exception:
            continue
    return None


def classify_status(raw_text: str) -> str:
    """Map MyOperator row text/icon titles into a normalized status."""
    text = (raw_text or "").lower()
    if "voicemail" in text:
        return "voicemail"
    if "missed" in text:
        return "missed"
    if "received" in text or "connected" in text:
        return "connected"
    return "unknown"


def scrape_log_cards(page: Page, max_rows: int) -> List[Dict[str, str]]:
    """Extract calls from MyOperator's div-based log card layout."""
    calls = []
    rows = page.query_selector_all("#log-container div[id^='log-row']")
    if not rows:
        rows = page.query_selector_all("div[id^='log-row']")

    log.info(f"Found {len(rows)} MyOperator log cards")

    for row in rows[:max_rows]:
        try:
            row_id = row.get_attribute("id") or ""
            phone_el = row.query_selector("a.click-search[alt], a.click-search[title]")
            time_el = row.query_selector("small.modify-time")
            uid_el = row.query_selector(".add-note[id], a[data-id]")
            status_icon = row.query_selector(".fa-phone[title]")
            status_text_el = row.query_selector(".call-break-span")

            phone = ""
            if phone_el:
                phone = (
                    phone_el.get_attribute("alt")
                    or phone_el.get_attribute("title")
                    or phone_el.text_content()
                    or ""
                )
            normalized_phone = normalize_phone(phone)
            if not normalized_phone:
                continue

            timestamp = ""
            if time_el:
                timestamp = (
                    time_el.get_attribute("title")
                    or time_el.get_attribute("data-timeval")
                    or time_el.text_content()
                    or ""
                ).strip()

            uid = ""
            if uid_el:
                uid = (
                    uid_el.get_attribute("id")
                    or uid_el.get_attribute("data-id")
                    or ""
                ).strip()
            session_id = uid or row_id or f"{normalized_phone}-{timestamp}"

            status_source = ""
            if status_icon:
                status_source += " " + (status_icon.get_attribute("title") or "")
            if status_text_el:
                status_source += " " + (status_text_el.text_content() or "")
            status = classify_status(status_source)

            calls.append({
                "session_id": session_id,
                "phone": normalized_phone,
                "timestamp": timestamp,
                "status": status,
            })
        except Exception as e:
            log.debug(f"Error extracting log card: {e}")
            continue

    return calls


def scrape_calls(page: Page, max_rows: int = 50) -> List[Dict[str, str]]:
    """
    Extract calls from the visible table.
    Each call gets a unique session ID.

    Returns:
        List of dicts with keys: session_id, phone, timestamp, status
    """
    calls = []

    try:
        card_calls = scrape_log_cards(page, max_rows)
        if card_calls:
            log.info(f"Extracted {len(card_calls)} calls from MyOperator log cards")
            return card_calls

        # Fallback: find table rows
        rows = page.query_selector_all("tbody tr")
        if not rows:
            rows = page.query_selector_all("tr")

        log.info(f"Found {len(rows)} rows in table")

        for idx, row in enumerate(rows[:max_rows]):
            try:
                phone = extract_text(row, CELL_SELECTORS["phone"])
                timestamp = extract_text(row, CELL_SELECTORS["timestamp"])
                status = extract_text(row, CELL_SELECTORS["status"])

                if phone and timestamp and status:
                    # Normalize phone number to consistent format
                    normalized_phone = normalize_phone(phone)

                    if normalized_phone:  # Only add if valid phone after normalization
                        calls.append({
                            "session_id": f"uuid-{time.time()}-{idx}", # Temporary ID
                            "phone": normalized_phone,
                            "timestamp": timestamp.strip(),
                            "status": status.strip(),
                        })
            except Exception as e:
                log.debug(f"Error extracting row: {e}")
                continue

        log.info(f"✓ Extracted {len(calls)} calls with session IDs")
        return calls

    except Exception as e:
        log.error(f"Error scraping calls: {e}")
        return []


def scroll_and_load(page: Page, pause_ms: int = 1000, max_scrolls: int = 3) -> None:
    """Scroll down to load more rows (pagination)."""
    try:
        for i in range(max_scrolls):
            page.evaluate("window.scrollBy(0, document.body.scrollHeight)")
            page.wait_for_timeout(pause_ms)
            log.debug(f"Scrolled down ({i+1}/{max_scrolls})")
    except Exception as e:
        log.debug(f"Scroll error: {e}")
