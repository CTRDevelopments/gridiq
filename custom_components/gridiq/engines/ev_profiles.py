"""Curated local EV battery & AC onboard-charger database (zero cloud dependencies).

Every profile uses net/usable battery capacity (kWh, never gross brochure capacity),
typical onboard AC charger maximum power (kW) & phase count, and conservative physics
priors for onboard charger efficiency (eta_obc) and awake vehicle load (p_awake_kw).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

EV_PROFILE_CUSTOM = "custom"
DEFAULT_EV_CAPACITY_KWH = 64.0
DEFAULT_EV_OBC_EFF = 0.93
DEFAULT_EV_AWAKE_KW = 0.25


@dataclass(frozen=True)
class EVProfile:
    """Usable battery & AC charging specification for a known EV model/trim."""

    profile_id: str
    make: str
    model: str
    variant: str
    usable_kwh: float
    ac_max_kw: float
    ac_phases: int
    default_obc_eff: float = DEFAULT_EV_OBC_EFF
    default_awake_kw: float = DEFAULT_EV_AWAKE_KW

    @property
    def label(self) -> str:
        if self.profile_id == EV_PROFILE_CUSTOM:
            return "Custom / Other EV (Enter Usable kWh Manually)"
        var = f" {self.variant}" if self.variant else ""
        return f"{self.make} {self.model}{var} ({self.usable_kwh:.1f} kWh · {self.ac_max_kw:g} kW {self.ac_phases}P)"

    @property
    def default_max_amps(self) -> int:
        if self.ac_phases >= 3:
            return 32 if self.ac_max_kw >= 20.0 else 16
        return 32 if self.ac_max_kw >= 6.5 else 16

    def to_dict(self) -> dict[str, Any]:
        return {
            "profile_id": self.profile_id,
            "make": self.make,
            "model": self.model,
            "variant": self.variant,
            "label": self.label,
            "usable_kwh": self.usable_kwh,
            "ac_max_kw": self.ac_max_kw,
            "ac_phases": self.ac_phases,
            "default_max_amps": self.default_max_amps,
            "default_obc_eff": self.default_obc_eff,
            "default_awake_kw": self.default_awake_kw,
        }


EV_PROFILES: tuple[EVProfile, ...] = (
    EVProfile(EV_PROFILE_CUSTOM, "Custom", "Other EV", "", DEFAULT_EV_CAPACITY_KWH, 7.4, 1),
    # Audi
    EVProfile("audi_q4_35_52", "Audi", "Q4 e-tron", "35 (52 kWh)", 52.0, 7.4, 1),
    EVProfile("audi_q4_40_45_77", "Audi", "Q4 e-tron", "40 / 45 / 50 / 55 (77 kWh)", 77.0, 11.0, 3),
    EVProfile("audi_q6_etron_95", "Audi", "Q6 e-tron", "Performance / quattro (94.9 kWh)", 94.9, 11.0, 3),
    EVProfile("audi_q8_etron_50", "Audi", "Q8 e-tron", "50 (89.0 kWh)", 89.0, 11.0, 3),
    EVProfile("audi_q8_etron_55", "Audi", "Q8 e-tron", "55 (106.0 kWh)", 106.0, 11.0, 3),
    EVProfile("audi_etron_gt_83", "Audi", "e-tron GT", "J1 (83.7 kWh)", 83.7, 11.0, 3),
    EVProfile("audi_etron_gt_97", "Audi", "e-tron GT", "2024+ (97.0 kWh)", 97.0, 22.0, 3),
    # BMW
    EVProfile("bmw_i3_120ah", "BMW", "i3", "120Ah (37.9 kWh)", 37.9, 11.0, 3),
    EVProfile("bmw_i4_35", "BMW", "i4", "eDrive35 (67.1 kWh)", 67.1, 11.0, 3),
    EVProfile("bmw_i4_40_m50", "BMW", "i4", "eDrive40 / M50 (81.1 kWh)", 81.1, 11.0, 3),
    EVProfile("bmw_i5_81", "BMW", "i5", "eDrive40 / M60 (81.2 kWh)", 81.2, 11.0, 3),
    EVProfile("bmw_ix1_64", "BMW", "iX1 / iX2", "eDrive20 / xDrive30 (64.7 kWh)", 64.7, 11.0, 3),
    EVProfile("bmw_ix3_74", "BMW", "iX3", "80 gross (74.0 kWh)", 74.0, 11.0, 3),
    EVProfile("bmw_ix_40", "BMW", "iX", "xDrive40 (71.0 kWh)", 71.0, 11.0, 3),
    EVProfile("bmw_ix_50", "BMW", "iX", "xDrive50 / M60 (105.2 kWh)", 105.2, 11.0, 3),
    # BYD
    EVProfile("byd_dolphin_surf_38", "BYD", "Dolphin Surf", "Standard (38.9 kWh)", 38.9, 7.4, 1),
    EVProfile("byd_dolphin_45", "BYD", "Dolphin", "Active / Boost (44.9 kWh)", 44.9, 7.4, 1),
    EVProfile("byd_dolphin_60", "BYD", "Dolphin", "Comfort / Design (60.4 kWh)", 60.4, 11.0, 3),
    EVProfile("byd_atto3_60", "BYD", "Atto 3", "60.5 kWh", 60.5, 11.0, 3),
    EVProfile("byd_seal_82", "BYD", "Seal / Sealion 7", "Design / Excellence (82.5 kWh)", 82.5, 11.0, 3),
    # Cupra
    EVProfile("cupra_born_58", "Cupra", "Born", "58 / 59 kWh", 58.0, 11.0, 3),
    EVProfile("cupra_born_77", "Cupra", "Born", "77 / 79 kWh (VZ)", 77.0, 11.0, 3),
    EVProfile("cupra_tavascan_77", "Cupra", "Tavascan", "77 kWh", 77.0, 11.0, 3),
    # Dacia / Stellantis
    EVProfile("dacia_spring_25", "Dacia", "Spring", "26.8 gross (25.0 kWh)", 25.0, 6.6, 1),
    EVProfile("fiat_500e_37", "Fiat", "500e", "42 gross (37.3 kWh)", 37.3, 11.0, 3),
    EVProfile("citroen_ec3_44", "Citroen", "e-C3", "44.0 kWh LFP", 44.0, 7.4, 1),
    EVProfile("peugeot_e208_46", "Peugeot", "e-208 / e-2008", "50 gross (46.3 kWh)", 46.3, 7.4, 1),
    EVProfile("peugeot_e208_51", "Peugeot", "e-208 / e-2008", "54 gross (50.8 kWh)", 50.8, 11.0, 3),
    EVProfile("vauxhall_corsa_46", "Vauxhall", "Corsa / Mokka Electric", "50 gross (46.3 kWh)", 46.3, 7.4, 1),
    EVProfile("vauxhall_corsa_51", "Vauxhall", "Corsa / Mokka / Astra Electric", "54 gross (50.8 kWh)", 50.8, 11.0, 3),
    # Ford
    EVProfile("ford_mache_sr_70", "Ford", "Mustang Mach-E", "Standard Range (70.0 kWh)", 70.0, 11.0, 3),
    EVProfile("ford_mache_er_91", "Ford", "Mustang Mach-E", "Extended Range (91.0 kWh)", 91.0, 11.0, 3),
    EVProfile("ford_explorer_77", "Ford", "Explorer / Capri EV", "Extended Range (77.0 kWh)", 77.0, 11.0, 3),
    # Hyundai
    EVProfile("hyundai_insterev_46", "Hyundai", "Inster", "Long Range (46.0 kWh)", 46.0, 11.0, 3),
    EVProfile("hyundai_kona_39", "Hyundai", "Kona Electric", "39.2 kWh", 39.2, 7.4, 1),
    EVProfile("hyundai_kona_48", "Hyundai", "Kona Electric", "2024+ Standard (48.4 kWh)", 48.4, 11.0, 3),
    EVProfile("hyundai_kona_64", "Hyundai", "Kona Electric", "64.0 / 65.4 kWh", 65.4, 11.0, 3),
    EVProfile("hyundai_ioniq5_58", "Hyundai", "IONIQ 5", "Standard Range (58.0 / 60.0 kWh)", 58.0, 11.0, 3),
    EVProfile("hyundai_ioniq5_74", "Hyundai", "IONIQ 5 / IONIQ 6", "77.4 gross (74.0 kWh)", 74.0, 11.0, 3),
    EVProfile("hyundai_ioniq5_80", "Hyundai", "IONIQ 5", "2024+ 84 gross (80.0 kWh)", 80.0, 11.0, 3),
    # Jaguar
    EVProfile("jaguar_ipace_84", "Jaguar", "I-PACE", "EV400 (84.7 kWh)", 84.7, 11.0, 3),
    # Kia
    EVProfile("kia_soul_64", "Kia", "Soul EV", "64.0 kWh", 64.0, 7.4, 1),
    EVProfile("kia_niro_64", "Kia", "Niro EV / e-Niro", "64.8 kWh", 64.8, 11.0, 3),
    EVProfile("kia_ev3_55", "Kia", "EV3", "Standard Range (55.0 kWh)", 55.0, 11.0, 3),
    EVProfile("kia_ev3_78", "Kia", "EV3", "Long Range 81.4 gross (78.0 kWh)", 78.0, 11.0, 3),
    EVProfile("kia_ev6_74", "Kia", "EV6", "77.4 gross (74.0 kWh)", 74.0, 11.0, 3),
    EVProfile("kia_ev6_80", "Kia", "EV6", "2025+ 84 gross (80.0 kWh)", 80.0, 11.0, 3),
    EVProfile("kia_ev9_96", "Kia", "EV9", "99.8 gross (96.0 kWh)", 96.0, 11.0, 3),
    # Mercedes-Benz
    EVProfile("merc_eqa_eqb_66", "Mercedes-Benz", "EQA / EQB", "250 / 300 / 350 (66.5 kWh)", 66.5, 11.0, 3),
    EVProfile("merc_eqa_250plus_70", "Mercedes-Benz", "EQA / EQB", "250+ (70.5 kWh)", 70.5, 11.0, 3),
    EVProfile("merc_eqe_90", "Mercedes-Benz", "EQE", "350+ / 500 (90.6 kWh)", 90.6, 11.0, 3),
    # MG
    EVProfile("mg_mg4_51", "MG", "MG4 EV", "SE Standard Range (50.8 kWh LFP)", 50.8, 7.4, 1),
    EVProfile("mg_mg4_62", "MG", "MG4 EV", "SE / Trophy Long Range (61.7 kWh)", 61.7, 7.4, 1),
    EVProfile("mg_mg4_74", "MG", "MG4 EV", "Extended Range (74.4 kWh)", 74.4, 11.0, 3),
    EVProfile("mg_mg5_57", "MG", "MG5 EV", "Long Range (57.4 kWh)", 57.4, 7.4, 1),
    EVProfile("mg_zs_ev_68", "MG", "ZS EV", "Long Range (68.3 kWh)", 68.3, 7.4, 1),
    # MINI
    EVProfile("mini_cooper_se_29", "MINI", "Cooper Electric", "F56 SE (28.9 kWh)", 28.9, 11.0, 3),
    EVProfile("mini_cooper_e_37", "MINI", "Cooper Electric", "J01 E (36.6 kWh)", 36.6, 11.0, 3),
    EVProfile("mini_cooper_se_49", "MINI", "Cooper / Aceman Electric", "J01 SE (49.2 kWh)", 49.2, 11.0, 3),
    EVProfile("mini_countryman_65", "MINI", "Countryman Electric", "E / SE ALL4 (64.6 kWh)", 64.6, 11.0, 3),
    # Nissan
    EVProfile("nissan_leaf_39", "Nissan", "Leaf", "40 gross (39.0 kWh)", 39.0, 6.6, 1),
    EVProfile("nissan_leaf_59", "Nissan", "Leaf e+", "62 gross (59.0 kWh)", 59.0, 6.6, 1),
    EVProfile("nissan_leaf_my26_75", "Nissan", "Leaf", "MY26 Extended Range (75.1 kWh)", 75.1, 11.0, 3),
    EVProfile("nissan_ariya_63", "Nissan", "Ariya", "63.0 kWh", 63.0, 7.4, 1),
    EVProfile("nissan_ariya_87", "Nissan", "Ariya", "87.0 kWh", 87.0, 22.0, 3),
    # Polestar
    EVProfile("polestar_2_sr_67", "Polestar", "2", "Standard Range (67.0 kWh)", 67.0, 11.0, 3),
    EVProfile("polestar_2_lr_75", "Polestar", "2", "Long Range 78 gross (75.0 kWh)", 75.0, 11.0, 3),
    EVProfile("polestar_2_lr_79", "Polestar", "2", "MY24+ Long Range 82 gross (79.0 kWh)", 79.0, 11.0, 3),
    EVProfile("polestar_4_94", "Polestar", "4", "Long Range (94.0 kWh)", 94.0, 22.0, 3),
    # Porsche
    EVProfile("porsche_taycan_j1_71", "Porsche", "Taycan", "J1 Performance Battery (71.0 kWh)", 71.0, 11.0, 3),
    EVProfile("porsche_taycan_j1_83", "Porsche", "Taycan", "J1 Performance Plus (83.7 kWh · 11/22 kW)", 83.7, 22.0, 3),
    EVProfile("porsche_taycan_j12_82", "Porsche", "Taycan", "2024+ J1.2 Performance (82.3 kWh)", 82.3, 11.0, 3),
    EVProfile("porsche_taycan_j12_97", "Porsche", "Taycan", "2024+ J1.2 Performance Plus (97.0 kWh)", 97.0, 22.0, 3),
    EVProfile("porsche_macan_95", "Porsche", "Macan Electric", "4 / Turbo (95.0 kWh)", 95.0, 11.0, 3),
    # Renault
    EVProfile("renault_zoe_52", "Renault", "Zoe", "ZE50 (52.0 kWh)", 52.0, 22.0, 3, 0.90, 0.30),
    EVProfile("renault_5_40", "Renault", "5 E-Tech", "40 kWh Urban Range", 40.0, 11.0, 3),
    EVProfile("renault_5_52", "Renault", "5 E-Tech", "52 kWh Comfort Range", 52.0, 11.0, 3),
    EVProfile("renault_megane_60", "Renault", "Megane E-Tech", "EV60 (60.0 kWh)", 60.0, 22.0, 3),
    EVProfile("renault_scenic_87", "Renault", "Scenic E-Tech", "EV87 Long Range (87.0 kWh)", 87.0, 22.0, 3),
    # Skoda
    EVProfile("skoda_elroq_59", "Skoda", "Elroq", "60 (59.0 kWh)", 59.0, 11.0, 3),
    EVProfile("skoda_elroq_77", "Skoda", "Elroq / Enyaq", "80 / 85 / vRS (77.0 kWh)", 77.0, 11.0, 3),
    EVProfile("skoda_enyaq_58", "Skoda", "Enyaq", "60 (58.0 kWh)", 58.0, 11.0, 3),
    # Tesla
    EVProfile("tesla_m3_sr_50", "Tesla", "Model 3", "SR+ 2019-2021 (50.0 kWh)", 50.0, 11.0, 3),
    EVProfile("tesla_m3_rwd_57", "Tesla", "Model 3", "RWD LFP 2022-2026 Highland (57.5 / 60.0 kWh)", 57.5, 11.0, 3),
    EVProfile("tesla_m3_lr_75", "Tesla", "Model 3", "Long Range / Performance (75.0 kWh)", 75.0, 11.0, 3),
    EVProfile("tesla_my_rwd_57", "Tesla", "Model Y", "RWD LFP / Juniper RWD (57.5 / 60.0 kWh)", 57.5, 11.0, 3),
    EVProfile("tesla_my_lr_75", "Tesla", "Model Y", "Long Range / Performance / Juniper LR (75.0 kWh)", 75.0, 11.0, 3),
    EVProfile("tesla_ms_mx_95", "Tesla", "Model S / Model X", "Dual Motor / Plaid (95.0 kWh)", 95.0, 11.0, 3),
    # Volkswagen
    EVProfile("vw_id3_52", "Volkswagen", "ID.3", "Pure (52.0 kWh)", 52.0, 7.4, 1),
    EVProfile("vw_id3_58", "Volkswagen", "ID.3", "Pro (58.0 / 59.0 kWh)", 58.0, 11.0, 3),
    EVProfile("vw_id3_77", "Volkswagen", "ID.3", "Pro S / GTX (77.0 / 79.0 kWh)", 77.0, 11.0, 3),
    EVProfile("vw_id4_52", "Volkswagen", "ID.4 / ID.5", "Pure (52.0 kWh)", 52.0, 7.4, 1),
    EVProfile("vw_id4_77", "Volkswagen", "ID.4 / ID.5", "Pro / GTX (77.0 kWh)", 77.0, 11.0, 3),
    EVProfile("vw_id7_77", "Volkswagen", "ID.7", "Pro (77.0 kWh)", 77.0, 11.0, 3),
    EVProfile("vw_id7_86", "Volkswagen", "ID.7", "Pro S / GTX (86.0 kWh)", 86.0, 11.0, 3),
    EVProfile("vw_idbuzz_77", "Volkswagen", "ID. Buzz", "SWB / LWB (77.0 / 86.0 kWh)", 77.0, 11.0, 3),
    # Volvo
    EVProfile("volvo_ex30_49", "Volvo", "EX30", "Single Motor LFP (49.0 kWh)", 49.0, 11.0, 3),
    EVProfile("volvo_ex30_64", "Volvo", "EX30", "Extended Range / Twin (64.0 kWh)", 64.0, 11.0, 3),
    EVProfile("volvo_ex40_67", "Volvo", "EX40 / XC40 / C40", "Single Motor (67.0 kWh)", 67.0, 11.0, 3),
    EVProfile("volvo_ex40_79", "Volvo", "EX40 / XC40 / C40", "Extended Range / Twin (79.0 kWh)", 79.0, 11.0, 3),
)

EV_PROFILE_MAP: dict[str, EVProfile] = {p.profile_id: p for p in EV_PROFILES}


def get_ev_profile(profile_id: str | None) -> EVProfile:
    """Return EVProfile by ID, falling back safely to Custom EV."""
    if profile_id and str(profile_id) in EV_PROFILE_MAP:
        return EV_PROFILE_MAP[str(profile_id)]
    return EV_PROFILE_MAP[EV_PROFILE_CUSTOM]


def get_ev_profile_select_options() -> list[dict[str, str]]:
    """Return HA SelectSelector options list for Config Flow / Options Flow."""
    return [{"value": p.profile_id, "label": p.label} for p in EV_PROFILES]


def guess_ev_profile_id_from_name(name: str | None) -> str:
    """Best-effort match from a friendly vehicle name (e.g. 'Taycan', 'Model 3', 'Kia Soul')."""
    low = str(name or "").strip().lower()
    if not low:
        return EV_PROFILE_CUSTOM
    hints: tuple[tuple[tuple[str, ...], str], ...] = (
        (("taycan",), "porsche_taycan_j1_83"),
        (("macan",), "porsche_macan_95"),
        (("model 3", "model3", "m3"), "tesla_m3_rwd_57"),
        (("model y", "modely"), "tesla_my_lr_75"),
        (("model s", "model x"), "tesla_ms_mx_95"),
        (("mini", "cooper"), "mini_cooper_se_49"),
        (("soul",), "kia_soul_64"),
        (("niro",), "kia_niro_64"),
        (("ev3",), "kia_ev3_78"),
        (("ev6",), "kia_ev6_74"),
        (("ev9",), "kia_ev9_96"),
        (("ioniq 5", "ioniq5"), "hyundai_ioniq5_74"),
        (("ioniq 6", "ioniq6"), "hyundai_ioniq5_74"),
        (("kona",), "hyundai_kona_64"),
        (("mg4",), "mg_mg4_62"),
        (("id.3", "id3"), "vw_id3_58"),
        (("id.4", "id4", "id.5", "id5"), "vw_id4_77"),
        (("id.7", "id7"), "vw_id7_86"),
        (("enyaq",), "skoda_elroq_77"),
        (("elroq",), "skoda_elroq_77"),
        (("q4",), "audi_q4_40_45_77"),
        (("i4",), "bmw_i4_40_m50"),
        (("ix1", "ix2"), "bmw_ix1_64"),
        (("ex30",), "volvo_ex30_64"),
        (("ex40", "xc40", "c40"), "volvo_ex40_79"),
        (("polestar 2", "polestar2"), "polestar_2_lr_79"),
        (("leaf",), "nissan_leaf_39"),
        (("ariya",), "nissan_ariya_87"),
        (("zoe",), "renault_zoe_52"),
        (("renault 5", "r5"), "renault_5_52"),
        (("megane",), "renault_megane_60"),
        (("scenic",), "renault_scenic_87"),
        (("dolphin",), "byd_dolphin_60"),
        (("atto 3", "atto3"), "byd_atto3_60"),
        (("seal",), "byd_seal_82"),
        (("born",), "cupra_born_58"),
        (("mach-e", "mache"), "ford_mache_er_91"),
    )
    for tokens, pid in hints:
        if any(tok in low for tok in tokens):
            return pid
    return EV_PROFILE_CUSTOM
