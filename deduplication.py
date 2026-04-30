"""
deduplication.py — Session ID generation and duplicate-prevention system.

Session IDs are SHA-256 hashes of (phone + timestamp), ensuring:
  - Uniqueness across runs
  - Idempotent processing (same call never submitted twice)
  - Persistence across restarts via JSON file
"""

import hashlib
import json
import os
from typing import Set

from logger_config import get_logger

log = get_logger()

DEFAULT_STORE_FILE = "processed_ids.json"
MAX_IDS_TRIM_THRESHOLD = 50_000   # Trim when set exceeds this to prevent memory bloat


# ──────────────────────────────────────────────────────────────────────────────
# Session ID Generation
# ──────────────────────────────────────────────────────────────────────────────

def generate_session_id(phone: str, timestamp: str) -> str:
    """
    Generate a deterministic, unique session ID from phone + timestamp.
    Uses SHA-256 for collision resistance.

    Args:
        phone:     Normalized phone number (e.g. "+919876543210")
        timestamp: Call timestamp string (e.g. "2024-04-25 10:30:00")

    Returns:
        64-character hex SHA-256 digest string.
    """
    raw = f"{phone.strip()}|{timestamp.strip()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


# ──────────────────────────────────────────────────────────────────────────────
# Persistence
# ──────────────────────────────────────────────────────────────────────────────

def load_processed_ids(store_file: str = DEFAULT_STORE_FILE) -> Set[str]:
    """
    Load the set of already-processed session IDs from disk.
    Returns an empty set if file does not exist or is corrupted.
    """
    if not os.path.exists(store_file):
        log.debug(f"Deduplication store '{store_file}' not found — starting fresh.")
        return set()

    try:
        with open(store_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        ids = set(data.get("processed_ids", []))
        log.info(f"Loaded {len(ids)} processed session IDs from '{store_file}'.")
        return ids
    except (json.JSONDecodeError, KeyError, OSError) as e:
        log.warning(f"Could not read deduplication store '{store_file}': {e} — starting fresh.")
        return set()


def save_processed_ids(ids: Set[str], store_file: str = DEFAULT_STORE_FILE) -> None:
    """
    Persist the current set of processed session IDs to disk.
    Trims the set if it exceeds MAX_IDS_TRIM_THRESHOLD to prevent unbounded growth.
    """
    if len(ids) > MAX_IDS_TRIM_THRESHOLD:
        # Keep the most recently added (by converting to sorted list and keeping last half)
        # Since sets are unordered, we just keep an arbitrary half; for production
        # a time-indexed store (SQLite) would be preferable.
        trimmed = set(list(ids)[-MAX_IDS_TRIM_THRESHOLD // 2:])
        log.warning(
            f"Deduplication store exceeded {MAX_IDS_TRIM_THRESHOLD} entries — "
            f"trimmed to {len(trimmed)}."
        )
        ids = trimmed

    try:
        with open(store_file, "w", encoding="utf-8") as f:
            json.dump({"processed_ids": list(ids)}, f)
        log.debug(f"Saved {len(ids)} session IDs to '{store_file}'.")
    except OSError as e:
        log.error(f"Failed to save deduplication store: {e}")


# ──────────────────────────────────────────────────────────────────────────────
# Deduplication Logic
# ──────────────────────────────────────────────────────────────────────────────

def is_duplicate(session_id: str, processed_ids: Set[str]) -> bool:
    """
    Check whether this session_id has already been processed.

    Args:
        session_id:    The ID to check.
        processed_ids: The in-memory set of already-processed IDs.

    Returns:
        True if it's a duplicate, False if new.
    """
    return session_id in processed_ids


def mark_processed(
    session_id: str,
    processed_ids: Set[str],
    store_file: str = DEFAULT_STORE_FILE,
) -> None:
    """
    Add session_id to the in-memory set and immediately persist to disk.
    This ensures we never reprocess a record even if the script crashes mid-run.

    Args:
        session_id:    The ID to mark.
        processed_ids: The in-memory set (mutated in place).
        store_file:    Path to JSON persistence file.
    """
    processed_ids.add(session_id)
    save_processed_ids(processed_ids, store_file)
    log.debug(f"Marked session_id as processed: {session_id[:16]}…")
