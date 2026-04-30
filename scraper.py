"""
scraper.py — MyOperator call log page navigation and data extraction.

Extracts: phone number, call timestamp, call status from the call logs table.
Uses multiple fallback selectors for resilience against UI changes.
"""

import re
import time
from dataclasses import dataclass, field
from typing import List, Optional

from playwright.sync_api import Page, TimeoutError as PlaywrightTimeout

from logger_config import get_logger

log = get_logger()

CALL_LOGS_URL = "https://in.app.myoperator.com/logs"

# ─── Selector strategy: ordered from most specific to most generic ────────────
# Each list provides fallbacks if the primary selector fails.

TABLE_CONTAINER_SELECTORS = [
    "table.call-logs-table",
    "table[data-testid='call-logs']",
    ".call-logs-container table",
    ".calls-table table",
    ".log-table",
    "table",                        # Generic fallback
    "[class*='call'][class*='log']",
    "[class*='table']",
]

ROW_SELECTORS = [
    "tbody tr",
    "tr[data-call-id]",
    "tr[data-id]",
    ".call-row",
    "[class*='call-row']",
    "[class*='log-row']",
]

# Cell selectors keyed by field name — each is a list of fallback selectors
CELL_SELECTORS = {
    "phone": [
        "td[data-field='phone']",
        "td[data-field='caller']",
        "td[data-field='from']",
        "[class*='phone']",
        "[class*='caller']",
        "[class*='number']",
        "td:nth-child(1)",
    ],
    "timestamp": [
        "td[data-field='timestamp']",
        "td[data-field='datetime']",
        "td[data-field='time']",
        "td[data-field='date']",
        "[class*='time']",
        "[class*='date']",
        "td:nth-child(3)",
        "td:nth-child(4)",
    ],
    "status": [
        "td[data-field='status']",
        "td[data-field='call_status']",
        "td[data-field='type']",
        "[class*='status']",
        "[class*='call-status']",
        "[class*='badge']",
        "td:nth-child(2)",
        "td:nth-child(5)",
    ],
}


@dataclass
class CallRecord:
    """Represents a single call log entry scraped from MyOperator."""
    phone: str
    timestamp: str
    status: str
    raw_row_index: int = 0
    extra: dict = field(default_factory=dict)


def _clean_phone(raw: str) -> str:
    """Normalize phone number: strip whitespace, non-digit chars except leading +."""
    raw = raw.strip()
    # Remove all non-digit except leading +
    cleaned = re.sub(r"[^\d+]", "", raw)
    # Ensure it starts with country code for India if 10 digits
    if re.match(r"^\d{10}$", cleaned):
        cleaned = "+91" + cleaned
    return cleaned


def _clean_timestamp(raw: str) -> str:
    """Normalize timestamp string."""
    return raw.strip()


def _clean_status(raw: str) -> str:
    """Normalize status to lowercase."""
    return raw.strip().lower()


def _query_text(element, selectors: List[str]) -> str:
    """Try each selector in order; return inner_text of first match or ''."""
    for sel in selectors:
        try:
            el = element.query_selector(sel)
            if el:
                text = el.inner_text().strip()
                if text:
                    return text
        except Exception:
            continue
    return ""


def navigate_to_call_logs(page: Page, timeout: int = 30_000) -> bool:
    """
    Navigate to the MyOperator call logs page.
    Returns True on success, False on failure.
    """
    try:
        log.info(f"Navigating to call logs: {CALL_LOGS_URL}")
        page.goto(CALL_LOGS_URL, wait_until="domcontentloaded", timeout=timeout)
        # Allow JS to render
        page.wait_for_timeout(3000)
        log.debug("Navigation completed.")
        return True
    except PlaywrightTimeout:
        log.error(f"Navigation timeout after {timeout}ms.")
        return False
    except Exception as e:
        log.error(f"Navigation error: {e}")
        return False


def wait_for_table(page: Page, timeout: int = 15_000) -> bool:
    """
    Wait for the call log table to appear in the DOM.
    Returns True when found, False on timeout.
    """
    for selector in TABLE_CONTAINER_SELECTORS:
        try:
            page.wait_for_selector(selector, timeout=timeout, state="visible")
            log.debug(f"Table found with selector: '{selector}'")
            return True
        except PlaywrightTimeout:
            log.debug(f"Table selector '{selector}' timed out — trying next…")
            continue
        except Exception as e:
            log.debug(f"Table selector '{selector}' error: {e}")
            continue

    log.warning("Could not find call log table with any known selector.")
    return False


def _find_rows(page: Page) -> list:
    """Locate call log rows using fallback selectors."""
    for sel in ROW_SELECTORS:
        try:
            rows = page.query_selector_all(sel)
            if rows and len(rows) > 1:  # >1 to skip header-only tables
                log.debug(f"Found {len(rows)} rows with selector: '{sel}'")
                return rows
        except Exception:
            continue

    log.warning("No rows found with any known row selector.")
    return []


def _extract_row(row, index: int) -> Optional[CallRecord]:
    """Extract a single CallRecord from a table row element."""
    try:
        phone_raw = _query_text(row, CELL_SELECTORS["phone"])
        ts_raw = _query_text(row, CELL_SELECTORS["timestamp"])
        status_raw = _query_text(row, CELL_SELECTORS["status"])

        if not phone_raw and not ts_raw:
            # Likely a header row or empty spacer — skip
            return None

        phone = _clean_phone(phone_raw) if phone_raw else "UNKNOWN"
        timestamp = _clean_timestamp(ts_raw) if ts_raw else "UNKNOWN"
        status = _clean_status(status_raw) if status_raw else "unknown"

        return CallRecord(
            phone=phone,
            timestamp=timestamp,
            status=status,
            raw_row_index=index,
        )

    except Exception as e:
        log.debug(f"Row {index} extraction error: {e}")
        return None


def extract_calls(page: Page, max_rows: int = 100) -> List[CallRecord]:
    """
    Scrape the call log table and return a list of CallRecord objects.
    Handles both standard HTML tables and JS-rendered dynamic tables.
    """
    records: List[CallRecord] = []

    # Strategy 1: Standard table row scraping
    rows = _find_rows(page)

    if rows:
        log.info(f"Processing {min(len(rows), max_rows)} rows…")
        for i, row in enumerate(rows[:max_rows]):
            record = _extract_row(row, i)
            if record:
                records.append(record)

    # Strategy 2: JSON data extraction (if table is JS-rendered via API response in DOM)
    if not records:
        log.info("Standard row scraping returned 0 records — trying JSON extraction…")
        records = _extract_from_json_data(page)

    log.info(f"Extracted {len(records)} call records total.")
    return records


def _extract_from_json_data(page: Page) -> List[CallRecord]:
    """
    Fallback: evaluate JS to pull call data if it's stored in a JS variable or
    window.__INITIAL_STATE__ / window.__data__ etc.
    """
    records: List[CallRecord] = []
    scripts_to_try = [
        """() => {
            try {
                // Common SPA patterns
                const state = window.__INITIAL_STATE__ || window.__data__ || window.appData;
                if (state && state.calls) return JSON.stringify(state.calls);
                if (state && state.callLogs) return JSON.stringify(state.callLogs);
            } catch(e) {}
            return null;
        }""",
    ]

    for script in scripts_to_try:
        try:
            result = page.evaluate(script)
            if result:
                import json
                calls = json.loads(result)
                for i, call in enumerate(calls):
                    phone = str(call.get("phone") or call.get("caller") or call.get("from_number") or "")
                    ts = str(call.get("timestamp") or call.get("time") or call.get("created_at") or "")
                    status = str(call.get("status") or call.get("call_status") or call.get("type") or "").lower()
                    if phone:
                        records.append(CallRecord(
                            phone=_clean_phone(phone),
                            timestamp=ts,
                            status=status,
                            raw_row_index=i,
                        ))
                if records:
                    log.info(f"JSON extraction yielded {len(records)} records.")
                    break
        except Exception as e:
            log.debug(f"JSON extraction attempt failed: {e}")

    return records


def scroll_and_load(page: Page, scroll_count: int = 3, delay_ms: int = 1000) -> None:
    """
    Scroll the page to trigger lazy-loaded table rows.
    Useful for infinite-scroll implementations.
    """
    for i in range(scroll_count):
        page.evaluate("window.scrollBy(0, window.innerHeight)")
        page.wait_for_timeout(delay_ms)
        log.debug(f"Scroll {i + 1}/{scroll_count} complete.")
