"""Native Home Assistant Repairs issue helpers for GridIQ (auto-create & auto-clear)."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

ISSUE_AXLE_TOKEN_INVALID = "axle_token_invalid"
ISSUE_INVERTER_OFFLINE = "inverter_offline"
ISSUE_SOLCAST_POLL_FAILED = "solcast_poll_failed"
ISSUE_BASELINE_RESTORE_PENDING = "baseline_restore_pending"


def _get_issue_registry() -> Any | None:
    try:
        from homeassistant.helpers import issue_registry as ir

        return ir
    except Exception:  # noqa: BLE001
        return None


def raise_repair_issue(
    hass: HomeAssistant | None,
    issue_id: str,
    *,
    translation_key: str,
    severity: str = "warning",
    translation_placeholders: dict[str, str] | None = None,
) -> bool:
    """Create or update an actionable Home Assistant Repair issue (safe no-op if unavailable)."""
    if hass is None:
        return False
    ir = _get_issue_registry()
    if ir is None:
        return False
    sev_enum = getattr(ir, "IssueSeverity", None)
    sev_val = severity
    if sev_enum is not None:
        sev_val = getattr(sev_enum, str(severity).upper(), getattr(sev_enum, "WARNING", severity))
    try:
        ir.async_create_issue(
            hass,
            DOMAIN,
            issue_id,
            is_fixable=False,
            is_persistent=False,
            severity=sev_val,
            translation_key=translation_key,
            translation_placeholders=translation_placeholders or {},
        )
        return True
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("GridIQ Repairs: could not create issue %s: %s", issue_id, err)
        return False


def clear_repair_issue(hass: HomeAssistant | None, issue_id: str) -> bool:
    """Delete an existing GridIQ Repair issue once the underlying fault has recovered."""
    if hass is None:
        return False
    ir = _get_issue_registry()
    if ir is None:
        return False
    try:
        ir.async_delete_issue(hass, DOMAIN, issue_id)
        return True
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("GridIQ Repairs: could not delete issue %s: %s", issue_id, err)
        return False
