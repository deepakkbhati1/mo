"""
Deduplication module — prevents duplicate lead submissions.
Uses session IDs (UUIDs) for unique call identification.
Phone numbers are normalized to 10-digit format.
"""

import hashlib
import json
import os
import re
import uuid
from typing import Set, Dict

from custom_logger import get_logger

log = get_logger()

DEFAULT_SESSION_LEDGER = "session_ledger.json"


def generate_session_id() -> str:
    """
    Generate a unique session ID for a call.
    Uses UUID4 for guaranteed uniqueness across all runs.

    Returns:
        UUID string (e.g., "550e8400-e29b-41d4-a716-446655440000")
    """
    return str(uuid.uuid4())


def normalize_phone(phone: str) -> str:
    """
    Normalize phone number to consistent 10-digit format.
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


def load_session_ledger(ledger_file: str = DEFAULT_SESSION_LEDGER) -> Dict[str, dict]:
    """
    Load session ledger (maps session IDs to call details).

    Returns:
        Dict mapping session_id → {"phone", "timestamp", "status", "submitted", "submitted_at"}
    """
    if not os.path.exists(ledger_file):
        log.debug(
            f"Session ledger '{ledger_file}' not found — starting fresh.")
        return {}

    try:
        with open(ledger_file, "r", encoding="utf-8") as f:
            ledger = json.load(f)
        log.info(f"✓ Loaded {len(ledger)} sessions from ledger.")
        return ledger
    except Exception as e:
        log.warning(f"Failed to load session ledger: {e} — starting fresh.")
        return {}


def is_already_submitted(session_id: str, ledger: Dict[str, dict]) -> bool:
    """
    Check if session ID was already submitted.

    Args:
        session_id: UUID of the call
        ledger: Session ledger dict

    Returns:
        True if submission was successful before
    """
    if session_id not in ledger:
        return False
    return ledger[session_id].get("submitted", False)


def mark_session_submitted(session_id: str, ledger: Dict[str, dict], ledger_file: str = DEFAULT_SESSION_LEDGER) -> None:
    """
    Mark a session as successfully submitted.

    Args:
        session_id: UUID of the call
        ledger: Session ledger dict (modified in place)
        ledger_file: Path to ledger file
    """
    if session_id not in ledger:
        log.warning(f"Session {session_id} not in ledger")
        return

    ledger[session_id]["submitted"] = True
    ledger[session_id]["submitted_at"] = json.dumps({
        "timestamp": str(json.dumps({
            "timestamp": str(json.loads(json.dumps({}))),
        }))
    }, default=str)  # Will be overwritten by actual timestamp

    import datetime
    ledger[session_id]["submitted_at"] = datetime.datetime.now().isoformat()

    try:
        with open(ledger_file, "w", encoding="utf-8") as f:
            json.dump(ledger, f, indent=2)
        log.debug(f"✓ Marked session {session_id} as submitted")
    except Exception as e:
        log.error(f"Failed to update session ledger: {e}")


def add_session_to_ledger(session_id: str, phone: str, timestamp: str, status: str, ledger: Dict[str, dict], ledger_file: str = DEFAULT_SESSION_LEDGER) -> None:
    """
    Add a new session to the ledger.

    Args:
        session_id: UUID of the call
        phone: Phone number
        timestamp: Call timestamp
        status: Call status (missed, voicemail, etc.)
        ledger: Session ledger dict (modified in place)
        ledger_file: Path to ledger file
    """
    ledger[session_id] = {
        "phone": phone,
        "timestamp": timestamp,
        "status": status,
        "submitted": False,
        "submitted_at": None,
        "created_at": json.dumps(str(json.loads(json.dumps({}))))
    }

    import datetime
    ledger[session_id]["created_at"] = datetime.datetime.now().isoformat()

    try:
        with open(ledger_file, "w", encoding="utf-8") as f:
            json.dump(ledger, f, indent=2)
        log.debug(f"✓ Added session {session_id} to ledger")
    except Exception as e:
        log.error(f"Failed to add session to ledger: {e}")


def is_duplicate(call_id: str, processed_calls: Set[str]) -> bool:
    """Check if call_id was already processed."""
    return call_id in processed_calls


def mark_as_processed(call_id: str, processed_calls: Set[str], store_file: str) -> None:
    """Add call_id to processed set and save to disk."""
    processed_calls.add(call_id)

    try:
        with open(store_file, "w", encoding="utf-8") as f:
            json.dump({"call_ids": list(processed_calls)}, f, indent=2)
    except Exception as e:
        log.error(f"Failed to save dedup store: {e}")
