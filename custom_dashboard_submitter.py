"""
Admin Dashboard lead submission via browser automation.
Submits extracted calls to your internal admin dashboard.
"""

import os
import json
import time
from datetime import datetime
from typing import Optional
from dataclasses import dataclass

from playwright.sync_api import Page, BrowserContext

from custom_logger import get_logger

log = get_logger()

DASHBOARD_STORAGE_FILE = "dashboard_session.json"
DASHBOARD_LOGIN_INDICATORS = ["/login", "/signin", "/auth"]


@dataclass
class LeadData:
    """Lead to submit to dashboard."""
    session_id: str  # Unique UUID for tracking
    phone: str
    source: str  # "TollFree"
    assigned_to: str  # Team member name
    role: str  # "driver" or "transporter"
    call_type: str  # "missed_call" or "voicemail"
    timestamp: str  # When the call came in


def is_dashboard_login_page(page: Page) -> bool:
    """Check if current page is the dashboard login page."""
    url = page.url.lower()
    is_path = "/admin" in url or "/social-leads" in url
    has_login_form = (
        page.query_selector('form[action*="admin_signin"]') is not None
        or (
            page.query_selector('input[name="mobile"]') is not None
            and page.query_selector('input[name="password"]') is not None
        )
    )
    return is_path and has_login_form


def login_to_dashboard(page: Page, mobile: str, password: str, login_url: str) -> bool:
    """
    Login to admin dashboard with mobile + password.

    Args:
        page: Playwright page object
        mobile: Mobile/phone login credential
        password: Password credential
        login_url: Dashboard login URL

    Returns:
        True if login successful
    """
    try:
        mobile = mobile.strip()
        if not mobile or not password:
            log.error("Dashboard mobile/password not set.")
            return False

        log.info(f"Navigating to dashboard login: {login_url}")
        page.goto(login_url, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(1500)

        # Fill the TruckMitr login form fields exactly as rendered on /admin.
        mobile_field = page.wait_for_selector(
            'form[action*="admin_signin"] input[name="mobile"], input[name="mobile"]',
            timeout=10000,
            state="visible",
        )
        if mobile_field:
            mobile_field.fill(mobile)
            if mobile_field.input_value().strip() != mobile:
                log.error("Mobile field was not filled correctly.")
                return False
            log.debug("Entered dashboard mobile")
        
        password_field = page.wait_for_selector(
            'form[action*="admin_signin"] input[name="password"], input[name="password"]',
            timeout=10000,
            state="visible",
        )
        if password_field:
            password_field.fill(password)
            if password_field.input_value() != password:
                log.error("Password field was not filled correctly.")
                return False
            log.debug("Entered password")

        page.wait_for_timeout(500)

        # Click Login button
        submit_btn = page.query_selector(
            'form[action*="admin_signin"] button[type="submit"], button[type="submit"]'
        )
        if submit_btn:
            log.info("Clicking login button...")
            submit_btn.click()
            
            # Wait for navigation (the URL should change or the login form should disappear)
            try:
                page.wait_for_load_state("networkidle", timeout=10000)
                page.wait_for_function(
                    """() => !(document.querySelector('input[name="mobile"]') &&
                               document.querySelector('input[name="password"]'))""",
                    timeout=10000,
                )
                
                # Verify if we are still on the login page
                if is_dashboard_login_page(page):
                    log.error("Login failed: Still on login page after clicking submit.")
                    return False
                
                log.info("✓ Dashboard login successful")
                return True
            except Exception as e:
                log.error(f"Login failed while waiting for dashboard: {e}")
                return False
        else:
            log.error("Could not find login button")
            return False

    except Exception as e:
        log.error(f"Dashboard login failed: {e}")
        return False


def _format_chat_datetime(raw_timestamp: str) -> str:
    """Return a dashboard-friendly datetime string for the flatpickr field."""
    raw = (raw_timestamp or "").strip()
    if not raw:
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    known_formats = [
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%d-%m-%Y %H:%M:%S",
        "%d-%m-%Y %H:%M",
        "%d/%m/%Y %H:%M:%S",
        "%d/%m/%Y %H:%M",
        "%d %b %Y %I:%M %p",
        "%d %b %Y %H:%M",
        "%d %B %Y %I:%M %p",
        "%d %B %Y %H:%M",
    ]
    for fmt in known_formats:
        try:
            return datetime.strptime(raw, fmt).strftime("%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue

    return raw


def _set_input_value(page: Page, selector: str, value: str, required: bool = True) -> bool:
    field = page.query_selector(selector)
    if not field or not field.is_visible():
        if required:
            log.error(f"Required field not found: {selector}")
        return False

    field.evaluate(
        """(el, val) => {
            el.removeAttribute('readonly');
            el.value = val;
            el.dispatchEvent(new Event('input', { bubbles: true }));
            el.dispatchEvent(new Event('change', { bubbles: true }));
        }""",
        value,
    )
    actual = (field.input_value() or "").strip()
    if required and actual != value:
        log.error(f"Field {selector} was not filled correctly. Got: {actual!r}")
        return False
    return True


def _select_by_label_or_value(page: Page, selector: str, value: str, required: bool = True) -> bool:
    field = page.query_selector(selector)
    if not field or not field.is_visible():
        if required:
            log.error(f"Required dropdown not found: {selector}")
        return False

    try:
        field.select_option(label=value)
    except Exception:
        try:
            field.select_option(value=value)
        except Exception as e:
            matched_value = field.evaluate(
                """(el, target) => {
                    const wanted = String(target).trim().toLowerCase();
                    const option = Array.from(el.options).find(opt =>
                        opt.text.trim().toLowerCase().includes(wanted) ||
                        wanted.includes(opt.text.trim().toLowerCase())
                    );
                    return option ? option.value : null;
                }""",
                value,
            )
            if not matched_value:
                if required:
                    log.error(f"Could not select {value!r} in {selector}: {e}")
                return False
            field.select_option(value=matched_value)

    selected = field.evaluate("el => el.options[el.selectedIndex]?.text?.trim() || el.value")
    log.debug(f"Selected {selector}: {selected}")
    return True


def _visible_validation_text(page: Page) -> str:
    selectors = [
        ".alert-danger",
        ".invalid-feedback",
        ".help-block",
        ".error",
        ".is-invalid",
        "[class*='invalid']",
    ]
    messages = []
    for selector in selectors:
        try:
            for el in page.query_selector_all(selector):
                if el.is_visible():
                    text = (el.text_content() or "").strip()
                    if text:
                        messages.append(text)
        except Exception:
            continue
    return " | ".join(dict.fromkeys(messages))


def submit_lead(page: Page, lead: LeadData) -> bool:
    """
    Fill and submit lead form on dashboard.

    Args:
        page: Playwright page object (should be on lead submission page)
        lead: LeadData object with form values

    Returns:
        True if submission successful
    """
    try:
        log.info(f"Submitting lead for {lead.phone} → {lead.assigned_to}")

        # Fill Mobile field
        mobile_selectors = [
            'input[name="phone"]',
            'input[name="mobile"]',
            'input[name="number"]',
            'input[placeholder*="mobile" i]',
            'input[placeholder*="phone" i]',
            'input[type="tel"]',
        ]

        mobile_found = False
        for selector in mobile_selectors:
            try:
                field = page.query_selector(selector)
                if field:
                    field.fill(lead.phone)
                    mobile_found = True
                    log.debug(f"✓ Filled mobile: {lead.phone}")
                    break
            except Exception:
                continue

        if not mobile_found:
            log.warning("Could not find mobile field on form. Checking if we are on the correct page.")
            # If we can't even find the mobile field, the submission will definitely fail.
            return False

        page.wait_for_timeout(300)

        # Fill Source field (if exists)
        source_selectors = [
            'input[name="source"]',
            'select[name="source"]',
            'input[placeholder*="source" i]',
            'select[placeholder*="source" i]',
            '#source',
        ]

        for selector in source_selectors:
            try:
                field = page.query_selector(selector)
                if field and field.is_visible():
                    if field.evaluate("el => el.tagName") == "SELECT":
                        field.select_option(label=lead.source)
                    else:
                        field.fill(lead.source)
                    log.debug(f"✓ Filled source: {lead.source}")
                    break
            except Exception:
                continue

        page.wait_for_timeout(300)

        # Fill Assign Lead field (dropdown)
        assign_selectors = [
            'select[name="assigned_id"]',
            'select[name="assigned_to"]',
            'select[name="assign_lead"]',
            'select[name="team_member"]',
            'select[name="staff_id"]',
            'select[id*="assign" i]',
            '[class*="assign"] select',
        ]

        for selector in assign_selectors:
            try:
                field = page.query_selector(selector)
                if field and field.is_visible():
                    # Try to select by text (team member name)
                    try:
                        field.select_option(label=lead.assigned_to)
                        log.debug(f"✓ Assigned to (label): {lead.assigned_to}")
                    except Exception:
                        field.select_option(value=lead.assigned_to)
                        log.debug(f"✓ Assigned to (value): {lead.assigned_to}")
                    break
            except Exception:
                continue

        page.wait_for_timeout(300)

        # Fill Role field
        role_selectors = [
            'input[name="role"]',
            'select[name="role"]',
            'input[placeholder*="role" i]',
            '#role',
        ]

        for selector in role_selectors:
            try:
                field = page.query_selector(selector)
                if field and field.is_visible():
                    if field.evaluate("el => el.tagName") == "SELECT":
                        role_value = lead.role.lower()
                        if role_value not in ("driver", "transporter"):
                            role_value = "driver"
                        field.select_option(value=role_value)
                    else:
                        field.fill(lead.role)
                    log.debug(f"✓ Filled role: {lead.role}")
                    break
            except Exception:
                continue

        page.wait_for_timeout(300)

        page.wait_for_timeout(500)

        # Click submit button
        submit_selectors = [
            'button[type="submit"]',
            'button:has-text("Submit")',
            'button:has-text("Save")',
            'button:has-text("Add Lead")',
            'button:has-text("Create")',
            '.btn-primary',
            'input[type="submit"]',
        ]

        for selector in submit_selectors:
            try:
                btn = page.query_selector(selector)
                if btn and btn.is_visible():
                    btn.click()
                    log.debug(f"✓ Clicked submit button: {selector}")
                    
                    # Wait for either a success message or a URL change
                    try:
                        page.wait_for_load_state("networkidle", timeout=5000)
                    except:
                        pass
                        
                    log.info(f"✓ Lead submitted successfully: {lead.phone}")
                    return True
            except Exception:
                continue

        log.error(f"✗ FAILED: Could not find submit button for {lead.phone}")
        return False

    except Exception as e:
        log.error(f"Error submitting lead: {e}")
        return False


def submit_lead(page: Page, lead: LeadData) -> bool:
    """
    Fill and submit the TruckMitr social lead form exactly as rendered on
    /social-leads/create. Remarks are intentionally left blank.
    """
    try:
        log.info(f"Submitting lead for {lead.phone} -> {lead.assigned_to}")

        leads_url = "https://truckmitr.com/social-leads"
        create_link_selector = 'a.btn.btn-primary[href="https://truckmitr.com/social-leads/create"]'

        log.info(f"Opening social leads page: {leads_url}")
        page.goto(leads_url, wait_until="domcontentloaded", timeout=30000)

        try:
            add_lead_link = page.wait_for_selector(
                create_link_selector,
                timeout=10000,
                state="visible",
            )
            add_lead_link.click()
        except Exception as e:
            log.error(f"Could not click Add New Lead button: {e}")
            return False

        try:
            page.wait_for_selector(
                'form[action*="social-leads/store"] input[name="mobile"]',
                timeout=10000,
                state="visible",
            )
        except Exception:
            log.warning("Social lead create form is not loaded.")
            return False

        _set_input_value(page, 'input[name="name"]', "", required=False)
        if not _set_input_value(page, 'input[name="mobile"]', lead.phone):
            return False

        if not _select_by_label_or_value(page, 'select[name="source"]', "TollFree"):
            return False
        if not _select_by_label_or_value(page, 'select[name="assigned_id"]', lead.assigned_to):
            return False

        role_field = page.query_selector('select[name="role"]')
        if not role_field or not role_field.is_visible():
            log.error("Required dropdown not found: select[name=\"role\"]")
            return False
        role_field.select_option(value="driver")
        selected_role = role_field.evaluate("el => el.value")
        if selected_role != "driver":
            log.error(f"Role was not selected correctly. Expected 'driver', got {selected_role!r}")
            return False

        log.debug("Selected role: driver")

        submit_btn = page.query_selector(
            'form[action*="social-leads/store"] button.btn.btn-primary[type="submit"]'
        )
        if not submit_btn or not submit_btn.is_visible():
            log.error(f"Could not find submit button for {lead.phone}")
            return False

        old_url = page.url
        try:
            with page.expect_navigation(wait_until="domcontentloaded", timeout=15000):
                submit_btn.evaluate(
                    """button => {
                        button.scrollIntoView({ block: 'center', inline: 'nearest' });
                        button.click();
                    }"""
                )
        except Exception:
            try:
                page.wait_for_load_state("networkidle", timeout=5000)
            except Exception:
                pass

        page.wait_for_timeout(1000)
        validation = _visible_validation_text(page)
        if validation:
            log.error(f"Lead submission validation failed for {lead.phone}: {validation}")
            return False

        still_on_form = page.query_selector('form[action*="social-leads/store"]') is not None
        if page.url == old_url and still_on_form:
            log.error(f"Lead submission did not leave the create form for {lead.phone}.")
            return False

        log.info(f"Lead submitted successfully: {lead.phone}")
        return True

    except Exception as e:
        log.error(f"Error submitting lead: {e}")
        return False


def save_dashboard_session(context: BrowserContext) -> None:
    """Save dashboard browser session."""
    try:
        storage = context.storage_state()
        with open(DASHBOARD_STORAGE_FILE, "w", encoding="utf-8") as f:
            json.dump(storage, f, indent=2)
        log.debug(f"Saved dashboard session to {DASHBOARD_STORAGE_FILE}")
    except Exception as e:
        log.error(f"Failed to save dashboard session: {e}")
