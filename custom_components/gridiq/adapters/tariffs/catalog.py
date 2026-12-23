"""Built-in UK multi-supplier tariff product and pairing catalog for GridIQ."""

from __future__ import annotations

from .base_tariff import (
    TariffDirection,
    TariffPairing,
    TariffProductSpec,
    TariffType,
    TariffWindowBand,
)

OCTOPUS_KRAKEN_URL = "https://api.octopus.energy/v1/products/"
EDF_KRAKEN_URL = "https://api.edfgb-kraken.energy/v1/products/"
EON_KRAKEN_URL = "https://api.eonnext-kraken.energy/v1/products/"


# ---------------------------------------------------------------------------
# Individual Import & Export Tariff Products
# ---------------------------------------------------------------------------

TARIFF_PRODUCTS: tuple[TariffProductSpec, ...] = (
    # --- OCTOPUS ENERGY (IMPORT) ---
    TariffProductSpec(
        product_id="octopus_iog_import",
        supplier="Octopus Energy",
        name="Intelligent Octopus Go",
        short_name="Intelligent Go",
        direction=TariffDirection.IMPORT,
        tariff_type=TariffType.TOU,
        kraken_base_url=OCTOPUS_KRAKEN_URL,
        product_code_prefixes=("INTELLI-VAR-", "INTELLI-FIX-"),
        default_rate_p=27.5,
        default_standing_p=60.0,
        fallback_bands=(
            TariffWindowBand("23:30", "05:30", 7.0, is_offpeak=True, label="Off-Peak"),
        ),
        supports_smart_slots=True,
    ),
    TariffProductSpec(
        product_id="octopus_go_import",
        supplier="Octopus Energy",
        name="Octopus Go",
        short_name="Octopus Go",
        direction=TariffDirection.IMPORT,
        tariff_type=TariffType.TOU,
        kraken_base_url=OCTOPUS_KRAKEN_URL,
        product_code_prefixes=("GO-VAR-", "GO-FIX-"),
        default_rate_p=27.5,
        default_standing_p=60.0,
        fallback_bands=(
            TariffWindowBand("00:30", "05:30", 8.5, is_offpeak=True, label="Off-Peak"),
        ),
    ),
    TariffProductSpec(
        product_id="octopus_agile_import",
        supplier="Octopus Energy",
        name="Agile Octopus",
        short_name="Agile Import",
        direction=TariffDirection.IMPORT,
        tariff_type=TariffType.DYNAMIC,
        kraken_base_url=OCTOPUS_KRAKEN_URL,
        product_code_prefixes=("AGILE-",),
        default_rate_p=22.0,
        default_standing_p=60.0,
        fallback_bands=(
            TariffWindowBand("00:00", "05:00", 13.5, is_offpeak=True, label="Overnight"),
            TariffWindowBand("16:00", "19:00", 34.0, is_offpeak=False, label="Peak"),
        ),
    ),
    TariffProductSpec(
        product_id="octopus_cosy_import",
        supplier="Octopus Energy",
        name="Cosy Octopus",
        short_name="Cosy Octopus",
        direction=TariffDirection.IMPORT,
        tariff_type=TariffType.TOU,
        kraken_base_url=OCTOPUS_KRAKEN_URL,
        product_code_prefixes=("COSY-",),
        default_rate_p=26.5,
        default_standing_p=60.0,
        fallback_bands=(
            TariffWindowBand("04:00", "07:00", 13.5, is_offpeak=True, label="Cosy Dip"),
            TariffWindowBand("13:00", "16:00", 13.5, is_offpeak=True, label="Cosy Dip"),
            TariffWindowBand("16:00", "19:00", 39.5, is_offpeak=False, label="Cosy Peak"),
            TariffWindowBand("22:00", "00:00", 13.5, is_offpeak=True, label="Cosy Dip"),
        ),
    ),
    TariffProductSpec(
        product_id="octopus_flux_import",
        supplier="Octopus Energy",
        name="Octopus Flux Import",
        short_name="Octopus Flux",
        direction=TariffDirection.IMPORT,
        tariff_type=TariffType.TOU,
        kraken_base_url=OCTOPUS_KRAKEN_URL,
        product_code_prefixes=("FLUX-IMPORT-",),
        default_rate_p=26.0,
        default_standing_p=60.0,
        fallback_bands=(
            TariffWindowBand("02:00", "05:00", 15.5, is_offpeak=True, label="Flux Cheap"),
            TariffWindowBand("16:00", "19:00", 36.5, is_offpeak=False, label="Flux Peak"),
        ),
    ),
    TariffProductSpec(
        product_id="octopus_flexible_import",
        supplier="Octopus Energy",
        name="Flexible Octopus (SVT Benchmark)",
        short_name="Flexible Octopus",
        direction=TariffDirection.IMPORT,
        tariff_type=TariffType.FLAT,
        kraken_base_url=OCTOPUS_KRAKEN_URL,
        product_code_prefixes=("VAR-",),
        default_rate_p=26.32,
        default_standing_p=54.83,
    ),
    # --- OCTOPUS ENERGY (EXPORT) ---
    TariffProductSpec(
        product_id="octopus_outgoing_fixed",
        supplier="Octopus Energy",
        name="Outgoing Octopus Fixed",
        short_name="Outgoing Fixed",
        direction=TariffDirection.EXPORT,
        tariff_type=TariffType.FLAT,
        kraken_base_url=OCTOPUS_KRAKEN_URL,
        product_code_prefixes=("OUTGOING-VAR-", "OUTGOING-FIX-"),
        default_rate_p=12.0,
        default_standing_p=0.0,
        pairing_rule="same_supplier",
    ),
    TariffProductSpec(
        product_id="octopus_agile_export",
        supplier="Octopus Energy",
        name="Agile Outgoing Octopus",
        short_name="Agile Outgoing",
        direction=TariffDirection.EXPORT,
        tariff_type=TariffType.DYNAMIC,
        kraken_base_url=OCTOPUS_KRAKEN_URL,
        product_code_prefixes=("AGILE-OUTGOING-",),
        default_rate_p=12.0,
        default_standing_p=0.0,
        fallback_bands=(
            TariffWindowBand("16:00", "19:00", 22.0, is_offpeak=False, label="Export Peak"),
        ),
        pairing_rule="same_supplier",
    ),
    TariffProductSpec(
        product_id="octopus_prime_export",
        supplier="Octopus Energy",
        name="Outgoing Prime Octopus",
        short_name="Prime Outgoing",
        direction=TariffDirection.EXPORT,
        tariff_type=TariffType.TOU,
        kraken_base_url=OCTOPUS_KRAKEN_URL,
        product_code_prefixes=("OUTGOING-PRIME-",),
        default_rate_p=9.0,
        default_standing_p=0.0,
        fallback_bands=(
            TariffWindowBand("16:00", "19:00", 16.0, is_offpeak=False, label="Prime Peak"),
        ),
        pairing_rule="same_supplier",
    ),
    TariffProductSpec(
        product_id="octopus_flux_export",
        supplier="Octopus Energy",
        name="Octopus Flux Export",
        short_name="Flux Export",
        direction=TariffDirection.EXPORT,
        tariff_type=TariffType.TOU,
        kraken_base_url=OCTOPUS_KRAKEN_URL,
        product_code_prefixes=("FLUX-EXPORT-",),
        default_rate_p=11.0,
        default_standing_p=0.0,
        fallback_bands=(
            TariffWindowBand("02:00", "05:00", 5.5, is_offpeak=True, label="Flux Night"),
            TariffWindowBand("16:00", "19:00", 24.5, is_offpeak=False, label="Flux Peak"),
        ),
        pairing_rule="same_supplier",
    ),
    # --- EDF ENERGY (IMPORT & EXPORT) ---
    TariffProductSpec(
        product_id="edf_goelectric_import",
        supplier="EDF Energy",
        name="EDF GoElectric",
        short_name="EDF GoElectric",
        direction=TariffDirection.IMPORT,
        tariff_type=TariffType.TOU,
        kraken_base_url=EDF_KRAKEN_URL,
        product_code_prefixes=("GOELECTRIC", "GO-ELECTRIC", "EV-"),
        default_rate_p=27.0,
        default_standing_p=58.0,
        fallback_bands=(
            TariffWindowBand("23:00", "06:00", 6.66, is_offpeak=True, label="GoElectric Off-Peak"),
        ),
        supports_smart_slots=True,
    ),
    TariffProductSpec(
        product_id="edf_freephase_static_import",
        supplier="EDF Energy",
        name="EDF FreePhase Static",
        short_name="EDF FreePhase",
        direction=TariffDirection.IMPORT,
        tariff_type=TariffType.TOU,
        kraken_base_url=EDF_KRAKEN_URL,
        product_code_prefixes=("FREEPHASE-STATIC", "FREEPHASE"),
        default_rate_p=24.5,
        default_standing_p=58.0,
        fallback_bands=(
            TariffWindowBand("23:00", "06:00", 12.0, is_offpeak=True, label="Green"),
            TariffWindowBand("16:00", "19:00", 39.0, is_offpeak=False, label="Red Peak"),
        ),
    ),
    TariffProductSpec(
        product_id="edf_export_12m",
        supplier="EDF Energy",
        name="EDF Export 12m",
        short_name="Export 12m",
        direction=TariffDirection.EXPORT,
        tariff_type=TariffType.FLAT,
        kraken_base_url=EDF_KRAKEN_URL,
        product_code_prefixes=("EXPORT-12M", "EXPORT"),
        default_rate_p=13.0,
        default_standing_p=0.0,
        pairing_rule="same_supplier",
    ),
    # --- E.ON NEXT (IMPORT & EXPORT) ---
    TariffProductSpec(
        product_id="eon_next_drive_smart_import",
        supplier="E.ON Next",
        name="E.ON Next Drive Smart",
        short_name="Next Drive Smart",
        direction=TariffDirection.IMPORT,
        tariff_type=TariffType.TOU,
        kraken_base_url=EON_KRAKEN_URL,
        product_code_prefixes=("NEXT-DRIVE-SMART", "DRIVE-SMART"),
        default_rate_p=27.5,
        default_standing_p=60.0,
        fallback_bands=(
            TariffWindowBand("00:00", "06:00", 6.5, is_offpeak=True, label="Off-Peak"),
        ),
        supports_smart_slots=True,
    ),
    TariffProductSpec(
        product_id="eon_next_drive_fixed_import",
        supplier="E.ON Next",
        name="E.ON Next Drive Fixed",
        short_name="Next Drive Fixed",
        direction=TariffDirection.IMPORT,
        tariff_type=TariffType.TOU,
        kraken_base_url=EON_KRAKEN_URL,
        product_code_prefixes=("NEXT-DRIVE-FIX", "NEXT-DRIVE"),
        default_rate_p=27.0,
        default_standing_p=60.0,
        fallback_bands=(
            TariffWindowBand("00:00", "06:00", 8.5, is_offpeak=True, label="Off-Peak"),
        ),
    ),
    TariffProductSpec(
        product_id="eon_next_flex_export",
        supplier="E.ON Next",
        name="E.ON Next Flex Export",
        short_name="Flex Export",
        direction=TariffDirection.EXPORT,
        tariff_type=TariffType.FLAT,
        kraken_base_url=EON_KRAKEN_URL,
        product_code_prefixes=("NEXT-FLEX-EXPORT", "FLEX-EXPORT"),
        default_rate_p=6.0,
        default_standing_p=0.0,
        pairing_rule="open_seg",
    ),
    TariffProductSpec(
        product_id="eon_next_export_fixed",
        supplier="E.ON Next",
        name="E.ON Next Export Fixed",
        short_name="Export Fixed",
        direction=TariffDirection.EXPORT,
        tariff_type=TariffType.FLAT,
        kraken_base_url=EON_KRAKEN_URL,
        product_code_prefixes=("NEXT-EXPORT-FIX",),
        default_rate_p=8.5,
        default_standing_p=0.0,
        pairing_rule="open_seg",
    ),
    # --- CUSTOM / MANUAL / HA SENSOR-FED ---
    TariffProductSpec(
        product_id="custom_import",
        supplier="Custom",
        name="Custom Import Rates",
        short_name="Custom Import",
        direction=TariffDirection.IMPORT,
        tariff_type=TariffType.TOU,
        default_rate_p=28.0,
        default_standing_p=55.0,
        pairing_rule="any",
        is_custom=True,
    ),
    TariffProductSpec(
        product_id="custom_export",
        supplier="Custom",
        name="Custom Export Rates",
        short_name="Custom Export",
        direction=TariffDirection.EXPORT,
        tariff_type=TariffType.FLAT,
        default_rate_p=12.0,
        default_standing_p=0.0,
        pairing_rule="any",
        is_custom=True,
    ),
)

TARIFF_PRODUCT_MAP: dict[str, TariffProductSpec] = {
    p.product_id: p for p in TARIFF_PRODUCTS
}


# ---------------------------------------------------------------------------
# Eligibility-Validated Import + Export Pairings (Real Names for Energy Card)
# ---------------------------------------------------------------------------

TARIFF_PAIRINGS: tuple[TariffPairing, ...] = (
    # Octopus Energy
    TariffPairing(
        pairing_id="octopus_iog__agile_out",
        label="Intelligent Octopus Go + Agile Outgoing",
        short_label="Intelligent Go + Agile Out",
        supplier="Octopus Energy",
        import_product_id="octopus_iog_import",
        export_product_id="octopus_agile_export",
        supports_smart_slots=True,
        notes="23:30–05:30 off-peak + EV smart slots paired with 30-min Agile Outgoing export.",
    ),
    TariffPairing(
        pairing_id="octopus_iog__outgoing_fixed",
        label="Intelligent Octopus Go + Outgoing Fixed",
        short_label="Intelligent Go + Outgoing",
        supplier="Octopus Energy",
        import_product_id="octopus_iog_import",
        export_product_id="octopus_outgoing_fixed",
        supports_smart_slots=True,
        notes="23:30–05:30 off-peak + EV smart slots paired with flat Outgoing Octopus Fixed.",
    ),
    TariffPairing(
        pairing_id="octopus_iog__prime_out",
        label="Intelligent Octopus Go + Prime Outgoing",
        short_label="Intelligent Go + Prime Out",
        supplier="Octopus Energy",
        import_product_id="octopus_iog_import",
        export_product_id="octopus_prime_export",
        supports_smart_slots=True,
        notes="23:30–05:30 off-peak paired with Outgoing Prime (16p 16:00–19:00 / 9p standard).",
    ),
    TariffPairing(
        pairing_id="octopus_go__agile_out",
        label="Octopus Go + Agile Outgoing",
        short_label="Octopus Go + Agile Out",
        supplier="Octopus Energy",
        import_product_id="octopus_go_import",
        export_product_id="octopus_agile_export",
        notes="00:30–05:30 off-peak paired with 30-min Agile Outgoing export.",
    ),
    TariffPairing(
        pairing_id="octopus_go__outgoing_fixed",
        label="Octopus Go + Outgoing Fixed",
        short_label="Octopus Go + Outgoing",
        supplier="Octopus Energy",
        import_product_id="octopus_go_import",
        export_product_id="octopus_outgoing_fixed",
        notes="00:30–05:30 off-peak paired with flat Outgoing Octopus Fixed.",
    ),
    TariffPairing(
        pairing_id="octopus_agile__agile_out",
        label="Agile Octopus + Agile Outgoing",
        short_label="Agile Import + Agile Out",
        supplier="Octopus Energy",
        import_product_id="octopus_agile_import",
        export_product_id="octopus_agile_export",
        notes="Half-hourly wholesale Agile Import paired with Agile Outgoing export.",
    ),
    TariffPairing(
        pairing_id="octopus_cosy__outgoing_fixed",
        label="Cosy Octopus + Outgoing Fixed",
        short_label="Cosy + Outgoing Fixed",
        supplier="Octopus Energy",
        import_product_id="octopus_cosy_import",
        export_product_id="octopus_outgoing_fixed",
        notes="3 daily heat-pump dip windows (04–07, 13–16, 22–00) + Outgoing Fixed.",
    ),
    TariffPairing(
        pairing_id="octopus_cosy__agile_out",
        label="Cosy Octopus + Agile Outgoing",
        short_label="Cosy + Agile Out",
        supplier="Octopus Energy",
        import_product_id="octopus_cosy_import",
        export_product_id="octopus_agile_export",
        notes="3 daily Cosy dip windows paired with 30-min Agile Outgoing export.",
    ),
    TariffPairing(
        pairing_id="octopus_flux__flux_out",
        label="Octopus Flux Import + Flux Export",
        short_label="Octopus Flux (Imp + Exp)",
        supplier="Octopus Energy",
        import_product_id="octopus_flux_import",
        export_product_id="octopus_flux_export",
        notes="02:00–05:00 cheap Flux import paired with 16:00–19:00 premium Flux export.",
    ),
    # EDF Energy
    TariffPairing(
        pairing_id="edf_goelectric__export_12m",
        label="EDF GoElectric + Export 12m",
        short_label="EDF GoElectric + Exp 12m",
        supplier="EDF Energy",
        import_product_id="edf_goelectric_import",
        export_product_id="edf_export_12m",
        notes="7-hour 23:00–06:00 off-peak paired with EDF Export 12m fixed export.",
    ),
    TariffPairing(
        pairing_id="edf_freephase__export_12m",
        label="EDF FreePhase Static + Export 12m",
        short_label="EDF FreePhase + Exp 12m",
        supplier="EDF Energy",
        import_product_id="edf_freephase_static_import",
        export_product_id="edf_export_12m",
        notes="3-band Green/Amber/Red ToU import paired with EDF Export 12m fixed export.",
    ),
    # E.ON Next (excludes Next Export Exclusive 13p which prohibits ToU import tariffs)
    TariffPairing(
        pairing_id="eon_next_drive_smart__flex_export",
        label="E.ON Next Drive Smart + Flex Export",
        short_label="E.ON Drive Smart + Flex",
        supplier="E.ON Next",
        import_product_id="eon_next_drive_smart_import",
        export_product_id="eon_next_flex_export",
        supports_smart_slots=True,
        notes="00:00–06:00 off-peak + smart slots paired with E.ON Next Flex Export.",
    ),
    TariffPairing(
        pairing_id="eon_next_drive_smart__export_fixed",
        label="E.ON Next Drive Smart + Export Fixed",
        short_label="E.ON Drive Smart + Fixed",
        supplier="E.ON Next",
        import_product_id="eon_next_drive_smart_import",
        export_product_id="eon_next_export_fixed",
        supports_smart_slots=True,
        notes="00:00–06:00 off-peak + smart slots paired with E.ON Next Export Fixed.",
    ),
    TariffPairing(
        pairing_id="eon_next_drive_fixed__export_fixed",
        label="E.ON Next Drive Fixed + Export Fixed",
        short_label="E.ON Drive Fixed + Exp",
        supplier="E.ON Next",
        import_product_id="eon_next_drive_fixed_import",
        export_product_id="eon_next_export_fixed",
        notes="00:00–06:00 off-peak fixed rate paired with E.ON Next Export Fixed.",
    ),
    # European / International Dynamic Spot Markets (Nord Pool / EPEX Spot / ENTSO-e / Tibber)
    TariffPairing(
        pairing_id="eu_spot_dynamic",
        label="European / International Spot Market (Nord Pool / EPEX / ENTSO-e / Tibber)",
        short_label="EU Spot Dynamic",
        supplier="International Spot",
        import_product_id="custom_import",
        export_product_id="custom_export",
        is_custom=True,
        is_international=True,
        notes="Reads live 15-min / 30-min / 60-min spot prices from Nord Pool, EPEX Spot, ENTSO-e, or Tibber with optional VAT, surcharge & hourly DSO transport fee overlay.",
    ),
    # Custom / Manual / HA Sensors
    TariffPairing(
        pairing_id="custom_manual",
        label="Custom Tariff (Manual / HA Sensors)",
        short_label="Custom Tariff",
        supplier="Custom",
        import_product_id="custom_import",
        export_product_id="custom_export",
        is_custom=True,
        notes="Uses your configured Peak/Off-Peak/Export rates, Off-Peak periods, and optional HA rate sensors.",
    ),
)

TARIFF_PAIRING_MAP: dict[str, TariffPairing] = {
    p.pairing_id: p for p in TARIFF_PAIRINGS
}

DEFAULT_ACTIVE_TARIFF_PAIRING = "octopus_iog__agile_out"
DEFAULT_EU_TARIFF_PAIRING = "eu_spot_dynamic"
DEFAULT_COMPARE_TARIFF_PAIRINGS: tuple[str, ...] = (
    "octopus_iog__outgoing_fixed",
    "octopus_agile__agile_out",
    "octopus_cosy__outgoing_fixed",
    "edf_goelectric__export_12m",
)


def list_pairings() -> tuple[TariffPairing, ...]:
    """Return all registered tariff pairings in UI display order."""
    return TARIFF_PAIRINGS


def get_pairing(pairing_id: str | None) -> TariffPairing:
    """Resolve a pairing_id, falling back to the default Intelligent Go + Agile Outgoing."""
    if pairing_id and pairing_id in TARIFF_PAIRING_MAP:
        return TARIFF_PAIRING_MAP[pairing_id]
    return TARIFF_PAIRING_MAP[DEFAULT_ACTIVE_TARIFF_PAIRING]


def get_product(product_id: str) -> TariffProductSpec:
    """Resolve a product_id from the catalog."""
    return TARIFF_PRODUCT_MAP[product_id]


def get_pairing_select_options(*, market_region: str | None = None) -> list[dict[str, str]]:
    """Return Home Assistant SelectSelector options filtered cleanly by market region."""
    if str(market_region or "").strip().lower() == "eu":
        return [
            {"value": p.pairing_id, "label": p.label}
            for p in TARIFF_PAIRINGS
            if p.is_international or p.pairing_id == "custom_manual"
        ]
    return [
        {"value": p.pairing_id, "label": p.label}
        for p in TARIFF_PAIRINGS
    ]
