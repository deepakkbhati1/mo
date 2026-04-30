"""
assignment.py — Round-robin telecaller assignment engine.

Features:
  - Telecaller list loaded from config.json
  - Assignment index persisted across restarts in assignment_state.json
  - Thread-safe (single-process use)
  - Repeat caller detection and priority tagging
"""

import json
import os
from typing import Dict, List, Optional, Tuple

from logger_config import get_logger

log = get_logger()

DEFAULT_STATE_FILE = "assignment_state.json"


class TelecallerAssigner:
    """
    Manages round-robin assignment of telecallers to incoming leads.
    Persists the current index so assignments survive restarts.
    """

    def __init__(
        self,
        telecallers: List[str],
        state_file: str = DEFAULT_STATE_FILE,
        repeat_threshold: int = 2,
    ) -> None:
        """
        Args:
            telecallers:       List of telecaller names (from config).
            state_file:        JSON file to persist assignment state.
            repeat_threshold:  Number of calls from same phone to tag as "priority".
        """
        if not telecallers:
            raise ValueError("Telecaller list cannot be empty.")

        self.telecallers = telecallers
        self.state_file = state_file
        self.repeat_threshold = repeat_threshold

        self._current_index: int = 0
        self._caller_counts: Dict[str, int] = {}   # phone → call count

        self._load_state()

    # ── Persistence ──────────────────────────────────────────────────────────

    def _load_state(self) -> None:
        """Restore assignment index and caller counts from disk."""
        if not os.path.exists(self.state_file):
            log.debug(f"Assignment state file not found — starting at index 0.")
            return

        try:
            with open(self.state_file, "r", encoding="utf-8") as f:
                state = json.load(f)

            raw_index = state.get("current_index", 0)
            # Clamp to valid range in case telecaller list changed
            self._current_index = raw_index % len(self.telecallers)
            self._caller_counts = state.get("caller_counts", {})

            log.info(
                f"Assignment state restored: index={self._current_index}, "
                f"tracked callers={len(self._caller_counts)}"
            )
        except (json.JSONDecodeError, KeyError, OSError) as e:
            log.warning(f"Could not load assignment state: {e} — resetting to 0.")
            self._current_index = 0
            self._caller_counts = {}

    def _save_state(self) -> None:
        """Persist current assignment index and caller counts to disk."""
        state = {
            "current_index": self._current_index,
            "caller_counts": self._caller_counts,
            "telecallers_snapshot": self.telecallers,  # For auditing
        }
        try:
            with open(self.state_file, "w", encoding="utf-8") as f:
                json.dump(state, f, indent=2)
            log.debug(f"Assignment state saved (index={self._current_index}).")
        except OSError as e:
            log.error(f"Failed to save assignment state: {e}")

    # ── Core Assignment ───────────────────────────────────────────────────────

    def get_next_telecaller(self) -> str:
        """
        Return the next telecaller in round-robin order.
        Advances and persists the index.
        """
        name = self.telecallers[self._current_index]
        self._current_index = (self._current_index + 1) % len(self.telecallers)
        self._save_state()
        log.debug(f"Assigned telecaller: {name} (next index: {self._current_index})")
        return name

    def assign(self, phone: str) -> Tuple[str, bool]:
        """
        Assign the next available telecaller to the given phone number.
        Also tracks repeat callers and returns a priority flag.

        Args:
            phone: Normalized phone number.

        Returns:
            Tuple of (telecaller_name: str, is_priority: bool)
        """
        # Track call count
        self._caller_counts[phone] = self._caller_counts.get(phone, 0) + 1
        call_count = self._caller_counts[phone]
        is_priority = call_count >= self.repeat_threshold

        telecaller = self.get_next_telecaller()

        if is_priority:
            log.info(
                f"🔴 PRIORITY: {phone} has called {call_count} times → assigned to {telecaller}"
            )
        else:
            log.info(f"Assigned {phone} → {telecaller}")

        # Persist caller counts with state
        self._save_state()

        return telecaller, is_priority

    def get_caller_count(self, phone: str) -> int:
        """Return the number of times this phone has called."""
        return self._caller_counts.get(phone, 0)

    @property
    def current_index(self) -> int:
        return self._current_index

    @property
    def telecaller_count(self) -> int:
        return len(self.telecallers)


def build_assigner_from_config(config: dict) -> TelecallerAssigner:
    """
    Factory: build a TelecallerAssigner from the loaded config dictionary.
    """
    telecallers = config.get("telecallers", [])
    state_file = config.get("deduplication", {}).get(
        "assignment_state_file", DEFAULT_STATE_FILE
    )
    repeat_threshold = config.get("filters", {}).get("priority_repeat_threshold", 2)

    assigner = TelecallerAssigner(
        telecallers=telecallers,
        state_file=state_file,
        repeat_threshold=repeat_threshold,
    )
    log.info(
        f"Telecaller assigner initialized: {len(telecallers)} callers, "
        f"starting at index {assigner.current_index}"
    )
    return assigner
