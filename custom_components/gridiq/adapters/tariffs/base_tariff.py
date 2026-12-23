"""Core data models and UK DNO region definitions for GridIQ tariff adapters."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class TariffDirection(str, Enum):
    """Direction of energy flow for a tariff product."""

    IMPORT = "import"
    EXPORT = "export"


class TariffType(str, Enum):
    """Pricing structure of an electricity tariff."""

    FLAT = "flat"
    TOU = "tou"
    DYNAMIC = "dynamic"


# Standard UK Distribution Network Operator (DNO) Grid Supply Point (GSP) region codes
UK_DNO_REGIONS: dict[str, str] = {
    "A": "Eastern England",
    "B": "East Midlands",
    "C": "London",
    "D": "Merseyside & North Wales",
    "E": "West Midlands",
    "F": "North Eastern England",
    "G": "North Western England",
    "H": "Southern England",
    "J": "South Eastern England",
    "K": "South Wales",
    "L": "South Western England",
    "M": "Yorkshire",
    "N": "Southern Scotland",
    "P": "Northern Scotland",
}


def get_dno_region_select_options() -> list[dict[str, str]]:
    """Return Home Assistant SelectSelector options for UK DNO regions."""
    return [
        {"value": code, "label": f"{code} — {name}"}
        for code, name in UK_DNO_REGIONS.items()
    ]


@dataclass(frozen=True)
class TariffWindowBand:
    """A recurring local-time pricing band (start_min inclusive, end_min exclusive)."""

    start_hhmm: str
    end_hhmm: str
    rate_p: float
    is_offpeak: bool = False
    label: str = "Standard"


@dataclass(frozen=True)
class TariffProductSpec:
    """Metadata, Kraken API discovery hints, and offline fallback bands for one tariff leg."""

    product_id: str
    supplier: str
    name: str
    short_name: str
    direction: TariffDirection
    tariff_type: TariffType
    kraken_base_url: str | None = None
    product_code_prefixes: tuple[str, ...] = ()
    default_rate_p: float = 24.5
    default_standing_p: float = 55.0
    fallback_bands: tuple[TariffWindowBand, ...] = ()
    pairing_rule: str = "same_supplier"  # "same_supplier" | "excludes_tou" | "open_seg" | "any"
    supports_smart_slots: bool = False
    is_custom: bool = False


@dataclass(frozen=True)
class TariffPairing:
    """An eligibility-validated Import + Export tariff pairing shown on the Energy card."""

    pairing_id: str
    label: str
    short_label: str
    supplier: str
    import_product_id: str
    export_product_id: str
    supports_smart_slots: bool = False
    is_custom: bool = False
    is_international: bool = False
    notes: str = ""

    def to_meta_dict(self) -> dict[str, Any]:
        """Serialize pairing metadata for WebSocket / frontend display."""
        return {
            "pairing_id": self.pairing_id,
            "label": self.label,
            "short_label": self.short_label,
            "supplier": self.supplier,
            "import_product_id": self.import_product_id,
            "export_product_id": self.export_product_id,
            "supports_smart_slots": self.supports_smart_slots,
            "is_custom": self.is_custom,
            "is_international": self.is_international,
            "notes": self.notes,
        }


@dataclass
class ResolvedTariffRates:
    """Resolved 96-slot (48h) half-hourly import/export rates ready for the DP solver."""

    pairing_id: str
    label: str
    short_label: str
    supplier: str
    region: str
    import_p: list[float]  # 96 half-hour slots (p/kWh)
    export_p: list[float]  # 96 half-hour slots (p/kWh)
    standing_charge_p: float  # pence/day
    offpeak_mask: list[bool]  # 96 slots: True for designated off-peak / cheap ToU bands
    confirmed_import_mask: list[bool] = field(default_factory=lambda: [True] * 96)
    confirmed_export_mask: list[bool] = field(default_factory=lambda: [True] * 96)
    import_source: str = "fallback"  # "kraken_live" | "ha_sensor" | "agile_forecast" | "fallback" | "manual"
    export_source: str = "fallback"
    import_is_dynamic: bool = False
    export_is_dynamic: bool = False
    supports_smart_slots: bool = False
    forecast_slots_count: int = 0
    fetched_at: str = ""
    native_slot_minutes: int = 30
    slot_minutes: int = 30

    @property
    def confirmed_import_slots(self) -> int:
        return sum(1 for flag in self.confirmed_import_mask if flag)

    @property
    def confirmed_export_slots(self) -> int:
        return sum(1 for flag in self.confirmed_export_mask if flag)

    @property
    def slots_per_day(self) -> int:
        sm = int(self.slot_minutes or 30)
        return max(24, 1440 // (15 if sm <= 15 else 30))

    @property
    def has_tomorrow_import_confirmed(self) -> bool:
        spd = self.slots_per_day
        return any(self.confirmed_import_mask[spd : spd * 2])

    @property
    def has_tomorrow_export_confirmed(self) -> bool:
        spd = self.slots_per_day
        return any(self.confirmed_export_mask[spd : spd * 2])
