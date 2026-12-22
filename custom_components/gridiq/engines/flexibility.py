"""Provider-agnostic Grid Flexibility & VPP engine (Octopus Octoplus, EDF Power Perks, Axle VPP & Event Alerts)."""

from __future__ import annotations

from dataclasses import dataclass
import datetime
import json
import logging
from typing import TYPE_CHECKING, Any

import aiohttp
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import dt as dt_util

from ..const import (
    AXLE_MODE_EVENTS_ONLY,
    AXLE_MODE_SELF_DISPATCH,
    AXLE_VPP_API_URL,
    CONF_AXLE_API_TOKEN,
    CONF_AXLE_DISPATCH_MODE,
    CONF_AXLE_EVENT_ENTITY,
    CONF_ENABLE_AXLE_VPP,
    CONF_ENABLE_FLEX_NOTIFICATIONS,
    CONF_FLEX_NOTIFY_LEAD_MIN,
    CONF_FLEX_NOTIFY_TARGETS,
    CONF_FREE_ENERGY_CALENDAR,
    CONF_OCTOPLUS_POINTS_ENTITY,
    CONF_POWER_DOWN_CALENDAR,
    DEFAULT_ENABLE_FLEX_NOTIFICATIONS,
    DEFAULT_FLEX_EVENT_NOTIFICATIONS,
    DEFAULT_FLEX_EXPORT_BONUS_P,
    DEFAULT_FLEX_NOTIFY_LEAD_MIN,
    FLEX_NOTIFY_ALL_MOBILE_APPS,
    FLEX_NOTIFY_PERSISTENT,
    OCTOPOINTS_PER_GBP,
)
from .helpers import parse_local_naive

if TYPE_CHECKING:
    from ..coordinator import GridIQCoordinator

_LOGGER = logging.getLogger(__name__)

VPP_YIELD_PRE_BUFFER_MIN = 5
VPP_YIELD_POST_BUFFER_MIN = 30
SHORT_NOTICE_HORIZON_HRS = 4.0

_JOIN_SERVICE_POWER_DOWN = "join_octoplus_power_down_session_event"
_JOIN_SERVICE_POWER_UP = "join_octoplus_weekend_happy_hour_event"
_JOIN_SERVICE_LEGACY_SAVING = "join_octoplus_saving_session_event"
_LEAVE_SERVICES_POWER_UP: tuple[str, ...] = (
    "cancel_octoplus_weekend_happy_hour_event",
    "leave_octoplus_weekend_happy_hour_event",
    "cancel_octoplus_power_up_session_event",
    "leave_octoplus_power_up_session_event",
)
_LEAVE_SERVICES_POWER_DOWN: tuple[str, ...] = (
    "cancel_octoplus_power_down_session_event",
    "leave_octoplus_power_down_session_event",
    "cancel_octoplus_saving_session_event",
    "leave_octoplus_saving_session_event",
)
_LEAVE_CUTOFF_MINUTES = 5


def _span_key(provider: str, direction: str, st: datetime.datetime, et: datetime.datetime) -> str:
    return f"{provider}|{direction}|{st.strftime('%Y%m%d%H%M')}-{et.strftime('%Y%m%d%H%M')}"


def _discover_octopus_leave_service(hass: Any, is_power_up: bool) -> str:
    """Return a registered `octopus_energy` cancel/leave service if upstream provides one."""
    candidates = _LEAVE_SERVICES_POWER_UP if is_power_up else _LEAVE_SERVICES_POWER_DOWN
    services = getattr(hass, "services", None)
    if services is None or not hasattr(services, "has_service"):
        return ""
    for svc_name in candidates:
        try:
            if services.has_service("octopus_energy", svc_name):
                return svc_name
        except Exception:  # noqa: BLE001
            continue
    return ""


def _read_manual_state(coordinator: Any) -> dict[str, Any]:
    """Merge persisted storage manual state with in-memory coordinator.data['flex_joined_codes']."""
    stor = getattr(coordinator, "storage", None)
    if stor is not None and hasattr(stor, "get_flex_manual_state"):
        base = stor.get_flex_manual_state()
    else:
        base = {
            "joined_codes": set(),
            "joined_spans": {},
            "opted_out_codes": set(),
            "opted_out_spans": {},
            "happy_hour_codes": set(),
            "happy_hour_spans": {},
        }
    base.setdefault("happy_hour_codes", set())
    base.setdefault("happy_hour_spans", {})
    mem_codes = set(coordinator.data.get("flex_joined_codes") or set())
    base["joined_codes"] = set(base["joined_codes"]) | mem_codes
    return base


def _persist_manual_state(
    coordinator: Any,
    state: dict[str, Any],
    *,
    now_dt: datetime.datetime | None = None,
) -> None:
    coordinator.data["flex_joined_codes"] = set(state["joined_codes"])
    stor = getattr(coordinator, "storage", None)
    if stor is not None and hasattr(stor, "save_flex_manual_state"):
        stor.save_flex_manual_state(
            joined_codes=set(state["joined_codes"]),
            joined_spans=dict(state["joined_spans"]),
            opted_out_codes=set(state["opted_out_codes"]),
            opted_out_spans=dict(state["opted_out_spans"]),
            happy_hour_codes=set(state.get("happy_hour_codes") or set()),
            happy_hour_spans=dict(state.get("happy_hour_spans") or {}),
            now_dt=now_dt,
        )


@dataclass
class FlexibilityEvent:
    """Normalized grid flexibility event (Octopus Power Up/Down, Axle VPP, or generic calendar)."""

    event_id: str
    provider: str  # "octopus" | "axle" | "calendar"
    direction: str  # "power_up" | "power_down"
    start: datetime.datetime  # local naive
    end: datetime.datetime  # local naive
    joined: bool = True
    can_join: bool = False
    event_code: str = ""
    target_entity: str = ""
    join_service: str = ""
    leave_service: str = ""
    can_leave: bool = False
    opted_out_locally: bool = False
    leave_cutoff_hm: str = ""
    provider_cancel_supported: bool = False
    reward_p_per_kwh: float = 0.0
    octopoints_per_kwh: float | None = None
    dispatch_mode: str = AXLE_MODE_SELF_DISPATCH
    label: str = ""
    session_subtype: str = ""  # "happy_hour" | "power_up" | "axle_import" | "free_calendar" | ""
    import_cap_applies: bool = True
    effective_import_cap_kwh: float = 0.0
    short_notice: bool = False
    suppressed_by_overlap: bool = False
    overlap_note: str = ""
    # Rolling baseline & true profitability fields
    baseline_days_sampled: int = 0
    baseline_target_days: int = 10
    baseline_day_type: str = "weekday"
    baseline_net_kwh: float | None = None
    baseline_export_kwh: float | None = None
    planned_energy_kwh: float = 0.0
    incremental_shift_kwh: float | None = None
    est_bonus_gbp: float | None = None
    effective_reward_p_per_kwh: float | None = None
    happy_hour_token_eligible: bool = False
    profitability_summary: str = ""

    def overlaps(self, other: FlexibilityEvent) -> bool:
        """Return True if two events overlap in time."""
        return self.start < other.end and other.start < self.end

    def to_dict(self, now: datetime.datetime) -> dict[str, Any]:
        """Serialize for WebSocket / Lovelace dashboard display."""
        now = _normalize_local_naive(now)
        if self.start <= now < self.end:
            status = "active"
        elif now >= self.end:
            status = "ended"
        else:
            status = "upcoming"
        return {
            "event_id": self.event_id,
            "provider": self.provider,
            "direction": self.direction,
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "start_ms": int(self.start.timestamp() * 1000),
            "end_ms": int(self.end.timestamp() * 1000),
            "start_hm": self.start.strftime("%H:%M"),
            "end_hm": self.end.strftime("%H:%M"),
            "day_label": (
                "Today"
                if self.start.date() == now.date()
                else (
                    "Tomorrow"
                    if self.start.date() == (now.date() + datetime.timedelta(days=1))
                    else self.start.strftime("%a %d %b")
                )
            ),
            "status": status,
            "joined": bool(self.joined),
            "can_join": bool(self.can_join and not self.joined and not self.suppressed_by_overlap),
            "can_leave": bool(self.can_leave and self.joined),
            "opted_out_locally": bool(self.opted_out_locally),
            "leave_cutoff_hm": self.leave_cutoff_hm,
            "provider_cancel_supported": bool(self.provider_cancel_supported),
            "event_code": self.event_code,
            "target_entity": self.target_entity,
            "join_service": self.join_service,
            "leave_service": self.leave_service,
            "reward_p_per_kwh": round(float(self.reward_p_per_kwh), 1),
            "octopoints_per_kwh": (
                round(float(self.octopoints_per_kwh), 0)
                if self.octopoints_per_kwh is not None
                else None
            ),
            "dispatch_mode": self.dispatch_mode,
            "label": self.label,
            "session_subtype": self.session_subtype,
            "import_cap_applies": bool(self.import_cap_applies),
            "effective_import_cap_kwh": round(float(self.effective_import_cap_kwh), 1),
            "short_notice": bool(self.short_notice),
            "suppressed_by_overlap": bool(self.suppressed_by_overlap),
            "overlap_note": self.overlap_note,
            "baseline_days_sampled": int(self.baseline_days_sampled),
            "baseline_target_days": int(self.baseline_target_days),
            "baseline_day_type": self.baseline_day_type,
            "baseline_net_kwh": (
                round(float(self.baseline_net_kwh), 2)
                if self.baseline_net_kwh is not None
                else None
            ),
            "baseline_export_kwh": (
                round(float(self.baseline_export_kwh), 2)
                if self.baseline_export_kwh is not None
                else None
            ),
            "planned_energy_kwh": round(float(self.planned_energy_kwh), 2),
            "incremental_shift_kwh": (
                round(float(self.incremental_shift_kwh), 2)
                if self.incremental_shift_kwh is not None
                else None
            ),
            "est_bonus_gbp": (
                round(float(self.est_bonus_gbp), 2)
                if self.est_bonus_gbp is not None
                else None
            ),
            "effective_reward_p_per_kwh": (
                round(float(self.effective_reward_p_per_kwh), 1)
                if self.effective_reward_p_per_kwh is not None
                else None
            ),
            "happy_hour_token_eligible": bool(self.happy_hour_token_eligible),
            "profitability_summary": self.profitability_summary,
        }


def _normalize_local_naive(now: datetime.datetime | None) -> datetime.datetime:
    """Return a local offset-naive datetime regardless of whether caller passed aware, naive, or None."""
    if now is None:
        return dt_util.now().replace(tzinfo=None, microsecond=0)
    if now.tzinfo is not None:
        as_local = getattr(dt_util, "as_local", None)
        if callable(as_local):
            try:
                now = as_local(now)
            except Exception:  # noqa: BLE001
                pass
        return now.replace(tzinfo=None, microsecond=0)
    return now.replace(microsecond=0)


def _safe_float(val: Any) -> float | None:
    if val is None or val == "":
        return None
    try:
        return float(val)
    except (ValueError, TypeError):
        return None


def _format_signed_kwh(val: float) -> str:
    """Format a signed kWh delta without displaying '-0.0 kWh' or '+0.0 kWh'."""
    rounded = round(float(val), 1)
    if rounded == 0.0:
        return "0.0 kWh"
    return f"{rounded:+.1f} kWh"


def _coerce_list(raw: Any) -> list[Any]:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return []
    return list(raw) if isinstance(raw, list) else []


def _extract_octopoints_per_kwh(item: dict[str, Any]) -> float | None:
    for key in ("octopoints_per_kwh", "octopoints", "points_per_kwh", "points"):
        v = _safe_float(item.get(key))
        if v is not None and v >= 0.0:
            return v
    return None


def _discover_companion_event_eids(
    coordinator: GridIQCoordinator, cal_eid: str | None, direction: str
) -> list[str]:
    found: list[str] = []
    if cal_eid and cal_eid.startswith("calendar."):
        base = cal_eid[len("calendar.") :]
        candidates = [f"event.{base}_events", f"event.{base}"]
        if "octoplus_free_electricity_session" in base:
            candidates.append(
                f"event.{base.replace('octoplus_free_electricity_session', 'octoplus_power_up')}_events"
            )
        if "octoplus_saving_sessions" in base:
            candidates.append(
                f"event.{base.replace('octoplus_saving_sessions', 'octoplus_power_down')}_events"
            )
        for cand in candidates:
            if coordinator.hass.states.get(cand) is not None and cand not in found:
                found.append(cand)

    target_tokens = (
        ("octoplus_power_up", "free_electricity_session")
        if direction == "power_up"
        else ("octoplus_power_down", "saving_sessions")
    )
    for st in coordinator.hass.states.async_all("event"):
        eid = st.entity_id
        low = eid.lower()
        if "octopus_energy" in low and any(tok in low for tok in target_tokens):
            if eid not in found:
                found.append(eid)
    return found


def _get_default_bonus_p(coordinator: GridIQCoordinator) -> float:
    return max(
        0.0,
        float(
            coordinator.controls.get("flex_export_bonus_p", DEFAULT_FLEX_EXPORT_BONUS_P)
        ),
    )


def _get_axle_dispatch_mode(coordinator: GridIQCoordinator) -> str:
    raw = str(
        coordinator.config.get(CONF_AXLE_DISPATCH_MODE) or AXLE_MODE_SELF_DISPATCH
    ).strip().lower()
    return AXLE_MODE_EVENTS_ONLY if raw == AXLE_MODE_EVENTS_ONLY else AXLE_MODE_SELF_DISPATCH


def _is_axle_opted_out(payload: dict[str, Any]) -> bool:
    for key in ("opted_out", "is_opted_out", "cancelled", "declined"):
        val = payload.get(key)
        if isinstance(val, bool) and val:
            return True
        if isinstance(val, str) and val.strip().lower() in ("true", "yes", "1"):
            return True
    return False


def _has_explicit_power_up_meta(
    item: dict[str, Any] | None,
    *,
    octopoints_per_kwh: float | None = None,
    cal_summary: str = "",
) -> bool:
    """Return True when raw event metadata explicitly marks an uncapped Power Up / Turn Up."""
    rec = item if isinstance(item, dict) else {}
    raw_type = str(
        rec.get("event_type") or rec.get("type") or rec.get("session_type") or ""
    ).strip().lower()
    raw_title = " ".join(
        str(x or "")
        for x in (
            rec.get("summary"),
            rec.get("title"),
            rec.get("name"),
            rec.get("description"),
            cal_summary,
        )
    ).strip().lower()
    return bool(
        "turn_up" in raw_type
        or "turn up" in raw_title
        or "power_up" in raw_type
        or "power up" in raw_title
        or (octopoints_per_kwh is not None and octopoints_per_kwh > 0.0)
    )


def _classify_power_up_session(
    item: dict[str, Any] | None,
    *,
    provider: str,
    start: datetime.datetime,
    octopoints_per_kwh: float | None = None,
    cal_summary: str = "",
) -> tuple[str, str, bool]:
    """Classify an import flexibility session into (subtype, label, import_cap_applies).

    - Octopus Weekend Happy Hour (all import free up to 16 kWh/h, no baseline): import_cap_applies = True.
    - Octopus Power Up / Turn Up (uncapped above baseline / Octopoints): import_cap_applies = False.
    - Axle VPP Import: import_cap_applies = False.
    - Generic non-Octopus Free Calendar: import_cap_applies = True (respects user cap slider).
    """
    if provider == "axle":
        return "axle_import", "Axle VPP Import", False
    if provider == "edf":
        return "edf_power_perks", "EDF Power Perks", False
    if provider != "octopus":
        return "free_calendar", "Free Electricity", True

    rec = item if isinstance(item, dict) else {}
    raw_type = str(
        rec.get("event_type") or rec.get("type") or rec.get("session_type") or ""
    ).strip().lower()
    raw_title = " ".join(
        str(x or "")
        for x in (
            rec.get("summary"),
            rec.get("title"),
            rec.get("name"),
            rec.get("description"),
            cal_summary,
        )
    ).strip().lower()
    has_happy_hour_meta = any(
        rec.get(k) is not None
        for k in (
            "token_cost",
            "tokens",
            "availability",
            "capacityStatus",
            "capacity_status",
        )
    ) or bool(rec.get("is_happy_hour"))
    code_val = str(rec.get("code") or rec.get("event_code") or "").strip()

    if (
        "happy_hour" in raw_type
        or "happy hour" in raw_title
        or "happy_hour" in raw_title
        or has_happy_hour_meta
    ):
        return "happy_hour", "Octopus Happy Hour", True

    if _has_explicit_power_up_meta(item, octopoints_per_kwh=octopoints_per_kwh, cal_summary=cal_summary):
        return "power_up", "Octopus Power Up", False

    # BottlecapDave v19.x strips token_cost/availability/type once a Happy Hour is joined and
    # publishes code=None with no Octopoints reward — on weekends AND special weekday dates
    # (e.g. Christmas Day Friday / Bank Holidays). National Power Up (TURN_UP) events carry a
    # code, event_type="TURN_UP", or Octopoints reward.
    if not code_val and octopoints_per_kwh is None:
        return "happy_hour", "Octopus Happy Hour", True

    return "power_up", "Octopus Power Up", False


def resolve_session_import_cap_kwh(
    event: FlexibilityEvent | None,
    base_cap_kwh: float,
) -> float:
    """Return effective session import cap (kWh); 0.0 means uncapped.

    - Uncapped (0.0) whenever base_cap_kwh <= 0.0 or event.import_cap_applies is False (Octopus Power Up / Axle).
    - For Octopus Weekend Happy Hours, scales base_cap_kwh (per hour, e.g. 16 kWh/h) across
      multi-hour adjacent booked sessions (e.g. 2h -> 32.0 kWh) while keeping <=1h sessions at base_cap_kwh.
    """
    cap = max(0.0, float(base_cap_kwh or 0.0))
    if cap <= 0.0:
        return 0.0
    if event is None:
        return round(cap, 2)
    if not event.import_cap_applies:
        return 0.0
    if event.session_subtype == "happy_hour":
        dur_hrs = max(1.0, (event.end - event.start).total_seconds() / 3600.0)
        return round(cap * dur_hrs, 2)
    return round(cap, 2)


def _parse_axle_payload(
    payload: dict[str, Any],
    *,
    dispatch_mode: str,
    default_bonus_p: float,
    now: datetime.datetime,
) -> FlexibilityEvent | None:
    now = _normalize_local_naive(now)
    if not isinstance(payload, dict) or not payload:
        return None
    if _is_axle_opted_out(payload):
        return None

    st = parse_local_naive(payload.get("start_time") or payload.get("start"))
    et = parse_local_naive(payload.get("end_time") or payload.get("end"))
    if st is None or et is None or st >= et:
        return None

    raw_dir = str(
        payload.get("import_export") or payload.get("direction") or "export"
    ).strip().lower()
    is_import = raw_dir in ("import", "charge", "power_up", "turn_up")
    direction = "power_up" if is_import else "power_down"

    updated_at = parse_local_naive(payload.get("updated_at"))
    lead_hrs = (
        (st - updated_at).total_seconds() / 3600.0
        if updated_at is not None
        else (st - now).total_seconds() / 3600.0
    )
    short_notice = 0.0 <= lead_hrs <= SHORT_NOTICE_HORIZON_HRS

    label = (
        "Axle VPP Import"
        if is_import
        else (
            "Axle VPP Export (Events Only)"
            if dispatch_mode == AXLE_MODE_EVENTS_ONLY
            else "Axle VPP Export"
        )
    )
    ev_id = f"axle:{direction}:{st.strftime('%Y%m%d%H%M')}-{et.strftime('%H%M')}"
    return FlexibilityEvent(
        event_id=ev_id,
        provider="axle",
        direction=direction,
        start=st,
        end=et,
        joined=True,
        can_join=False,
        reward_p_per_kwh=0.0 if is_import else default_bonus_p,
        dispatch_mode=dispatch_mode,
        label=label,
        session_subtype="axle_import" if is_import else "",
        import_cap_applies=False,
        short_notice=short_notice,
    )


async def async_poll_axle_vpp(coordinator: GridIQCoordinator) -> bool:
    """Poll Axle Energy VPP API when enabled with an API token. Returns True if event changed."""
    cfg = coordinator.config
    if not bool(cfg.get(CONF_ENABLE_AXLE_VPP, False)):
        coordinator.data["axle_vpp_raw"] = None
        coordinator.data["axle_vpp_status"] = "disabled"
        coordinator.data["axle_vpp_error"] = ""
        return False

    raw_token = str(cfg.get(CONF_AXLE_API_TOKEN) or "").strip()
    if raw_token.lower().startswith("bearer "):
        raw_token = raw_token[7:].strip()

    if not raw_token:
        has_ent = bool(cfg.get(CONF_AXLE_EVENT_ENTITY))
        coordinator.data["axle_vpp_status"] = "entity" if has_ent else "unconfigured"
        coordinator.data["axle_vpp_error"] = ""
        return False

    prev_sig = coordinator.data.get("axle_vpp_sig")
    session = async_get_clientsession(coordinator.hass)
    headers = {
        "Authorization": f"Bearer {raw_token}",
        "Accept": "application/json",
    }
    try:
        async with session.get(
            AXLE_VPP_API_URL,
            headers=headers,
            timeout=aiohttp.ClientTimeout(total=15),
        ) as resp:
            if resp.status in (401, 403):
                coordinator.data["axle_vpp_status"] = "auth_error"
                coordinator.data["axle_vpp_error"] = (
                    f"Axle API rejected token (HTTP {resp.status}) — verify token in Axle Account Settings."
                )
                _LOGGER.warning("GridIQ Axle VPP auth error (HTTP %s)", resp.status)
                return False
            if resp.status != 200:
                coordinator.data["axle_vpp_status"] = "http_error"
                coordinator.data["axle_vpp_error"] = f"Axle API returned HTTP {resp.status}"
                _LOGGER.warning("GridIQ Axle VPP poll failed: HTTP %s", resp.status)
                return False
            body = await resp.json(content_type=None)
    except (aiohttp.ClientError, TimeoutError, ValueError) as err:
        coordinator.data["axle_vpp_status"] = "error"
        coordinator.data["axle_vpp_error"] = f"Axle API unreachable: {err}"
        _LOGGER.debug("GridIQ Axle VPP poll error: %s", err)
        return False

    payload = body if isinstance(body, dict) else {}
    coordinator.data["axle_vpp_raw"] = payload
    coordinator.data["axle_vpp_last_poll"] = dt_util.now().replace(microsecond=0).isoformat()
    coordinator.data["axle_vpp_error"] = ""
    coordinator.data["axle_vpp_status"] = (
        "event_scheduled" if payload.get("start_time") else "connected_idle"
    )
    new_sig = json.dumps(
        {
            "s": payload.get("start_time"),
            "e": payload.get("end_time"),
            "d": payload.get("import_export"),
            "u": payload.get("updated_at"),
            "o": _is_axle_opted_out(payload),
        },
        sort_keys=True,
    )
    coordinator.data["axle_vpp_sig"] = new_sig
    return prev_sig is not None and new_sig != prev_sig


def _collect_octopus_direction_events(
    coordinator: GridIQCoordinator,
    *,
    cal_conf_key: str,
    direction: str,
    now: datetime.datetime,
    default_bonus_p: float,
) -> list[FlexibilityEvent]:
    now = _normalize_local_naive(now)
    cal_eid = coordinator.get_entity_id(cal_conf_key)
    events_by_span: dict[tuple[datetime.datetime, datetime.datetime], FlexibilityEvent] = {}
    joined_spans: set[tuple[datetime.datetime, datetime.datetime]] = set()
    manual_state = _read_manual_state(coordinator)
    local_joined_codes: set[str] = manual_state["joined_codes"]
    local_joined_spans: dict[str, str] = manual_state["joined_spans"]
    local_optout_codes: set[str] = manual_state["opted_out_codes"]
    local_optout_spans: dict[str, str] = manual_state["opted_out_spans"]
    local_hh_codes: set[str] = set(manual_state.get("happy_hour_codes") or set())
    local_hh_spans: dict[str, str] = dict(manual_state.get("happy_hour_spans") or {})
    explicit_power_up_spans: set[tuple[datetime.datetime, datetime.datetime]] = set()
    happy_hour_dates: set[datetime.date] = set()
    octo_leave_svc = _discover_octopus_leave_service(coordinator.hass, direction == "power_up")

    is_power_up = direction == "power_up"
    default_label = "Octopus Power Up" if is_power_up else "Octopus Power Down"

    cal_summary_txt = (
        " ".join(
            str(coordinator.get_attr(cal_conf_key, k, "") or "")
            for k in ("message", "description", "summary")
        ).strip()
        if cal_eid
        else ""
    )

    def _add_joined_span(
        st: datetime.datetime | None,
        et: datetime.datetime | None,
        item: dict[str, Any] | None = None,
        provider: str = "calendar",
        summary_hint: str = "",
    ) -> None:
        if st is None or et is None or st >= et:
            return
        if et <= now - datetime.timedelta(hours=1):
            return
        span = (st, et)
        joined_spans.add(span)
        pts = _extract_octopoints_per_kwh(item) if isinstance(item, dict) else None
        reward_p = (
            0.0
            if is_power_up
            else (
                round((pts / OCTOPOINTS_PER_GBP) * 100.0, 1)
                if pts is not None and pts > 0
                else default_bonus_p
            )
        )
        code = str((item or {}).get("code") or (item or {}).get("event_code") or "").strip()
        s_key = _span_key(provider, direction, st, et)
        ev_id = f"{provider}:{direction}:{st.strftime('%Y%m%d%H%M')}-{et.strftime('%H%M')}"
        if is_power_up:
            is_exp_pu = _has_explicit_power_up_meta(
                item, octopoints_per_kwh=pts, cal_summary=summary_hint
            )
            if is_exp_pu:
                explicit_power_up_spans.add(span)
            subtype, ev_label, cap_applies = _classify_power_up_session(
                item,
                provider=provider,
                start=st,
                octopoints_per_kwh=pts,
                cal_summary=summary_hint,
            )
            # Preserve Happy Hour classification if calendar, prior observation, or persisted state flagged it
            prev_ev = events_by_span.get(span)
            remembered_hh = (
                provider == "octopus"
                and (
                    (s_key in local_hh_spans)
                    or (bool(code) and code in local_hh_codes)
                    or (prev_ev is not None and prev_ev.session_subtype == "happy_hour")
                )
            )
            if remembered_hh and not is_exp_pu:
                subtype, ev_label, cap_applies = "happy_hour", "Octopus Happy Hour", True
            if subtype == "happy_hour" and provider == "octopus":
                happy_hour_dates.add(st.date())
        else:
            subtype = ""
            ev_label = default_label if provider == "octopus" else "Power Down Event"
            cap_applies = False
        opted_out_flag = bool(
            (code and code in local_optout_codes) or (s_key in local_optout_spans)
        )
        cutoff_dt = st - datetime.timedelta(minutes=_LEAVE_CUTOFF_MINUTES)
        before_cutoff = now < cutoff_dt
        leave_svc_eff = octo_leave_svc if provider == "octopus" else ""
        events_by_span[span] = FlexibilityEvent(
            event_id=ev_id,
            provider=provider,
            direction=direction,
            start=st,
            end=et,
            joined=(not opted_out_flag),
            can_join=opted_out_flag and before_cutoff,
            event_code=code,
            leave_service=leave_svc_eff,
            can_leave=(not opted_out_flag) and before_cutoff,
            opted_out_locally=opted_out_flag,
            leave_cutoff_hm=cutoff_dt.strftime("%H:%M"),
            provider_cancel_supported=bool(leave_svc_eff),
            reward_p_per_kwh=reward_p,
            octopoints_per_kwh=pts,
            dispatch_mode=AXLE_MODE_SELF_DISPATCH,
            label=ev_label,
            session_subtype=subtype,
            import_cap_applies=cap_applies,
            short_notice=(0.0 <= (st - now).total_seconds() / 3600.0 <= SHORT_NOTICE_HORIZON_HRS),
        )

    if cal_eid:
        cal_low = cal_eid.lower()
        sum_low = cal_summary_txt.lower()
        if "octopus" in cal_low:
            cal_provider = "octopus"
        elif "edf" in cal_low or "power_perks" in cal_low or "power perks" in sum_low:
            cal_provider = "edf"
        else:
            cal_provider = "calendar"
        for attr_key in ("sessions", "events"):
            for item in _coerce_list(coordinator.get_attr(cal_conf_key, attr_key, None)):
                if isinstance(item, dict):
                    _add_joined_span(
                        parse_local_naive(item.get("start") or item.get("start_time")),
                        parse_local_naive(item.get("end") or item.get("end_time")),
                        item=item,
                        provider=cal_provider,
                    )
        st_single = parse_local_naive(coordinator.get_attr(cal_conf_key, "start_time"))
        et_single = parse_local_naive(coordinator.get_attr(cal_conf_key, "end_time"))
        if st_single and et_single:
            _add_joined_span(
                st_single,
                et_single,
                provider=cal_provider,
                summary_hint=cal_summary_txt,
            )

    comp_eids = _discover_companion_event_eids(coordinator, cal_eid, direction)
    for comp_eid in comp_eids:
        st_obj = coordinator.hass.states.get(comp_eid)
        if st_obj is None:
            continue
        attrs = st_obj.attributes or {}
        is_legacy_saving = "saving_sessions" in comp_eid.lower()
        join_svc = (
            _JOIN_SERVICE_POWER_UP
            if is_power_up
            else (_JOIN_SERVICE_LEGACY_SAVING if is_legacy_saving else _JOIN_SERVICE_POWER_DOWN)
        )

        for jkey in ("joined_events", "events", "sessions"):
            for item in _coerce_list(attrs.get(jkey)):
                if not isinstance(item, dict):
                    continue
                st = parse_local_naive(item.get("start") or item.get("start_time"))
                et = parse_local_naive(item.get("end") or item.get("end_time"))
                if st is None or et is None or st >= et:
                    continue
                if et <= now - datetime.timedelta(hours=1):
                    continue
                if jkey != "joined_events" and item.get("joined") is False:
                    continue
                _add_joined_span(st, et, item=item, provider="octopus")
                j_ev = events_by_span.get((st, et))
                if j_ev is not None:
                    j_ev.target_entity = comp_eid
                    j_ev.join_service = join_svc
                    j_ev.leave_service = octo_leave_svc
                    j_ev.provider_cancel_supported = bool(octo_leave_svc)

        avail_items: list[dict[str, Any]] = []
        for akey in ("available_events", "unjoined_events"):
            avail_items.extend(
                x for x in _coerce_list(attrs.get(akey)) if isinstance(x, dict)
            )
        for item in _coerce_list(attrs.get("events")):
            if isinstance(item, dict) and item.get("joined") is False:
                avail_items.append(item)

        for item in avail_items:
            st = parse_local_naive(item.get("start") or item.get("start_time"))
            et = parse_local_naive(item.get("end") or item.get("end_time"))
            if st is None or et is None or st >= et or et <= now:
                continue
            span = (st, et)
            if span in joined_spans:
                continue
            code = str(item.get("code") or item.get("event_code") or "").strip()
            s_key = _span_key("octopus", direction, st, et)
            opted_out_flag = bool(
                (code and code in local_optout_codes) or (s_key in local_optout_spans)
            )
            already_joined = (not opted_out_flag) and bool(
                (code and code in local_joined_codes) or (s_key in local_joined_spans)
            )
            cutoff_dt = st - datetime.timedelta(minutes=_LEAVE_CUTOFF_MINUTES)
            before_cutoff = now < cutoff_dt
            pts = _extract_octopoints_per_kwh(item)
            reward_p = (
                0.0
                if is_power_up
                else (
                    round((pts / OCTOPOINTS_PER_GBP) * 100.0, 1)
                    if pts is not None and pts > 0
                    else default_bonus_p
                )
            )
            ev_id = f"octopus:{direction}:{st.strftime('%Y%m%d%H%M')}-{et.strftime('%H%M')}"
            can_join_ev = (not already_joined) and (bool(code) or is_power_up) and (before_cutoff if opted_out_flag else True)
            if is_power_up:
                is_exp_pu = _has_explicit_power_up_meta(item, octopoints_per_kwh=pts)
                if is_exp_pu:
                    explicit_power_up_spans.add(span)
                subtype, ev_label, cap_applies = _classify_power_up_session(
                    item, provider="octopus", start=st, octopoints_per_kwh=pts
                )
                if (
                    (s_key in local_hh_spans or (bool(code) and code in local_hh_codes))
                    and not is_exp_pu
                ):
                    subtype, ev_label, cap_applies = "happy_hour", "Octopus Happy Hour", True
                if subtype == "happy_hour":
                    happy_hour_dates.add(st.date())
            else:
                subtype, ev_label, cap_applies = "", default_label, False
            events_by_span[span] = FlexibilityEvent(
                event_id=ev_id,
                provider="octopus",
                direction=direction,
                start=st,
                end=et,
                joined=already_joined,
                can_join=can_join_ev,
                event_code=code,
                target_entity=comp_eid,
                join_service=join_svc,
                leave_service=octo_leave_svc,
                can_leave=already_joined and before_cutoff,
                opted_out_locally=opted_out_flag,
                leave_cutoff_hm=cutoff_dt.strftime("%H:%M"),
                provider_cancel_supported=bool(octo_leave_svc),
                reward_p_per_kwh=reward_p,
                octopoints_per_kwh=pts,
                dispatch_mode=AXLE_MODE_SELF_DISPATCH,
                label=ev_label,
                session_subtype=subtype,
                import_cap_applies=cap_applies,
                short_notice=(0.0 <= (st - now).total_seconds() / 3600.0 <= SHORT_NOTICE_HORIZON_HRS),
            )

    # Promote any unlabelled joined Octopus session sitting on a known Happy Hour date
    # (e.g. booked directly in the Octopus app on Christmas Day Friday where joined_events
    # drops token_cost/availability while sibling available slots prove it is a Happy Hour).
    if is_power_up and happy_hour_dates:
        for span_k, ev_obj in events_by_span.items():
            if (
                ev_obj.provider == "octopus"
                and ev_obj.session_subtype != "happy_hour"
                and span_k not in explicit_power_up_spans
                and ev_obj.start.date() in happy_hour_dates
            ):
                ev_obj.session_subtype = "happy_hour"
                ev_obj.label = "Octopus Happy Hour"
                ev_obj.import_cap_applies = True

    return sorted(events_by_span.values(), key=lambda e: e.start)



def _event_slot_indices(start: datetime.datetime, end: datetime.datetime) -> list[int]:
    """Return half-hour slot indices (0..47) overlapped by [start, end)."""
    slots: set[int] = set()
    cur = start
    while cur < end:
        idx = (cur.hour * 2) + (cur.minute // 30)
        if 0 <= idx < 48:
            slots.add(idx)
        cur += datetime.timedelta(minutes=30)
    # Catch partial tail crossing a 30-min boundary
    tail = end - datetime.timedelta(seconds=1)
    if tail >= start:
        tail_idx = (tail.hour * 2) + (tail.minute // 30)
        if 0 <= tail_idx < 48:
            slots.add(tail_idx)
    return sorted(slots)


def enrich_event_profitability(
    coordinator: GridIQCoordinator,
    ev: FlexibilityEvent,
) -> FlexibilityEvent:
    """Populate baseline-adjusted shift kWh, estimated GBP bonus, and effective p/kWh."""
    controls = coordinator.controls
    dur_hrs = max(0.0833, (ev.end - ev.start).total_seconds() / 3600.0)
    cap_kwh = max(5.0, float(controls.get("battery_capacity", 20.0)))
    min_soc = max(5.0, min(90.0, float(controls.get("min_target_soc", 20.0))))
    max_soc = max(min_soc + 5.0, min(100.0, float(controls.get("max_grid_charge_soc", 95.0))))
    usable_kwh = max(1.0, ((max_soc - min_soc) / 100.0) * cap_kwh)
    max_exp_kw = max(0.0, float(controls.get("max_export_rate", 10.0)))
    max_chg_kw = max(1.0, float(controls.get("max_charge_rate", 10.0)))

    slots = _event_slot_indices(ev.start, ev.end)
    base = coordinator.storage.compute_octopus_baseline(ev.start.date(), slots)
    ev.baseline_days_sampled = int(base["days_sampled"])
    ev.baseline_target_days = int(base["target_days"])
    ev.baseline_day_type = str(base["day_type"])
    has_base = bool(base["has_baseline"])

    if has_base:
        ev.baseline_net_kwh = float(base["baseline_net_kwh"])
        ev.baseline_export_kwh = float(base["baseline_export_kwh"])

    if ev.direction == "power_down":
        planned_exp = round(min(max_exp_kw * dur_hrs, usable_kwh), 2)
        ev.planned_energy_kwh = planned_exp
        planned_net = -planned_exp

        if ev.provider == "axle":
            # Axle pays flat bonus per exported kWh (no 10-weekday export baseline deduction)
            ev.incremental_shift_kwh = planned_exp
            ev.effective_reward_p_per_kwh = round(ev.reward_p_per_kwh, 1)
            ev.est_bonus_gbp = round((planned_exp * ev.reward_p_per_kwh) / 100.0, 2)
            ev.profitability_summary = (
                f"Export ~{planned_exp:.1f} kWh @ +{ev.reward_p_per_kwh:.0f}p/kWh ≈ £{ev.est_bonus_gbp:.2f} bonus"
                if planned_exp > 0.0
                else "Max Export Rate is 0 kW — no battery export bonus"
            )
            return ev

        # Octopus Power Down: scored strictly on net reduction below historical baseline
        if has_base:
            base_net = float(base["baseline_net_kwh"])
            shift_kwh = round(max(0.0, base_net - planned_net), 2)
            ev.incremental_shift_kwh = shift_kwh
            ev.est_bonus_gbp = round((shift_kwh * ev.reward_p_per_kwh) / 100.0, 2)
            ev.effective_reward_p_per_kwh = (
                round((ev.est_bonus_gbp * 100.0) / planned_exp, 1)
                if planned_exp > 0.05
                else 0.0
            )
            ev.happy_hour_token_eligible = shift_kwh >= 0.1
            base_lbl = _format_signed_kwh(base_net)
            tok_txt = " · +1 Happy Hour token" if (ev.happy_hour_token_eligible and ev.baseline_day_type == "weekday") else ""
            if shift_kwh <= 0.05:
                ev.profitability_summary = (
                    f"Baseline {base_lbl} ({ev.baseline_days_sampled}/{ev.baseline_target_days} {ev.baseline_day_type}s) — "
                    f"exporting {planned_exp:.1f} kWh yields £0.00 extra (already exporting ≥ this rate)"
                )
            else:
                ev.profitability_summary = (
                    f"Baseline {base_lbl} ({ev.baseline_days_sampled}/{ev.baseline_target_days} {ev.baseline_day_type}s) → "
                    f"Net shift {shift_kwh:.1f} kWh ≈ £{ev.est_bonus_gbp:.2f} "
                    f"({ev.effective_reward_p_per_kwh:.0f}p/kWh eff.){tok_txt}"
                )
        else:
            # No historical days recorded yet: show unadjusted estimate with clear learning badge
            ev.incremental_shift_kwh = None
            ev.effective_reward_p_per_kwh = round(ev.reward_p_per_kwh, 1)
            ev.est_bonus_gbp = round((planned_exp * ev.reward_p_per_kwh) / 100.0, 2)
            ev.happy_hour_token_eligible = planned_exp >= 0.1
            ev.profitability_summary = (
                f"Baseline learning (0/{ev.baseline_target_days} {ev.baseline_day_type}s) — "
                f"up to ~£{ev.est_bonus_gbp:.2f} if usual net export at this hour is 0 kWh"
            )
    else:
        # Power Up / Weekend Happy Hour / Free Electricity / Axle Import
        base_cap = float(controls.get("free_energy_cap", 0.0))
        eff_cap = resolve_session_import_cap_kwh(ev, base_cap)
        ev.effective_import_cap_kwh = eff_cap
        raw_imp = min(max_chg_kw * dur_hrs, usable_kwh)
        planned_imp = round(min(raw_imp, eff_cap) if eff_cap > 0.0 else raw_imp, 2)
        ev.planned_energy_kwh = planned_imp

        if ev.session_subtype == "happy_hour":
            # Weekend Happy Hour credits ALL import up to cap (no baseline deduction)
            cap_note = f"Capped at {eff_cap:.1f} kWh" if eff_cap > 0.0 else "Uncapped"
            ev.profitability_summary = (
                f"All import free (no baseline) · {cap_note} · Est. ~{planned_imp:.1f} kWh"
            )
        elif ev.provider == "octopus" and has_base:
            base_net = float(base["baseline_net_kwh"])
            shift_kwh = round(max(0.0, planned_imp - base_net), 2)
            ev.incremental_shift_kwh = shift_kwh
            ev.profitability_summary = (
                f"Baseline {_format_signed_kwh(base_net)} "
                f"({ev.baseline_days_sampled}/{ev.baseline_target_days} {ev.baseline_day_type}s) → "
                f"Est. +{shift_kwh:.1f} kWh above baseline"
            )
        elif ev.session_subtype == "power_up":
            ev.profitability_summary = f"Est. charge ~{planned_imp:.1f} kWh"
        else:
            cap_note = f" (cap {eff_cap:.1f} kWh)" if eff_cap > 0.0 else ""
            ev.profitability_summary = f"Est. charge ~{planned_imp:.1f} kWh @ 0.0p import{cap_note}"

    return ev

def collect_all_flexibility_events(
    coordinator: GridIQCoordinator,
    now: datetime.datetime | None = None,
) -> list[FlexibilityEvent]:
    """Collect all Octopus Power Up/Down, Calendar, and Axle VPP events with baseline-aware overlap guard."""
    now = _normalize_local_naive(now)

    default_bonus_p = _get_default_bonus_p(coordinator)
    axle_events: list[FlexibilityEvent] = []

    if bool(coordinator.config.get(CONF_ENABLE_AXLE_VPP, False)):
        mode = _get_axle_dispatch_mode(coordinator)
        raw_api = coordinator.data.get("axle_vpp_raw")
        if isinstance(raw_api, dict):
            ev = _parse_axle_payload(
                raw_api, dispatch_mode=mode, default_bonus_p=default_bonus_p, now=now
            )
            if ev is not None and ev.end > now - datetime.timedelta(hours=1):
                axle_events.append(ev)

        axle_eid = coordinator.get_entity_id(CONF_AXLE_EVENT_ENTITY)
        if axle_eid:
            st_obj = coordinator.hass.states.get(axle_eid)
            if st_obj is not None and str(st_obj.state).strip().lower() not in (
                "",
                "unknown",
                "unavailable",
                "none",
                "off",
            ):
                attrs = dict(st_obj.attributes or {})
                if "start_time" not in attrs and "start" not in attrs:
                    attrs["start_time"] = st_obj.state
                ev = _parse_axle_payload(
                    attrs, dispatch_mode=mode, default_bonus_p=default_bonus_p, now=now
                )
                if ev is not None and ev.end > now - datetime.timedelta(hours=1):
                    if not any(existing.event_id == ev.event_id for existing in axle_events):
                        axle_events.append(ev)

    is_octopus = bool(getattr(coordinator, "is_octopus_tariff", True))
    if is_octopus:
        octo_up = _collect_octopus_direction_events(
            coordinator,
            cal_conf_key=CONF_FREE_ENERGY_CALENDAR,
            direction="power_up",
            now=now,
            default_bonus_p=default_bonus_p,
        )
        octo_down = _collect_octopus_direction_events(
            coordinator,
            cal_conf_key=CONF_POWER_DOWN_CALENDAR,
            direction="power_down",
            now=now,
            default_bonus_p=default_bonus_p,
        )
    else:
        # Non-Octopus tariffs: suppress Octoplus Power Down / event scanning (keep generic Free calendar if mapped)
        octo_up = (
            [
                ev
                for ev in _collect_octopus_direction_events(
                    coordinator,
                    cal_conf_key=CONF_FREE_ENERGY_CALENDAR,
                    direction="power_up",
                    now=now,
                    default_bonus_p=default_bonus_p,
                )
                if ev.provider != "octopus"
            ]
            if coordinator.get_entity_id(CONF_FREE_ENERGY_CALENDAR)
            else []
        )
        octo_down = []

    manual_state = _read_manual_state(coordinator)
    optout_codes = manual_state["opted_out_codes"]
    optout_spans = manual_state["opted_out_spans"]
    for ax in axle_events:
        ax_skey = _span_key(ax.provider, ax.direction, ax.start, ax.end)
        cutoff_dt = ax.start - datetime.timedelta(minutes=_LEAVE_CUTOFF_MINUTES)
        ax.leave_cutoff_hm = cutoff_dt.strftime("%H:%M")
        before_cutoff = now < cutoff_dt
        if (ax.event_code and ax.event_code in optout_codes) or (ax_skey in optout_spans):
            ax.opted_out_locally = True
            ax.joined = False
            ax.can_leave = False
            ax.can_join = before_cutoff
        else:
            ax.can_leave = ax.joined and before_cutoff
        enrich_event_profitability(coordinator, ax)

    all_events: list[FlexibilityEvent] = list(axle_events)
    for ev in [*octo_up, *octo_down]:
        enrich_event_profitability(coordinator, ev)
        clash = next((ax for ax in axle_events if ev.overlaps(ax)), None)
        if clash is not None:
            ev.suppressed_by_overlap = True
            ev.can_join = False
            if ev.direction == "power_down" and clash.direction == "power_down":
                ax_gbp = float(clash.est_bonus_gbp or 0.0)
                oc_gbp = float(ev.est_bonus_gbp or 0.0)
                if ev.baseline_days_sampled > 0 and ev.baseline_net_kwh is not None:
                    shift_val = float(ev.incremental_shift_kwh or 0.0)
                    if oc_gbp > ax_gbp + 0.10:
                        ev.overlap_note = (
                            f"Overlaps Axle (est. £{ax_gbp:.2f}) — Octopus est. £{oc_gbp:.2f} "
                            f"({shift_val:.1f} kWh above your {_format_signed_kwh(float(ev.baseline_net_kwh))} {ev.baseline_day_type} baseline). "
                            "Opt out of Axle first to take Octopus without double-enrolling."
                        )
                    else:
                        ev.overlap_note = (
                            f"Auto-join skipped — Axle est. £{ax_gbp:.2f} beats Octopus est. £{oc_gbp:.2f} "
                            f"(only {shift_val:.1f} kWh above your {_format_signed_kwh(float(ev.baseline_net_kwh))} {ev.baseline_day_type} baseline)."
                        )
                elif ev.reward_p_per_kwh > clash.reward_p_per_kwh + 0.5:
                    ev.overlap_note = (
                        f"Overlaps Axle ({clash.reward_p_per_kwh:.0f}p/kWh, est. £{ax_gbp:.2f}). "
                        f"Octopus headline is {ev.reward_p_per_kwh:.0f}p/kWh (baseline still learning 0/{ev.baseline_target_days}) — "
                        "opt out of Axle first if your usual net export at this hour is low."
                    )
                else:
                    ev.overlap_note = (
                        f"Auto-join skipped — overlaps Axle VPP ({clash.reward_p_per_kwh:.0f}p vs "
                        f"Octopus {ev.reward_p_per_kwh:.0f}p/kWh) to avoid double-enrollment."
                    )
            else:
                ev.overlap_note = (
                    "Auto-join skipped — overlaps active Axle VPP window to avoid double-enrollment."
                )
        all_events.append(ev)

    all_events.sort(key=lambda e: (e.start, 0 if e.provider == "axle" else 1))
    return all_events


def get_effective_flexibility_events(
    coordinator: GridIQCoordinator,
    now: datetime.datetime | None = None,
) -> list[FlexibilityEvent]:
    now = _normalize_local_naive(now)
    return [
        ev
        for ev in collect_all_flexibility_events(coordinator, now=now)
        if ev.joined and not ev.suppressed_by_overlap
    ]


def get_active_vpp_yield_event(
    coordinator: GridIQCoordinator,
    now: datetime.datetime | None = None,
) -> FlexibilityEvent | None:
    now = _normalize_local_naive(now)
    pre = datetime.timedelta(minutes=VPP_YIELD_PRE_BUFFER_MIN)
    post = datetime.timedelta(minutes=VPP_YIELD_POST_BUFFER_MIN)
    for ev in get_effective_flexibility_events(coordinator, now=now):
        if ev.provider == "axle" and ev.dispatch_mode == AXLE_MODE_EVENTS_ONLY:
            if (ev.start - pre) <= now < (ev.end + post):
                return ev
    return None


def get_active_power_down_event(
    coordinator: GridIQCoordinator,
    now: datetime.datetime | None = None,
) -> FlexibilityEvent | None:
    now = _normalize_local_naive(now)
    for ev in get_effective_flexibility_events(coordinator, now=now):
        if ev.direction == "power_down" and ev.dispatch_mode == AXLE_MODE_SELF_DISPATCH:
            if ev.start <= now < ev.end:
                return ev
    return None


def get_active_power_up_event(
    coordinator: GridIQCoordinator,
    now: datetime.datetime | None = None,
) -> FlexibilityEvent | None:
    now = _normalize_local_naive(now)
    for ev in get_effective_flexibility_events(coordinator, now=now):
        if ev.direction == "power_up" and ev.dispatch_mode == AXLE_MODE_SELF_DISPATCH:
            if ev.start <= now < ev.end:
                return ev
    return None


async def async_join_flexibility_event(
    coordinator: GridIQCoordinator,
    event_id: str,
) -> tuple[bool, str]:
    now = dt_util.now().replace(tzinfo=None, microsecond=0)
    events = collect_all_flexibility_events(coordinator, now=now)
    target = next((ev for ev in events if ev.event_id == event_id), None)
    if target is None:
        return False, "Event not found or already expired."
    if target.suppressed_by_overlap:
        return False, target.overlap_note or "Cannot join: overlaps an active Axle VPP window."
    if target.joined:
        return True, "Already joined."
    manual_state = _read_manual_state(coordinator)
    s_key = _span_key(target.provider, target.direction, target.start, target.end)

    # Restore a locally opted-out session cleanly without re-calling Octopus / spending a second token
    if target.opted_out_locally:
        if target.event_code:
            manual_state["opted_out_codes"].discard(target.event_code)
        manual_state["opted_out_spans"].pop(s_key, None)
        if target.provider == "octopus":
            if target.event_code:
                manual_state["joined_codes"].add(target.event_code)
            manual_state["joined_spans"][s_key] = target.end.isoformat()
            if target.session_subtype == "happy_hour":
                manual_state["happy_hour_spans"][s_key] = target.end.isoformat()
                if target.event_code:
                    manual_state["happy_hour_codes"].add(target.event_code)
        _persist_manual_state(coordinator, manual_state, now_dt=now)
        if hasattr(coordinator.storage, "async_save"):
            await coordinator.storage.async_save()
        return (
            True,
            f"Restored {target.label} ({target.start.strftime('%H:%M')}–{target.end.strftime('%H:%M')}) into your GridIQ plan.",
        )

    if not target.target_entity or not target.join_service:
        return False, "No BottlecapDave Octoplus event entity available for joining."

    if not coordinator.hass.services.has_service("octopus_energy", target.join_service):
        return (
            False,
            f"Service octopus_energy.{target.join_service} is not available in Home Assistant.",
        )

    service_data: dict[str, Any] = {}
    if target.event_code:
        service_data["event_code"] = target.event_code

    try:
        resp = await coordinator.hass.services.async_call(
            "octopus_energy",
            target.join_service,
            service_data,
            target={"entity_id": target.target_entity},
            blocking=True,
            return_response=True,
        )
    except TypeError:
        try:
            await coordinator.hass.services.async_call(
                "octopus_energy",
                target.join_service,
                {**service_data, "entity_id": target.target_entity},
                blocking=True,
            )
            resp = {"success": True}
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("GridIQ Octoplus join failed (%s): %s", target.event_id, err)
            return False, f"Join failed: {err}"
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("GridIQ Octoplus join failed (%s): %s", target.event_id, err)
        return False, f"Join failed: {err}"

    if isinstance(resp, dict) and resp.get("success") is False:
        err_msg = str(resp.get("error") or resp.get("message") or "Join rejected by Octopus")
        return False, err_msg

    if target.event_code:
        manual_state["joined_codes"].add(target.event_code)
        manual_state["opted_out_codes"].discard(target.event_code)
    manual_state["joined_spans"][s_key] = target.end.isoformat()
    manual_state["opted_out_spans"].pop(s_key, None)
    if target.provider == "octopus" and target.session_subtype == "happy_hour":
        manual_state["happy_hour_spans"][s_key] = target.end.isoformat()
        if target.event_code:
            manual_state["happy_hour_codes"].add(target.event_code)
    _persist_manual_state(coordinator, manual_state, now_dt=now)
    if hasattr(coordinator.storage, "async_save"):
        await coordinator.storage.async_save()
    _LOGGER.info(
        "GridIQ joined %s (%s–%s, code=%s)",
        target.label,
        target.start.strftime("%H:%M"),
        target.end.strftime("%H:%M"),
        target.event_code or "auto",
    )
    return True, f"Joined {target.label} ({target.start.strftime('%H:%M')}–{target.end.strftime('%H:%M')})."


async def async_leave_flexibility_event(
    coordinator: GridIQCoordinator,
    event_id: str,
    *,
    now: datetime.datetime | None = None,
) -> tuple[bool, str]:
    """Opt out of a joined flexibility session before the 5-minute pre-start cut-off.

    If BottlecapDave exposes a matching cancel/leave service in Home Assistant, invokes it
    directly. Otherwise persists a local opt-out so GridIQ removes the session from its 48h
    plan immediately and reminds the user to release the booking in the Octopus app.
    """
    now_local = _normalize_local_naive(now)
    events = collect_all_flexibility_events(coordinator, now=now_local)
    target = next((ev for ev in events if ev.event_id == event_id), None)
    if target is None:
        return False, "Event not found or already expired."
    if target.opted_out_locally:
        return True, "Already opted out in GridIQ."
    if not target.joined:
        return False, "Session is not currently joined."

    cutoff_dt = target.start - datetime.timedelta(minutes=_LEAVE_CUTOFF_MINUTES)
    if now_local >= cutoff_dt:
        return (
            False,
            f"Past the {_LEAVE_CUTOFF_MINUTES}-minute cut-off before {target.start.strftime('%H:%M')} — can no longer opt out.",
        )

    manual_state = _read_manual_state(coordinator)
    s_key = _span_key(target.provider, target.direction, target.start, target.end)

    # Try native Octopus cancel/leave service if upstream integration provides one
    if target.provider == "octopus" and target.leave_service and target.target_entity:
        if coordinator.hass.services.has_service("octopus_energy", target.leave_service):
            service_data: dict[str, Any] = {}
            if target.event_code:
                service_data["event_code"] = target.event_code
            try:
                resp = await coordinator.hass.services.async_call(
                    "octopus_energy",
                    target.leave_service,
                    service_data,
                    target={"entity_id": target.target_entity},
                    blocking=True,
                    return_response=True,
                )
            except TypeError:
                try:
                    await coordinator.hass.services.async_call(
                        "octopus_energy",
                        target.leave_service,
                        {**service_data, "entity_id": target.target_entity},
                        blocking=True,
                    )
                    resp = {"success": True}
                except Exception as err:  # noqa: BLE001
                    _LOGGER.warning("GridIQ Octoplus cancel failed (%s): %s", target.event_id, err)
                    return False, f"Cancel failed: {err}"
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("GridIQ Octoplus cancel failed (%s): %s", target.event_id, err)
                return False, f"Cancel failed: {err}"

            if isinstance(resp, dict) and resp.get("success") is False:
                err_msg = str(resp.get("error") or resp.get("message") or "Cancel rejected by Octopus")
                return False, err_msg

            if target.event_code:
                manual_state["joined_codes"].discard(target.event_code)
                manual_state["opted_out_codes"].discard(target.event_code)
            manual_state["joined_spans"].pop(s_key, None)
            manual_state["opted_out_spans"].pop(s_key, None)
            _persist_manual_state(coordinator, manual_state, now_dt=now_local)
            if hasattr(coordinator.storage, "async_save"):
                await coordinator.storage.async_save()
            _LOGGER.info(
                "GridIQ cancelled %s (%s–%s, code=%s) via %s",
                target.label,
                target.start.strftime("%H:%M"),
                target.end.strftime("%H:%M"),
                target.event_code or "auto",
                target.leave_service,
            )
            return (
                True,
                f"Cancelled {target.label} ({target.start.strftime('%H:%M')}–{target.end.strftime('%H:%M')}) with Octopus.",
            )

    # Local opt-out fallback (current BottlecapDave upstream exposes join services only)
    if target.event_code:
        manual_state["joined_codes"].discard(target.event_code)
        manual_state["opted_out_codes"].add(target.event_code)
    manual_state["joined_spans"].pop(s_key, None)
    manual_state["opted_out_spans"][s_key] = target.end.isoformat()
    _persist_manual_state(coordinator, manual_state, now_dt=now_local)
    if hasattr(coordinator.storage, "async_save"):
        await coordinator.storage.async_save()
    _LOGGER.info(
        "GridIQ locally opted out of %s (%s–%s, code=%s)",
        target.label,
        target.start.strftime("%H:%M"),
        target.end.strftime("%H:%M"),
        target.event_code or "auto",
    )
    if target.provider == "octopus":
        return (
            True,
            f"Opted out of {target.label} ({target.start.strftime('%H:%M')}–{target.end.strftime('%H:%M')}) in GridIQ. "
            "Cancel it in the Octopus app ('I've changed my mind', ≥5 min before start) to release your tokens.",
        )
    return (
        True,
        f"Opted out of {target.label} ({target.start.strftime('%H:%M')}–{target.end.strftime('%H:%M')}) in GridIQ — removed from your 48h plan.",
    )


async def async_auto_join_octoplus_events(coordinator: GridIQCoordinator) -> int:
    if not bool(getattr(coordinator, "is_octopus_tariff", True)):
        return 0
    if not bool(coordinator.controls.get("flex_auto_join_octoplus", False)):
        return 0

    now = dt_util.now().replace(tzinfo=None, microsecond=0)
    events = collect_all_flexibility_events(coordinator, now=now)
    joined_count = 0

    for ev in events:
        if ev.provider != "octopus" or ev.joined or ev.opted_out_locally or not ev.can_join or ev.suppressed_by_overlap:
            continue
        if ev.end <= now:
            continue
        # Only auto-join Power Down Saving Sessions (earn points/tokens).
        # Never auto-join Power Up or Weekend Happy Hour sessions so user credits/tokens
        # are never spent automatically — leave those for manual opt-in.
        if ev.direction != "power_down":
            _LOGGER.debug(
                "GridIQ leaving %s (%s) for manual opt-in (auto-join applies to Power Down only)",
                ev.label,
                ev.event_id,
            )
            continue
        if ev.octopoints_per_kwh is not None and ev.octopoints_per_kwh <= 0:
            _LOGGER.debug(
                "GridIQ skipping auto-join for 0-point Power Down event %s", ev.event_id
            )
            continue
        ok, msg = await async_join_flexibility_event(coordinator, ev.event_id)
        if ok:
            joined_count += 1
        else:
            _LOGGER.debug("GridIQ Octoplus auto-join deferred (%s): %s", ev.event_id, msg)

    return joined_count


def read_octoplus_points(coordinator: GridIQCoordinator) -> dict[str, Any] | None:
    if not bool(getattr(coordinator, "is_octopus_tariff", True)):
        return None
    eid = coordinator.get_entity_id(CONF_OCTOPLUS_POINTS_ENTITY)
    if not eid:
        for st in coordinator.hass.states.async_all("sensor"):
            if "octoplus_points" in st.entity_id.lower():
                eid = st.entity_id
                break
    if not eid:
        return None
    st = coordinator.hass.states.get(eid)
    if st is None or str(st.state).strip().lower() in ("", "unknown", "unavailable", "none"):
        return None
    pts = _safe_float(st.state)
    if pts is None or pts < 0.0:
        return None
    return {
        "entity_id": eid,
        "points": int(round(pts)),
        "gbp": round(pts / OCTOPOINTS_PER_GBP, 2),
    }


def get_flexibility_payload(
    coordinator: GridIQCoordinator,
    now: datetime.datetime | None = None,
) -> dict[str, Any]:
    now = _normalize_local_naive(now)

    cfg = coordinator.config
    events = collect_all_flexibility_events(coordinator, now=now)
    cutoff = now + datetime.timedelta(hours=48)
    opt_in_cutoff = now + datetime.timedelta(days=7)
    upcoming = [
        ev
        for ev in events
        if ev.end > now
        and (
            ev.start <= cutoff
            or (
                ev.start <= opt_in_cutoff
                and (
                    ev.joined
                    or ev.opted_out_locally
                    or (
                        ev.direction == "power_up"
                        and ev.can_join
                        and not ev.suppressed_by_overlap
                    )
                )
            )
        )
    ]
    joined_count = sum(1 for ev in upcoming if ev.joined and not ev.suppressed_by_overlap)
    opted_out_count = sum(1 for ev in upcoming if ev.opted_out_locally)
    opt_in_available_count = sum(
        1
        for ev in upcoming
        if ev.direction == "power_up"
        and ev.can_join
        and not ev.joined
        and not ev.opted_out_locally
        and not ev.suppressed_by_overlap
    )
    has_events_beyond_48h = any(ev.start > cutoff for ev in upcoming)

    is_octopus = bool(getattr(coordinator, "is_octopus_tariff", True))
    is_edf = bool(getattr(coordinator, "is_edf_tariff", False))
    axle_enabled = bool(cfg.get(CONF_ENABLE_AXLE_VPP, False))
    axle_mode = _get_axle_dispatch_mode(coordinator)
    free_cal_eid = str(cfg.get(CONF_FREE_ENERGY_CALENDAR) or "").strip()
    free_cal_low = free_cal_eid.lower()
    has_power_up = bool(
        is_octopus
        and (
            free_cal_eid
            or _discover_companion_event_eids(coordinator, free_cal_eid or None, "power_up")
        )
    )
    has_power_down = bool(
        is_octopus
        and (
            cfg.get(CONF_POWER_DOWN_CALENDAR)
            or _discover_companion_event_eids(coordinator, cfg.get(CONF_POWER_DOWN_CALENDAR), "power_down")
        )
    )
    has_edf_power_perks = bool(
        free_cal_eid
        and (not is_octopus)
        and (is_edf or "edf" in free_cal_low or "power_perks" in free_cal_low)
    )
    has_free_calendar = bool(free_cal_eid and (not is_octopus) and (not has_edf_power_perks))
    octoplus_points = read_octoplus_points(coordinator) if is_octopus else None
    active_yield = get_active_vpp_yield_event(coordinator, now=now)
    notify_configured = bool(
        cfg.get(CONF_ENABLE_FLEX_NOTIFICATIONS, DEFAULT_ENABLE_FLEX_NOTIFICATIONS)
    )
    resolved_targets = resolve_flex_notify_targets(coordinator)
    notify_enabled = bool(
        notify_configured
        and len(resolved_targets) > 0
        and coordinator.controls.get("flex_event_notifications", DEFAULT_FLEX_EVENT_NOTIFICATIONS)
    )
    notify_lead_min = _get_notify_lead_min(coordinator)

    return {
        "is_octopus_tariff": is_octopus,
        "is_edf_tariff": is_edf,
        "configured": bool(
            axle_enabled
            or has_power_up
            or has_power_down
            or has_edf_power_perks
            or has_free_calendar
            or octoplus_points
        ),
        "auto_join_octoplus": bool(is_octopus and coordinator.controls.get("flex_auto_join_octoplus", False)),
        "notifications_configured": notify_configured,
        "notifications_enabled": notify_enabled,
        "notify_lead_min": notify_lead_min,
        "notify_targets_count": len(resolved_targets),
        "default_export_bonus_p": round(_get_default_bonus_p(coordinator), 1),
        "providers": {
            "octopus_power_up": has_power_up,
            "octopus_power_down": has_power_down,
            "edf_power_perks": has_edf_power_perks,
            "free_energy_calendar": has_free_calendar,
            "axle_enabled": axle_enabled,
            "axle_mode": axle_mode,
            "axle_status": str(
                coordinator.data.get("axle_vpp_status")
                or ("entity" if cfg.get(CONF_AXLE_EVENT_ENTITY) else ("disabled" if not axle_enabled else "unconfigured"))
            ),
            "axle_error": str(coordinator.data.get("axle_vpp_error") or ""),
            "axle_last_poll": str(coordinator.data.get("axle_vpp_last_poll") or ""),
        },
        "octoplus_points": octoplus_points,
        "baseline": coordinator.storage.get_flex_baseline_coverage(now.date()) if is_octopus else None,
        "yielding_to_vpp": active_yield is not None,
        "yield_until": (
            (active_yield.end + datetime.timedelta(minutes=VPP_YIELD_POST_BUFFER_MIN)).strftime("%H:%M")
            if active_yield is not None
            else None
        ),
        "events": [ev.to_dict(now) for ev in upcoming],
        "active_count": sum(1 for ev in upcoming if ev.start <= now < ev.end and ev.joined),
        "upcoming_count": len(upcoming),
        "joined_count": joined_count,
        "opted_out_count": opted_out_count,
        "opt_in_available_count": opt_in_available_count,
        "has_events_beyond_48h": has_events_beyond_48h,
        "horizon_label": "7d" if has_events_beyond_48h else "48h",
        "leave_cutoff_minutes": _LEAVE_CUTOFF_MINUTES,
    }


# ---------------------------------------------------------------------------
# Event Reminder Notifications (Companion App Auto-Detect + HA Panel Fallback)
# ---------------------------------------------------------------------------


def _get_notify_lead_min(coordinator: GridIQCoordinator) -> int:
    """Return configured pre-event reminder lead time in minutes (clamped 5..120)."""
    try:
        raw = int(round(float(coordinator.config.get(CONF_FLEX_NOTIFY_LEAD_MIN, DEFAULT_FLEX_NOTIFY_LEAD_MIN))))
    except (ValueError, TypeError):
        raw = DEFAULT_FLEX_NOTIFY_LEAD_MIN
    return max(5, min(120, raw))


def _list_mobile_app_notify_services(hass: Any) -> list[str]:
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
    """Build SelectSelector dropdown options listing individual phones/tablets first, then HA Panel & All."""
    options: list[dict[str, str]] = []
    seen: set[str] = set()

    if hass is not None:
        for full_svc in _list_mobile_app_notify_services(hass):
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


def resolve_flex_notify_targets(coordinator: GridIQCoordinator) -> list[str]:
    """Resolve explicitly selected notification targets; returns [] when disabled or unselected."""
    if not bool(
        coordinator.config.get(
            CONF_ENABLE_FLEX_NOTIFICATIONS, DEFAULT_ENABLE_FLEX_NOTIFICATIONS
        )
    ):
        return []

    raw = coordinator.config.get(CONF_FLEX_NOTIFY_TARGETS)
    if isinstance(raw, str):
        configured = [raw] if raw.strip() else []
    elif isinstance(raw, (list, tuple, set)):
        configured = [str(x).strip() for x in raw if str(x).strip()]
    else:
        configured = []

    if not configured:
        return []

    resolved: list[str] = []
    for tok in configured:
        if tok == FLEX_NOTIFY_ALL_MOBILE_APPS:
            mobiles = _list_mobile_app_notify_services(coordinator.hass)
            if mobiles:
                for m in mobiles:
                    if m not in resolved:
                        resolved.append(m)
            elif FLEX_NOTIFY_PERSISTENT not in resolved:
                resolved.append(FLEX_NOTIFY_PERSISTENT)
        elif tok not in resolved:
            resolved.append(tok)

    return resolved


def _is_quiet_hours(now: datetime.datetime) -> bool:
    """Return True during overnight quiet hours (22:30-06:59 local time)."""
    mins = now.hour * 60 + now.minute
    return mins >= (22 * 60 + 30) or mins < (7 * 60)


def _format_day_word(start: datetime.datetime, now: datetime.datetime) -> str:
    if start.date() == now.date():
        return "Today"
    if start.date() == (now.date() + datetime.timedelta(days=1)):
        return "Tomorrow"
    return start.strftime("%a %d %b")


def _build_flex_notification_message(
    ev: FlexibilityEvent,
    *,
    stage: str,
    now: datetime.datetime,
) -> tuple[str, str, str]:
    """Craft actionable title, body & replacement tag for Power Up / Power Perks / Power Down / Axle."""
    tag = f"gridiq-flex-{ev.event_id}"
    mins_until = max(1, int(round((ev.start - now).total_seconds() / 60.0)))
    day_word = _format_day_word(ev.start, now)
    window = f"{ev.start.strftime('%H:%M')}–{ev.end.strftime('%H:%M')}"
    is_down = ev.direction == "power_down"
    join_tail = " Open GridIQ Agenda to tap Join." if (ev.can_join and not ev.joined) else ""

    if not is_down:
        cap_note = (
            f", {ev.effective_import_cap_kwh:.0f} kWh cap"
            if ev.import_cap_applies and ev.effective_import_cap_kwh > 0.0
            else ""
        )
        if stage == "reminder":
            title = f"⚡ {ev.label} starts in {mins_until} min"
            body = (
                f"{window} (0.0p import{cap_note}). Great time to run the dishwasher, washing machine, "
                f"or tumble dryer — GridIQ will auto-charge your battery.{join_tail}"
            )
        else:
            title = f"⚡ Free Electricity: {ev.label}"
            body = (
                f"{day_word} {window} (0.0p import{cap_note}). Plan ahead to shift laundry, dishwasher, "
                f"or dryer loads into this window while GridIQ charges your battery.{join_tail}"
            )
        return title, body, tag

    reward_note = (
        f" (+{ev.reward_p_per_kwh:.0f}p/kWh)"
        if ev.reward_p_per_kwh > 0.0
        else ""
    )
    est_note = (
        f", est. £{ev.est_bonus_gbp:.2f}"
        if ev.est_bonus_gbp is not None and ev.est_bonus_gbp >= 0.05
        else ""
    )
    if stage == "reminder":
        title = f"💰 {ev.label} starts in {mins_until} min"
        body = (
            f"{window}{reward_note}{est_note}. Hold off heavy appliances (oven, dryer, kettle) during "
            f"this window while GridIQ exports to maximise your reward.{join_tail}"
        )
    else:
        title = f"💰 Paid Export Event: {ev.label}"
        body = (
            f"{day_word} {window}{reward_note}{est_note}. GridIQ will pre-charge and export — avoid "
            f"heavy household appliances during this window to boost your reward.{join_tail}"
        )
    return title, body, tag


async def _async_deliver_notification(
    hass: Any,
    targets: list[str],
    *,
    title: str,
    message: str,
    tag: str,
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
                            "group": "gridiq-flex-events",
                            "url": "/lovelace/0",
                            "clickAction": "/lovelace/0",
                        }
                    await hass.services.async_call(
                        "notify",
                        svc_name,
                        payload,
                        blocking=False,
                    )
                    delivered += 1
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("GridIQ failed sending flexibility alert to %s: %s", target, err)
    return delivered


async def async_dispatch_flexibility_notifications(
    coordinator: GridIQCoordinator,
    *,
    now: datetime.datetime | None = None,
    events: list[FlexibilityEvent] | None = None,
) -> int:
    """Send deduplicated heads-up & pre-event reminders for Power Up / Power Perks / Power Down / Axle."""
    if not bool(
        coordinator.config.get(
            CONF_ENABLE_FLEX_NOTIFICATIONS, DEFAULT_ENABLE_FLEX_NOTIFICATIONS
        )
    ):
        return 0
    if not bool(
        coordinator.controls.get("flex_event_notifications", DEFAULT_FLEX_EVENT_NOTIFICATIONS)
    ):
        return 0

    now = _normalize_local_naive(now)
    targets = resolve_flex_notify_targets(coordinator)
    if not targets:
        return 0

    ev_list = events if events is not None else collect_all_flexibility_events(coordinator, now=now)
    lead_min = _get_notify_lead_min(coordinator)
    notified_reg = coordinator.storage.get_flex_notified_events()
    quiet = _is_quiet_hours(now)

    sent_count = 0
    for ev in ev_list:
        if ev.suppressed_by_overlap or ev.opted_out_locally:
            continue
        mins_until = (ev.start - now).total_seconds() / 60.0
        if mins_until <= 0.0 or mins_until > 48.0 * 60.0:
            continue

        sent_stages = list((notified_reg.get(ev.event_id) or {}).get("stages") or [])
        stage_to_send: str | None = None

        if mins_until <= float(lead_min):
            if "reminder" not in sent_stages:
                stage_to_send = "reminder"
        else:
            if "announced" not in sent_stages:
                if (not quiet) or mins_until <= 120.0:
                    stage_to_send = "announced"

        if not stage_to_send:
            continue

        title, body, tag = _build_flex_notification_message(ev, stage=stage_to_send, now=now)
        delivered = await _async_deliver_notification(
            coordinator.hass,
            targets,
            title=title,
            message=body,
            tag=tag,
        )
        if delivered > 0:
            coordinator.storage.mark_flex_event_notified(ev.event_id, stage_to_send, now_dt=now)
            sent_count += 1
            _LOGGER.info(
                "GridIQ sent '%s' alert for %s (%s) to %d target(s)",
                stage_to_send,
                ev.label,
                ev.event_id,
                delivered,
            )

    if sent_count > 0:
        await coordinator.storage.async_save()
    return sent_count


async def async_send_test_flex_notification(
    coordinator: GridIQCoordinator,
) -> dict[str, Any]:
    """Send an immediate test reminder to verify Companion App / HA Notification Panel delivery."""
    if not bool(
        coordinator.config.get(
            CONF_ENABLE_FLEX_NOTIFICATIONS, DEFAULT_ENABLE_FLEX_NOTIFICATIONS
        )
    ):
        return {
            "ok": False,
            "delivered": 0,
            "targets": [],
            "message": "Event alerts are turned off — enable them under Configure → Tariffs & Forecasts and pick your device(s).",
        }
    targets = resolve_flex_notify_targets(coordinator)
    if not targets:
        return {
            "ok": False,
            "delivered": 0,
            "targets": [],
            "message": "No alert devices selected — open Configure → Tariffs & Forecasts and select at least one phone, tablet, or HA Panel.",
        }
    lead_min = _get_notify_lead_min(coordinator)
    delivered = await _async_deliver_notification(
        coordinator.hass,
        targets,
        title="⚡ GridIQ Test Event Alert",
        message=(
            f"Notifications are connected! You'll get heads-up & {lead_min}-minute reminders "
            "before Octopus Power Up/Down, EDF Power Perks, and Axle VPP events so you can shift appliances."
        ),
        tag="gridiq-flex-test",
    )
    return {
        "ok": delivered > 0,
        "delivered": delivered,
        "targets": targets,
        "message": (
            f"Test alert sent to {delivered} target{'s' if delivered != 1 else ''} ({', '.join(targets)})."
            if delivered > 0
            else "No active notification services found — install the Home Assistant Companion App or enable Persistent Notifications."
        ),
    }


def persist_happy_hour_hints_from_payload(
    coordinator: GridIQCoordinator,
    payload: dict[str, Any],
    *,
    now_dt: datetime.datetime | None = None,
) -> bool:
    """Persist newly discovered Octopus Happy Hour spans/codes so bookings made in the app stay capped."""
    events = payload.get("events") if isinstance(payload, dict) else None
    if not isinstance(events, list) or not events:
        return False
    manual_state = _read_manual_state(coordinator)
    hh_spans: dict[str, str] = dict(manual_state.get("happy_hour_spans") or {})
    hh_codes: set[str] = set(manual_state.get("happy_hour_codes") or set())
    dirty = False
    for ev_d in events:
        if not isinstance(ev_d, dict):
            continue
        if ev_d.get("provider") != "octopus" or ev_d.get("session_subtype") != "happy_hour":
            continue
        st = parse_local_naive(ev_d.get("start"))
        et = parse_local_naive(ev_d.get("end"))
        if st is None or et is None:
            continue
        s_key = _span_key("octopus", str(ev_d.get("direction") or "power_up"), st, et)
        end_iso = et.isoformat()
        if hh_spans.get(s_key) != end_iso:
            hh_spans[s_key] = end_iso
            dirty = True
        code = str(ev_d.get("event_code") or "").strip()
        if code and code not in hh_codes:
            hh_codes.add(code)
            dirty = True
    if dirty:
        manual_state["happy_hour_spans"] = hh_spans
        manual_state["happy_hour_codes"] = hh_codes
        _persist_manual_state(coordinator, manual_state, now_dt=now_dt)
    return dirty
