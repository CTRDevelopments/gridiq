"""Currency abstraction for UK (GBP/p) and European/International (EUR/ct, SEK/öre, etc.) installs."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .const import (
    CONF_CURRENCY_CODE,
    CONF_MARKET_REGION,
    DEFAULT_MARKET_REGION,
    MARKET_REGION_EU,
)


@dataclass(frozen=True)
class CurrencySpec:
    """Formatting & unit metadata for the active Home Assistant currency."""

    code: str
    symbol: str
    minor_unit: str
    minor_per_major: float = 100.0
    symbol_after: bool = False

    def format_major(self, amount: float, *, decimals: int = 2, signed: bool = False) -> str:
        """Format a major-currency amount (e.g. '£1.25', '€1.25', '12.50 kr')."""
        val = float(amount)
        sign = "-" if val < 0 else ("+" if signed and val > 0 else "")
        mag = f"{abs(val):.{decimals}f}"
        if self.symbol_after:
            return f"{sign}{mag} {self.symbol}"
        return f"{sign}{self.symbol}{mag}"

    def format_minor_rate(self, rate_minor: float, *, decimals: int = 1, per_kwh: bool = False) -> str:
        """Format a minor-unit tariff rate (e.g. '15.0p', '24.5 ct/kWh', '85.0 öre/kWh')."""
        val = float(rate_minor)
        sep = " " if len(self.minor_unit) > 1 else ""
        tail = "/kWh" if per_kwh else ""
        return f"{val:.{decimals}f}{sep}{self.minor_unit}{tail}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "symbol": self.symbol,
            "minor_unit": self.minor_unit,
            "minor_per_major": self.minor_per_major,
            "symbol_after": self.symbol_after,
        }


CURRENCY_TABLE: dict[str, CurrencySpec] = {
    "GBP": CurrencySpec("GBP", "£", "p", 100.0, False),
    "EUR": CurrencySpec("EUR", "€", "ct", 100.0, False),
    "SEK": CurrencySpec("SEK", "kr", "öre", 100.0, True),
    "NOK": CurrencySpec("NOK", "kr", "øre", 100.0, True),
    "DKK": CurrencySpec("DKK", "kr", "øre", 100.0, True),
    "PLN": CurrencySpec("PLN", "zł", "gr", 100.0, True),
    "CHF": CurrencySpec("CHF", "CHF", "Rp", 100.0, True),
    "USD": CurrencySpec("USD", "$", "¢", 100.0, False),
    "AUD": CurrencySpec("AUD", "A$", "c", 100.0, False),
    "NZD": CurrencySpec("NZD", "NZ$", "c", 100.0, False),
    "CAD": CurrencySpec("CAD", "C$", "c", 100.0, False),
}


def get_currency_spec(code: str | None) -> CurrencySpec:
    """Resolve an ISO-4217 currency code to a CurrencySpec (defaults to GBP)."""
    norm = str(code or "").strip().upper()
    if not norm:
        return CURRENCY_TABLE["GBP"]
    if norm in CURRENCY_TABLE:
        return CURRENCY_TABLE[norm]
    return CurrencySpec(norm, norm, f"{norm}c", 100.0, True)


def resolve_currency_spec(hass: Any | None, config: dict[str, Any] | None = None) -> CurrencySpec:
    """Resolve active currency from explicit config override, HA config currency, or market region."""
    cfg = config if isinstance(config, dict) else {}
    explicit = str(cfg.get(CONF_CURRENCY_CODE) or "").strip().upper()
    if explicit:
        return get_currency_spec(explicit)

    ha_cur = ""
    if hass is not None:
        ha_cfg = getattr(hass, "config", None)
        if ha_cfg is not None:
            ha_cur = str(getattr(ha_cfg, "currency", "") or "").strip().upper()

    market = str(cfg.get(CONF_MARKET_REGION) or DEFAULT_MARKET_REGION).strip().lower()
    if ha_cur:
        if market == "uk" and ha_cur not in CURRENCY_TABLE:
            return CURRENCY_TABLE["GBP"]
        return get_currency_spec(ha_cur)

    if market == MARKET_REGION_EU:
        return CURRENCY_TABLE["EUR"]
    return CURRENCY_TABLE["GBP"]


def get_currency_select_options() -> list[dict[str, str]]:
    """Return Config Flow dropdown options for optional currency override."""
    return [
        {"value": "", "label": "Auto (Use Home Assistant System Currency)"},
        {"value": "GBP", "label": "GBP (£ / p) — United Kingdom"},
        {"value": "EUR", "label": "EUR (€ / ct) — Eurozone (DE / NL / BE / FR / ES / IE / FI / AT)"},
        {"value": "SEK", "label": "SEK (kr / öre) — Sweden"},
        {"value": "NOK", "label": "NOK (kr / øre) — Norway"},
        {"value": "DKK", "label": "DKK (kr / øre) — Denmark"},
        {"value": "PLN", "label": "PLN (zł / gr) — Poland"},
        {"value": "CHF", "label": "CHF (CHF / Rp) — Switzerland"},
        {"value": "AUD", "label": "AUD (A$ / c) — Australia"},
        {"value": "USD", "label": "USD ($ / ¢) — United States"},
    ]
