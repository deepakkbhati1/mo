"""
monitor.py — Main orchestration script for MyOperator call log monitoring.

Production-ready headless automation system using Playwright.
Runs continuously, scraping missed/voicemail calls and submitting
them to the TruckMitr dashboard via browser automation.

Usage:
    python monitor.py --login           # First-time MyOperator login (headed + OTP)
    python monitor.py --login-tm        # First-time TruckMitr login (headed)
    python monitor.py                   # Normal headless background run
    python monitor.py --once            # Single scrape + submit cycle (testing)
    python monitor.py --headed          # Debug mode (visible browser)
    python monitor.py --help            # Show help
"""

import argparse
import json
import os
import signal
import sys
import time
import traceback
from typing import Optional, Set

from dotenv import load_dotenv
from playwright.sync_api import sync_playwright, Page, BrowserContext

# ── Local modules ─────────────────────────────────────────────────────────────
from logger_config import setup_logger, get_logger
from session_manager import (
    manual_login,
    create_context,
    ensure_authenticated,
    has_session_cookie_env,
    save_session_from_env,
)
from scraper import navigate_to_call_logs, wait_for_table, extract_calls, scroll_and_load
from deduplication import (
    generate_session_id,
    load_processed_ids,
    is_duplicate,
    mark_processed,
)
from assignment import build_assigner_from_config, TelecallerAssigner
from truckmitr_submitter import TruckMitrSubmitter, LeadPayload, build_submitter_from_config


# ──────────────────────────────────────────────────────────────────────────────
# Constants
# ──────────────────────────────────────────────────────────────────────────────

CONFIG_FILE = "config.json"
DEFAULT_INTERVAL = 45
VERSION = "1.0.0"

ACTIONABLE_STATUSES = {"missed", "voicemail", "missed_call", "no_answer", "vm"}


# ──────────────────────────────────────────────────────────────────────────────
# Config Loading
# ──────────────────────────────────────────────────────────────────────────────

def load_config(config_file: str = CONFIG_FILE) -> dict:
    if not os.path.exists(config_file):
        print(f"[ERROR] Config file '{config_file}' not found.")
        sys.exit(1)
    with open(config_file, "r", encoding="utf-8") as f:
        config = json.load(f)
    if not config.get("telecallers"):
        print("[ERROR] 'telecallers' list in config.json is empty.")
        sys.exit(1)
    return config


# ──────────────────────────────────────────────────────────────────────────────
# Filtering
# ──────────────────────────────────────────────────────────────────────────────

def is_actionable(status: str, filter_statuses: list) -> bool:
    """Return True if the call status should be processed (missed / voicemail)."""
    status_lower = status.lower().strip()
    for f in filter_statuses:
        if f.lower() in status_lower:
            return True
    for s in ACTIONABLE_STATUSES:
        if s in status_lower:
            return True
    return False


def map_status_to_type(status: str) -> str:
    """Map scraped status to standardized type string."""
    s = status.lower()
    if "voicemail" in s or "vm" in s:
        return "voicemail"
    return "missed_call"


# ──────────────────────────────────────────────────────────────────────────────
# Graceful Shutdown
# ──────────────────────────────────────────────────────────────────────────────

_shutdown_requested = False

def _handle_shutdown(signum, frame):
    global _shutdown_requested
    get_logger().info(f"Shutdown signal received ({signum}). Finishing current cycle…")
    _shutdown_requested = True


# ──────────────────────────────────────────────────────────────────────────────
# Single Scrape + Submit Cycle
# ──────────────────────────────────────────────────────────────────────────────

def run_scrape_cycle(
    page: Page,
    context: BrowserContext,
    config: dict,
    processed_ids: Set[str],
    assigner: TelecallerAssigner,
    submitter: TruckMitrSubmitter,
    username: Optional[str],
    password: Optional[str],
) -> int:
    """
    One full cycle:
      1. Validate MyOperator session
      2. Navigate to call logs and scrape
      3. Filter missed/voicemail only
      4. Deduplicate
      5. Assign telecaller via round-robin
      6. Submit to TruckMitr dashboard
    Returns number of leads successfully submitted.
    """
    log = get_logger()
    submitted_count = 0

    # ── 1. Validate MyOperator session ────────────────────────────────────────
    authenticated = ensure_authenticated(page, username, password, context)
    if not authenticated:
        log.error("Not authenticated with MyOperator. Skipping cycle.")
        return 0

    # ── 2. Navigate to call logs ──────────────────────────────────────────────
    scrape_cfg = config.get("scraping", {})
    page_timeout = scrape_cfg.get("page_load_timeout_ms", 30_000)
    table_timeout = scrape_cfg.get("table_wait_timeout_ms", 15_000)
    max_rows = scrape_cfg.get("max_rows_per_run", 100)

    nav_ok = navigate_to_call_logs(page, timeout=page_timeout)
    if not nav_ok:
        log.error("Navigation failed — attempting page reload…")
        try:
            page.reload(wait_until="domcontentloaded", timeout=page_timeout)
            page.wait_for_timeout(3000)
        except Exception as e:
            log.error(f"Reload failed too: {e}")
            return 0

    # ── 3. Wait for table ─────────────────────────────────────────────────────
    table_found = wait_for_table(page, timeout=table_timeout)
    if not table_found:
        log.warning("Table not found — trying scroll-to-load…")
        scroll_and_load(page)
        table_found = wait_for_table(page, timeout=table_timeout)
        if not table_found:
            log.error("Table still not found. Skipping cycle.")
            return 0

    # ── 4. Scrape ─────────────────────────────────────────────────────────────
    calls = extract_calls(page, max_rows=max_rows)
    if not calls:
        log.info("No call records found this cycle.")
        return 0

    log.info(f"Scraped {len(calls)} records. Filtering…")

    filter_statuses = config.get("filters", {}).get("call_statuses", ["missed", "voicemail"])
    dedup_file = config.get("deduplication", {}).get("store_file", "processed_ids.json")

    dup_count = skip_count = 0

    for call in calls:
        # Filter
        if not is_actionable(call.status, filter_statuses):
            skip_count += 1
            continue

        # Deduplicate
        session_id = generate_session_id(call.phone, call.timestamp)
        if is_duplicate(session_id, processed_ids):
            dup_count += 1
            continue

        # Assign telecaller
        telecaller, is_priority = assigner.assign(call.phone)
        repeat_count = assigner.get_caller_count(call.phone)
        call_type = map_status_to_type(call.status)

        # Build lead payload
        lead = LeadPayload(
            session_id=session_id,
            phone=call.phone,
            call_type=call_type,
            assigned_to=telecaller,
            timestamp=call.timestamp,
            is_priority=is_priority,
            repeat_count=repeat_count,
        )

        # Submit to TruckMitr dashboard
        success = submitter.submit_lead(lead)

        if success:
            # Only mark as processed after confirmed submission
            mark_processed(session_id, processed_ids, dedup_file)
            submitted_count += 1
        else:
            log.warning(
                f"Submission failed for {call.phone} — "
                f"will retry next cycle (not marking as processed)."
            )

    log.info(
        f"Cycle done → submitted={submitted_count}, "
        f"duplicates={dup_count}, skipped(connected)={skip_count}"
    )
    return submitted_count


# ──────────────────────────────────────────────────────────────────────────────
# Main Monitor Loop
# ──────────────────────────────────────────────────────────────────────────────

def run_monitor_loop(config: dict, single_run: bool = False) -> None:
    log = get_logger()
    log.info(f"MyOperator Monitor v{VERSION} starting…")

    mo_username = os.getenv("MYOPERATOR_PHONE")
    mo_password = os.getenv("MYOPERATOR_PASSWORD")

    if not mo_username or not mo_password:
        log.warning(
            "MYOPERATOR_PHONE / MYOPERATOR_PASSWORD not in .env — automated re-login unavailable."
        )

    dedup_file = config.get("deduplication", {}).get("store_file", "processed_ids.json")
    processed_ids: Set[str] = load_processed_ids(dedup_file)

    assigner = build_assigner_from_config(config)

    # Build TruckMitr submitter (uses its own browser context internally)
    submitter = build_submitter_from_config(config)
    headless = config.get("scraping", {}).get("headless", True)

    try:
        submitter.start(headless=headless)
        log.info("TruckMitr submitter started.")
    except Exception as e:
        log.critical(f"Could not start TruckMitr submitter: {e}")
        log.critical("Check TM_USERNAME/TM_PASSWORD or DASHBOARD_MOBILE/DASHBOARD_PASSWORD in .env and truckmitr.login_url in config.json.")
        sys.exit(1)

    interval = config.get("scraping", {}).get("interval_seconds", DEFAULT_INTERVAL)
    cycle_num = 0
    consecutive_errors = 0
    MAX_ERRORS = 5
    ERROR_BACKOFF = 30

    with sync_playwright() as pw:
        context = create_context(pw, headless=headless)
        page = context.new_page()
        page.set_default_timeout(30_000)
        page.set_default_navigation_timeout(30_000)

        log.info(f"MyOperator browser context ready. Headless={headless}")

        try:
            while not _shutdown_requested:
                cycle_num += 1
                log.info("─" * 60)
                log.info(f"Cycle #{cycle_num} starting at {_now()}")

                try:
                    submitted = run_scrape_cycle(
                        page=page,
                        context=context,
                        config=config,
                        processed_ids=processed_ids,
                        assigner=assigner,
                        submitter=submitter,
                        username=mo_username,
                        password=mo_password,
                    )
                    consecutive_errors = 0

                    if single_run:
                        log.info(f"--once: exiting after 1 cycle (submitted={submitted}).")
                        break

                    log.info(f"Sleeping {interval}s…")
                    _interruptible_sleep(interval)

                except KeyboardInterrupt:
                    log.info("KeyboardInterrupt — shutting down.")
                    break

                except Exception as e:
                    consecutive_errors += 1
                    log.error(
                        f"Unhandled error in cycle #{cycle_num} "
                        f"(consecutive={consecutive_errors}): {e}"
                    )
                    log.debug(traceback.format_exc())

                    if consecutive_errors >= MAX_ERRORS:
                        log.critical(
                            f"{consecutive_errors} consecutive errors — "
                            f"recreating browser context and backing off…"
                        )
                        try:
                            page.close()
                            context.close()
                        except Exception:
                            pass
                        time.sleep(ERROR_BACKOFF * consecutive_errors)
                        try:
                            context = create_context(pw, headless=headless)
                            page = context.new_page()
                            page.set_default_timeout(30_000)
                            page.set_default_navigation_timeout(30_000)
                            consecutive_errors = 0
                            log.info("Browser context recreated.")
                        except Exception as re_err:
                            log.critical(f"Cannot recreate context: {re_err}")
                            break
                    else:
                        _interruptible_sleep(ERROR_BACKOFF)

        finally:
            log.info("Shutting down — releasing resources…")
            try:
                page.close()
                context.close()
            except Exception:
                pass
            submitter.close()
            log.info(f"Done. Total cycles: {cycle_num}")


# ──────────────────────────────────────────────────────────────────────────────
# Utilities
# ──────────────────────────────────────────────────────────────────────────────

def _now() -> str:
    from datetime import datetime
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _interruptible_sleep(seconds: float) -> None:
    global _shutdown_requested
    elapsed = 0.0
    while elapsed < seconds and not _shutdown_requested:
        time.sleep(1.0)
        elapsed += 1.0


# ──────────────────────────────────────────────────────────────────────────────
# Entry Point
# ──────────────────────────────────────────────────────────────────────────────

def parse_args():
    parser = argparse.ArgumentParser(
        description=(
            f"MyOperator Call Log Monitor v{VERSION}\n"
            "Headless Playwright automation — scrapes missed calls,\n"
            "assigns telecallers, submits leads to TruckMitr dashboard."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--login",
        action="store_true",
        help="First-time MyOperator login (headed browser, handles OTP).",
    )
    parser.add_argument(
        "--login-tm",
        action="store_true",
        dest="login_tm",
        help="First-time TruckMitr dashboard login (headed browser).",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run a single scrape+submit cycle and exit (for testing).",
    )
    parser.add_argument(
        "--config",
        default=CONFIG_FILE,
        help=f"Config file path (default: {CONFIG_FILE}).",
    )
    parser.add_argument(
        "--interval",
        type=int,
        default=None,
        help="Override scraping interval in seconds.",
    )
    parser.add_argument(
        "--headed",
        action="store_true",
        help="Run with visible browser windows (for debugging).",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    load_dotenv()
    config = load_config(args.config)

    if args.interval:
        config.setdefault("scraping", {})["interval_seconds"] = args.interval
    if args.headed:
        config.setdefault("scraping", {})["headless"] = False

    log_cfg = config.get("logging", {})
    log = setup_logger(
        log_file=log_cfg.get("log_file", "logs/monitor.log"),
        level=log_cfg.get("level", "INFO"),
        max_bytes=log_cfg.get("max_bytes", 5 * 1024 * 1024),
        backup_count=log_cfg.get("backup_count", 5),
    )

    log.info("=" * 60)

    # Railway/Linux Fix: Ensure browsers are installed
    try:
        import subprocess
        log.info("Checking Playwright browsers...")
        subprocess.run(["playwright", "install", "chromium"], check=True)
    except Exception as e:
        log.error(f"Browser installation failed: {e}")

    signal.signal(signal.SIGINT, _handle_shutdown)
    signal.signal(signal.SIGTERM, _handle_shutdown)

    # ── Automatic Session Setup ───────────────────────────────────────────────
    if has_session_cookie_env() and not args.login and not args.login_tm:
        log.info("Creating MyOperator session from .env session cookie...")
        save_session_from_env("storage.json")
    elif not os.path.exists("storage.json") and not args.login and not args.login_tm:
        log.info("MyOperator session missing. Starting setup...")
        mo_user = os.getenv("MYOPERATOR_PHONE")
        mo_pass = os.getenv("MYOPERATOR_PASSWORD")
        manual_login(username=mo_user, password=mo_pass)

    if not os.path.exists("truckmitr_session.json") and not args.login and not args.login_tm:
        log.info("TruckMitr session missing. Starting setup...")
        from truckmitr_submitter import TM_STORAGE_FILE, _do_tm_login
        tm_user = os.getenv("DASHBOARD_MOBILE")
        tm_pass = os.getenv("DASHBOARD_PASSWORD")
        login_url = config.get("truckmitr", {}).get("login_url", "https://truckmitr.com/admin")

        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, slow_mo=80)
            context = browser.new_context(viewport={"width": 1280, "height": 800})
            page = context.new_page()
            success = _do_tm_login(page, tm_user, tm_pass, login_url)
            if not success:
                print("\nTruckMitr auto-login failed. Please log in manually in the browser.")
                input("Press ENTER once logged in to TruckMitr: ")
            context.storage_state(path=TM_STORAGE_FILE)
            log.info(f"TruckMitr session saved.")
            browser.close()

    # ── Specific Mode Handlers ────────────────────────────────────────────────
    if args.login:
        mo_user = os.getenv("MYOPERATOR_PHONE")
        mo_pass = os.getenv("MYOPERATOR_PASSWORD")
        manual_login(username=mo_user, password=mo_pass)
        return

    if args.login_tm:
        from truckmitr_submitter import TM_STORAGE_FILE, _do_tm_login
        tm_user = os.getenv("DASHBOARD_MOBILE")
        tm_pass = os.getenv("DASHBOARD_PASSWORD")
        login_url = config.get("truckmitr", {}).get("login_url", "https://truckmitr.com/admin")

        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, slow_mo=80)
            context = browser.new_context(viewport={"width": 1280, "height": 800})
            page = context.new_page()
            success = _do_tm_login(page, tm_user, tm_pass, login_url)
            if not success:
                print("\nTruckMitr auto-login failed. Please log in manually in the browser.")
                input("Press ENTER once logged in to TruckMitr: ")
            context.storage_state(path=TM_STORAGE_FILE)
            log.info(f"TruckMitr session saved.")
            browser.close()
        return

    run_monitor_loop(config=config, single_run=args.once)


if __name__ == "__main__":
    main()
