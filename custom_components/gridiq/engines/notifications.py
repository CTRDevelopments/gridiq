"""Shared opt-in push notification delivery, target discovery & quiet-hours helpers.

Used by both Grid Flexibility Event Reminders (`engines/flexibility.py`) and
Proactive Health & Anomaly Push Alerts (`engines/health_alerts.py`) so Companion App
`tag` replacement, HA `2026.5+` notify entities, Persistent Notification fallback,
and `22:30-07:00` quiet hours stay consistent across the entire integration.
"""

from __future__ import annotations

import datetime
import logging
from typing import Any

from ..const import FLEX_NOTIFY_ALL_MOBILE_APPS, FLEX_NOTIFY_PERSISTENT

_LOGGER = logging.getLogger(__name__)


def list_mobile_app_notify_services(hass: Any) -> list[str]:
    """Return sorted list of registered `notify.mobile_app_*` service names."""
    services_obj = getattr(hass, "services", None)
    if services_obj is None:
        return []
    out: list[str] = []
    if hasattr(services_obj, "async_services"):
        try:
            notify_map = services_obj.async_services().get("notify") or {}
            for svc_name in sorted(notify_map.keys()):
                if str(svc_name).startswith("mobile_app_"):
                    out.append(f"notify.{svc_name}")
        except Exception:  # pragma: no cover
            pass
    return out


def discover_notify_target_options(hass: Any | None) -> list[dict[str, str]]:
    """Build SelectSelector dropdown options listing phones/tablets first, then HA Panel & All."""
    options: list[dict[str, str]] = []
    seen: set[str] = set()

    if hass is not None:
        for full_svc in list_mobile_app_notify_services(hass):
            if full_svc in seen:
                continue
            seen.add(full_svc)
            pretty = full_svc.replace("notify.mobile_app_", "").replace("_", " ").strip().title()
            options.append({"value": full_svc, "label": f"Mobile App: {pretty} ({full_svc})"})

        states_obj = getattr(hass, "states", None)
        if states_obj is not None and hasattr(states_obj, "async_all"):
            try:
                for st in sorted(states_obj.async_all("notify"), key=lambda s: s.entity_id):
                    val = f"entity:{st.entity_id}"
                    if val in seen:
                        continue
                    seen.add(val)
                    fname = str(st.attributes.get("friendly_name") or st.name or st.entity_id)
                    options.append({"value": val, "label": f"Notify Entity: {fname} ({st.entity_id})"})
            except Exception:  # pragma: no cover
                pass

    options.append(
        {
            "value": FLEX_NOTIFY_PERSISTENT,
            "label": "Home Assistant Notifications Panel (No Mobile App Needed)",
        }
    )
    options.append(
        {
            "value": FLEX_NOTIFY_ALL_MOBILE_APPS,
            "label": "All Companion App Mobile Devices (Auto-Detect + HA Panel Fallback)",
        }
    )
    return options


def resolve_notify_targets(
    hass: Any,
    raw_targets: Any,
    *,
    enabled: bool = True,
) -> list[str]:
    """Resolve explicitly selected notification targets; returns [] when disabled or unselected."""
    if not enabled:
        return []

    if isinstance(raw_targets, str):
        configured = [raw_targets] if raw_targets.strip() else []
    elif isinstance(raw_targets, (list, tuple, set)):
        configured = [str(x).strip() for x in raw_targets if str(x).strip()]
    else:
        configured = []

    if not configured:
        return []

    resolved: list[str] = []
    for tok in configured:
        if tok == FLEX_NOTIFY_ALL_MOBILE_APPS:
            mobiles = list_mobile_app_notify_services(hass)
            if mobiles:
                for m in mobiles:
                    if m not in resolved:
                        resolved.append(m)
            elif FLEX_NOTIFY_PERSISTENT not in resolved:
                resolved.append(FLEX_NOTIFY_PERSISTENT)
        elif tok not in resolved:
            resolved.append(tok)

    return resolved


def is_quiet_hours(now: datetime.datetime) -> bool:
    """Return True during overnight quiet hours (22:30-06:59 local time)."""
    mins = now.hour * 60 + now.minute
    return mins >= (22 * 60 + 30) or mins < (7 * 60)


async def async_deliver_notification(
    hass: Any,
    targets: list[str],
    *,
    title: str,
    message: str,
    tag: str,
    group: str = "gridiq-alerts",
    url: str = "/lovelace/0",
) -> int:
    """Deliver notification to Companion App services, HA 2026.5+ notify entities, or Persistent Panel."""
    delivered = 0
    for target in targets:
        try:
            if target == FLEX_NOTIFY_PERSISTENT:
                if hass.services.has_service("persistent_notification", "create"):
                    await hass.services.async_call(
                        "persistent_notification",
                        "create",
                        {
                            "title": title,
                            "message": message,
                            "notification_id": tag,
                        },
                        blocking=False,
                    )
                    delivered += 1
            elif target.startswith("entity:notify."):
                eid = target.split(":", 1)[1]
                if hass.services.has_service("notify", "send_message"):
                    await hass.services.async_call(
                        "notify",
                        "send_message",
                        {
                            "entity_id": eid,
                            "title": title,
                            "message": message,
                        },
                        blocking=False,
                    )
                    delivered += 1
            elif target.startswith("notify."):
                svc_name = target.split(".", 1)[1]
                if hass.services.has_service("notify", svc_name):
                    payload: dict[str, Any] = {
                        "title": title,
                        "message": message,
                    }
                    if svc_name.startswith("mobile_app_"):
                        payload["data"] = {
                            "tag": tag,
                            "group": group,
                            "url": url,
                            "clickAction": url,
                        }
                    await hass.services.async_call(
                        "notify",
                        svc_name,
                        payload,
                        blocking=False,
                    )
                    delivered += 1
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("GridIQ failed sending notification (%s) to %s: %s", group, target, err)
    return delivered
