"""
Round-robin team assignment engine.
Persists assignment index across restarts.
"""

import json
import os
from datetime import datetime
from typing import Dict, List

from custom_logger import get_logger

log = get_logger()


class TeamAssigner:
    """Manages round-robin assignment of calls to team members."""

    def __init__(self, team_members: List[str], state_file: str):
        """
        Args:
            team_members: List of team member names
            state_file: JSON file to persist assignment index
        """
        if not team_members:
            raise ValueError("Team members list cannot be empty.")

        self.team_members = team_members
        self.state_file = state_file
        self.current_index = 0

        self._load_state()

    def _load_state(self) -> None:
        """Load assignment state from disk."""
        if os.path.exists(self.state_file):
            try:
                with open(self.state_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                self.current_index = data.get(
                    "index", 0) % len(self.team_members)
                log.debug(f"Loaded assignment index: {self.current_index}")
            except Exception as e:
                log.warning(
                    f"Failed to load assignment state: {e} — starting at 0")
                self.current_index = 0

    def _save_state(self) -> None:
        """Save assignment state to disk."""
        try:
            with open(self.state_file, "w", encoding="utf-8") as f:
                json.dump({"index": self.current_index}, f)
        except Exception as e:
            log.error(f"Failed to save assignment state: {e}")

    def assign_next(self) -> str:
        """
        Get next team member in round-robin order.
        Automatically saves state.
        """
        assigned = self.team_members[self.current_index]
        self.current_index = (self.current_index + 1) % len(self.team_members)
        self._save_state()

        log.debug(f"Assigned to: {assigned}")
        return assigned


def log_lead_assignment(phone: str, telecaller: str, log_file: str = "leads_log.json") -> None:
    """Record successful lead assignment in the same shape as the Selenium flow."""
    leads_log: Dict[str, Dict[str, object]] = {}

    if os.path.exists(log_file):
        try:
            with open(log_file, "r", encoding="utf-8") as f:
                leads_log = json.load(f)
        except Exception:
            leads_log = {}

    leads_log[phone] = {
        "telecaller": telecaller,
        "assigned_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "notified": False,
    }

    try:
        with open(log_file, "w", encoding="utf-8") as f:
            json.dump(leads_log, f, indent=4)
        log.info(f"Lead logged: {phone} -> {telecaller}")
    except Exception as e:
        log.error(f"Failed to log lead assignment for {phone}: {e}")
