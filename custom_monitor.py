"""
Custom Automation Monitor — Main orchestrator.
Persistent Browser Version for Real-Time Monitoring.
"""

import argparse
import json
import os
import signal
import sys
import time
import traceback
from typing import List, Optional, Dict, Set

from dotenv import load_dotenv
from playwright.sync_api import sync_playwright, BrowserContext, Page, Browser

from custom_logger import setup_logger, get_logger
from custom_myop_session import (
    manual_login as myop_manual_login,
    is_login_page as is_myop_login_page,
    has_session_cookie_env as has_myop_session_cookie_env,
    save_session_from_env as save_myop_session_from_env,
    session_storage_from_env as myop_session_storage_from_env,
)
from custom_myop_scraper import (
    navigate_to_logs,
    wait_for_table,
    scrape_calls,
    scroll_and_load,
)
from custom_dedup import (
    load_session_ledger,
    is_already_submitted,
    mark_session_submitted,
    add_session_to_ledger,
)
from custom_assignment import TeamAssigner, log_lead_assignment
from custom_dashboard_submitter import (
    login_to_dashboard,
    submit_lead,
    LeadData,
    save_dashboard_session,
    is_dashboard_login_page,
)

# ─────────────────────────────────────────────────────────────────────────────
# CONSTANTS
# ─────────────────────────────────────────────────────────────────────────────

CONFIG_FILE = "custom_config.json"
MYOP_SESSION_FILE = "myop_session.json"
DASHBOARD_SESSION_FILE = "dashboard_session.json"
VERSION = "1.1.0"

ACTIONABLE_STATUSES = {"missed", "voicemail", "missed_call", "no_answer", "vm"}

# Global shutdown flag
_shutdown_requested = False


# ─────────────────────────────────────────────────────────────────────────────
# CONFIG & LOGGING SETUP
# ─────────────────────────────────────────────────────────────────────────────

def load_config(config_file: str = CONFIG_FILE) -> dict:
    with open(config_file, "r", encoding="utf-8") as f:
        return json.load(f)

def load_env():
    load_dotenv()

def handle_shutdown(signum, frame):
    global _shutdown_requested
    _shutdown_requested = True
    print("\n\n⚠️  Shutdown signal received. Closing browsers...")

def is_actionable(status: str, filter_statuses: List[str]) -> bool:
    status_lower = status.lower().strip()
    for f in filter_statuses:
        if f.lower() in status_lower: return True
    for s in ACTIONABLE_STATUSES:
        if s in status_lower: return True
    return False

# ─────────────────────────────────────────────────────────────────────────────
# MONITORING LOGIC
# ─────────────────────────────────────────────────────────────────────────────

def process_cycle(
    config: dict,
    myop_page: Page,
    dashboard_page: Page,
    dashboard_context: BrowserContext,
    session_ledger: dict,
    team_assigner: TeamAssigner
) -> int:
    log = get_logger()
    myop_config = config["myoperator"]
    dashboard_config = config["your_dashboard"]
    leads_submitted = 0

    try:
        # ─── Step 1: Scrape MyOperator ───────────────────────────────────────
        log.info("Refreshing MyOperator logs...")
        if not navigate_to_logs(myop_page, myop_config["page_load_timeout_ms"]):
            return 0

        if not wait_for_table(myop_page, myop_config["table_wait_timeout_ms"]):
            return 0

        scroll_config = config["scraping"]
        scroll_and_load(myop_page, pause_ms=scroll_config.get("scroll_pause_ms", 1000), max_scrolls=1)
        calls = scrape_calls(myop_page, scroll_config["max_rows_per_run"])
        
        if not calls: return 0

        # Filter & Dedup
        filter_statuses = config.get("filters", {}).get("call_statuses", [])
        new_calls = []
        for call in calls:
            if is_actionable(call["status"], filter_statuses):
                sid = call["session_id"]
                if not is_already_submitted(sid, session_ledger):
                    add_session_to_ledger(sid, call["phone"], call["timestamp"], call["status"], session_ledger, config["deduplication"]["store_file"])
                    new_calls.append(call)

        if not new_calls:
            log.info("No new calls found.")
            return 0

        log.info(f"✓ Found {len(new_calls)} new calls to process")

        # ─── Step 2: Submit to Dashboard ─────────────────────────────────────
        # Ensure dashboard is still on the correct page
        try:
            if dashboard_page.is_closed():
                dashboard_page = dashboard_context.new_page()
            
            dashboard_page.goto(dashboard_config["leads_url"], wait_until="domcontentloaded", timeout=30000)
            
            if is_dashboard_login_page(dashboard_page):
                log.info("Dashboard session expired. Re-logging in...")
                mobile = os.getenv("DASHBOARD_MOBILE", "")
                password = os.getenv("DASHBOARD_PASSWORD", "")
                if login_to_dashboard(dashboard_page, mobile, password, dashboard_config["login_url"]):
                    save_dashboard_session(dashboard_context)
                    dashboard_page.goto(dashboard_config["leads_url"], wait_until="domcontentloaded")
                else:
                    log.error("Dashboard login failed.")
                    return 0
        except Exception as e:
            log.error(f"Dashboard recovery error: {e}")
            return 0

        submission_config = config.get("lead_submission", {})
        max_retries = submission_config.get("retry_max", 3)
        retry_delay = submission_config.get("retry_delay_seconds", 5)

        for idx, call in enumerate(new_calls, 1):
            log.info(f"[{idx}/{len(new_calls)}] Submitting: {call['phone']}")
            assigned = team_assigner.assign_next()
            lead = LeadData(
                session_id=call["session_id"],
                phone=call["phone"],
                source=config["lead_submission"]["default_source"],
                assigned_to=assigned,
                role=config["lead_submission"]["default_role"],
                call_type="voicemail" if "voicemail" in call["status"].lower() else "missed_call",
                timestamp=call["timestamp"],
            )

            success = False
            for attempt in range(1, max_retries + 1):
                try:
                    if dashboard_page.is_closed():
                        dashboard_page = dashboard_context.new_page()
                        dashboard_page.goto(dashboard_config["leads_url"])

                    if submit_lead(dashboard_page, lead):
                        log.info(f"✓ Lead submitted")
                        success = True
                        break
                except Exception as e:
                    log.warning(f"Attempt {attempt} failed: {e}")
                    if attempt < max_retries: time.sleep(retry_delay)

            if success:
                log_lead_assignment(call["phone"], assigned)
                mark_session_submitted(call["session_id"], session_ledger, config["deduplication"]["store_file"])
                leads_submitted += 1
                try: dashboard_page.goto(dashboard_config["leads_url"], wait_until="domcontentloaded")
                except: pass

    except Exception as e:
        log.error(f"Cycle error: {e}")
        log.debug(traceback.format_exc())

    return leads_submitted

# ─────────────────────────────────────────────────────────────────────────────
# MAIN
# ─────────────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Persistent MyOperator Monitor")
    parser.add_argument("--login", action="store_true", help="Refresh MyOperator session")
    parser.add_argument("--login-dashboard", action="store_true", help="Refresh dashboard session")
    parser.add_argument("--once", action="store_true", help="Run one monitoring cycle")
    parser.add_argument("--headed", action="store_true", help="Show browser")
    parser.add_argument("--interval", type=int, help="Override polling interval in seconds")
    args = parser.parse_args()

    load_env()
    config = load_config()
    setup_logger(config["logging"]["log_file"], config["logging"]["level"], config["logging"]["max_bytes"], config["logging"]["backup_count"])
    log = get_logger()

    if args.login:
        myop_manual_login(
            phone=os.getenv("MYOPERATOR_PHONE"),
            password=os.getenv("MYOPERATOR_PASSWORD"),
        )
        return
    
    signal.signal(signal.SIGINT, handle_shutdown)
    headless = config["scraping"].get("headless", False)
    if args.headed: headless = False
    interval = args.interval or config["scraping"]["interval_seconds"]

    session_ledger = load_session_ledger(config["deduplication"]["store_file"])
    team_assigner = TeamAssigner(config["assignment"]["team_members"], config["assignment"]["state_file"])

    log.info("🚀 Starting Persistent Monitor...")

    # Ensure browsers are installed (Fix for Railway)
    try:
        import subprocess
        log.info("Ensuring Playwright browsers are installed...")
        subprocess.run(["playwright", "install", "chromium"], check=True)
    except Exception as e:
        log.error(f"Browser installation check failed: {e}")

    with sync_playwright() as p:
        if args.login_dashboard:
            log.info("Starting dashboard login...")
            browser = p.chromium.launch(headless=False)
            context = browser.new_context()
            page = context.new_page()
            if login_to_dashboard(
                page,
                os.getenv("DASHBOARD_MOBILE", ""),
                os.getenv("DASHBOARD_PASSWORD", ""),
                config["your_dashboard"]["login_url"],
            ):
                save_dashboard_session(context)
                log.info("Dashboard session refreshed.")
            browser.close()
            return

        # Launch MyOperator
        log.info("Launching MyOperator browser...")
        myop_browser = p.chromium.launch(headless=headless)
        myop_storage = myop_session_storage_from_env()
        if myop_storage:
            save_myop_session_from_env(MYOP_SESSION_FILE)
        if not myop_storage and os.path.exists(MYOP_SESSION_FILE):
            with open(MYOP_SESSION_FILE, "r") as f: myop_storage = json.load(f)
        
        myop_context = myop_browser.new_context(storage_state=myop_storage)
        myop_page = myop_context.new_page()

        # Launch Dashboard
        log.info("Launching Dashboard browser...")
        dash_browser = p.chromium.launch(headless=headless)
        dash_storage = None
        if os.path.exists(DASHBOARD_SESSION_FILE):
            with open(DASHBOARD_SESSION_FILE, "r") as f: dash_storage = json.load(f)
        
        dash_context = dash_browser.new_context(storage_state=dash_storage)
        dash_page = dash_context.new_page()

        cycle = 0
        while not _shutdown_requested:
            try:
                cycle += 1
                log.info(f"\n--- CYCLE #{cycle} @ {time.strftime('%H:%M:%S')} ---")
                
                process_cycle(config, myop_page, dash_page, dash_context, session_ledger, team_assigner)

                if args.once:
                    break
                
            except Exception as e:
                log.error(f"Cycle #{cycle} failed with error: {e}")
                log.debug(traceback.format_exc())
            
            if not _shutdown_requested:
                log.info(f"Waiting {interval}s for next check...")
                for _ in range(interval):
                    if _shutdown_requested: break
                    time.sleep(1)

        myop_browser.close()
        dash_browser.close()
        log.info("Browsers closed. Bye!")

if __name__ == "__main__":
    main()
