"""Explicit user permission gate and action audit log for voice-triggered app integrations."""

from __future__ import annotations

import json
import os
import stat
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .config import config_dir, data_dir, ensure_secure_dir

VALID_POLICIES = ("ask", "always_allow", "deny")
VALID_DECISIONS = ("allow_once", "always_allow", "deny")


@dataclass
class PendingRequest:
    request_id: str
    app_id: str
    app_name: str
    utterance: str
    created_at: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class PermissionStore:
    """
    Stores per-app integration policies (`ask`, `always_allow`, `deny`),
    pending interactive confirmation requests, and recent action logs.
    """

    def __init__(
        self,
        perm_path: Path | None = None,
        log_path: Path | None = None,
        max_log_items: int = 200,
    ) -> None:
        self.perm_path = perm_path or (config_dir() / "permissions.json")
        self.log_path = log_path or (data_dir() / "action_log.json")
        self.max_log_items = max_log_items
        self._policies: dict[str, dict[str, Any]] = {}
        self._logs: list[dict[str, Any]] = []
        self._pending: dict[str, PendingRequest] = {}
        self._load()

    def _load(self) -> None:
        if self.perm_path.exists():
            try:
                raw = json.loads(self.perm_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    self._policies = raw
            except Exception:
                self._policies = {}
        if self.log_path.exists():
            try:
                raw_log = json.loads(self.log_path.read_text(encoding="utf-8"))
                if isinstance(raw_log, list):
                    self._logs = raw_log[: self.max_log_items]
            except Exception:
                self._logs = []

    def _save_policies(self) -> None:
        ensure_secure_dir(self.perm_path.parent)
        self.perm_path.write_text(json.dumps(self._policies, indent=2), encoding="utf-8")
        try:
            os.chmod(self.perm_path, stat.S_IRUSR | stat.S_IWUSR)
        except OSError:
            pass

    def _save_logs(self) -> None:
        ensure_secure_dir(self.log_path.parent)
        self.log_path.write_text(json.dumps(self._logs[: self.max_log_items], indent=2), encoding="utf-8")
        try:
            os.chmod(self.log_path, stat.S_IRUSR | stat.S_IWUSR)
        except OSError:
            pass

    def get_policy(self, app_id: str) -> str:
        rec = self._policies.get(app_id)
        if not rec:
            return "ask"
        pol = rec.get("policy", "ask")
        return pol if pol in VALID_POLICIES else "ask"

    def set_policy(self, app_id: str, policy: str, app_name: str = "") -> dict[str, Any]:
        if policy not in VALID_POLICIES:
            raise ValueError(f"Invalid permission policy '{policy}'. Must be one of {VALID_POLICIES}")
        existing_name = self._policies.get(app_id, {}).get("app_name", app_id)
        rec = {
            "app_id": app_id,
            "app_name": app_name or existing_name,
            "policy": policy,
            "updated_at": time.time(),
        }
        self._policies[app_id] = rec
        self._save_policies()
        return rec

    def list_policies(self) -> list[dict[str, Any]]:
        return sorted(self._policies.values(), key=lambda r: r.get("app_name", "").lower())

    def create_pending(self, app_id: str, app_name: str, utterance: str) -> PendingRequest:
        req = PendingRequest(
            request_id=uuid.uuid4().hex[:12],
            app_id=app_id,
            app_name=app_name,
            utterance=utterance,
            created_at=time.time(),
        )
        self._pending[req.request_id] = req
        return req

    def list_pending(self) -> list[dict[str, Any]]:
        return [p.to_dict() for p in self._pending.values()]

    def resolve_pending(
        self,
        request_id: str,
        decision: str,
        remember: bool = False,
    ) -> dict[str, Any]:
        if decision not in VALID_DECISIONS:
            raise ValueError(f"Invalid decision '{decision}'. Must be one of {VALID_DECISIONS}")
        req = self._pending.pop(request_id, None)
        if not req:
            raise ValueError(f"Pending permission request '{request_id}' not found")

        policy_changed = False
        if decision == "always_allow":
            self.set_policy(req.app_id, "always_allow", req.app_name)
            policy_changed = True
        elif decision == "deny" and remember:
            self.set_policy(req.app_id, "deny", req.app_name)
            policy_changed = True

        return {
            "request": req.to_dict(),
            "decision": decision,
            "approved": decision in ("allow_once", "always_allow"),
            "policy_changed": policy_changed,
            "policy": self.get_policy(req.app_id),
        }

    def record_action(
        self,
        app_id: str,
        app_name: str,
        utterance: str,
        decision: str,
        status: str,
        error: str = "",
    ) -> dict[str, Any]:
        entry = {
            "ts": time.time(),
            "app_id": app_id,
            "app_name": app_name,
            "utterance": utterance,
            "decision": decision,
            "status": status,
            "error": error,
        }
        self._logs.insert(0, entry)
        del self._logs[self.max_log_items :]
        self._save_logs()
        return entry

    def list_log(self, limit: int = 50) -> list[dict[str, Any]]:
        return self._logs[:limit]
