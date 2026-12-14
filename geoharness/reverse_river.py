"""Kutch-Rajasthan Reverse River physics, desalination breakthroughs, corridor routing & economic model.

Non-destructive extension to IndiaGeoHarness using:
- Local Copernicus GLO-90/GLO-30 DEM tiles via geoharness.dem
- Extracted OSM Spine Parquets (main/base/osm_spine/*.parquet)
- Read-only district Climate & Census metrics from TeraIndia/main/themes/monsoon-water/results/
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .dem import haversine_km, sample_point

MAIN_DIR = Path(__file__).resolve().parents[1]
OSM_SPINE_DIR = MAIN_DIR / "base" / "osm_spine"
MONSOON_WATER_RESULTS = Path("./data/monsoon_water_results")


def _crf(wacc: float, life_yr: int) -> float:
    """Capital Recovery Factor for annualized infrastructure CAPEX."""
    if wacc <= 0.0:
        return 1.0 / max(1, life_yr)
    factor = (1.0 + wacc) ** life_yr
    return (wacc * factor) / (factor - 1.0)


def compute_thermo_min_sec(
    salinity_g_l: float = 39.0,
    recovery: float = 0.50,
    temp_c: float = 28.0,
) -> dict[str, Any]:
    """Compute thermodynamic minimum Specific Energy Consumption (kWh/m^3) for seawater desalination.

    Uses Van 't Hoff osmotic pressure calibrated to seawater ionic dissociation (i_eff = 1.855, M_NaCl = 58.44 g/mol):
    35 g/L at 25 C -> ~2.75 MPa osmotic pressure -> 1.06 kWh/m^3 at 50% recovery.
    39 g/L Gulf of Kutch at 28 C -> ~3.10 MPa -> 1.19 kWh/m^3 at 50% recovery.
    """
    if not (0.05 <= recovery <= 0.85):
        raise ValueError(f"recovery must be in [0.05, 0.85], got {recovery}")
    molar_mass = 58.44
    i_eff = 1.855
    r_gas = 8.31446
    temp_k = 273.15 + temp_c

    def _osmotic_mpa(sal: float, tk: float) -> float:
        molarity = sal / molar_mass  # mol/L = kmol/m^3
        return (i_eff * molarity * r_gas * tk) / 1000.0  # kPa -> MPa

    pi_mpa = _osmotic_mpa(salinity_g_l, temp_k)
    sec_thermo = (pi_mpa / recovery) * math.log(1.0 / (1.0 - recovery)) / 3.6
    # Practical engineered limit accounts for finite membrane flux, hydraulic friction, 88% pump/ERD, pretreatment
    sec_practical = sec_thermo * 1.38

    pi_ref = _osmotic_mpa(35.0, 298.15)
    sec_ref = (pi_ref / 0.50) * math.log(1.0 / 0.50) / 3.6

    return {
        "salinity_g_l": salinity_g_l,
        "recovery": recovery,
        "temp_c": temp_c,
        "osmotic_pressure_mpa": round(pi_mpa, 3),
        "thermo_min_kwh_m3": round(sec_thermo, 3),
        "practical_engineered_floor_kwh_m3": round(sec_practical, 3),
        "open_ocean_ref_35gl_kwh_m3": round(sec_ref, 3),
        "kutch_salinity_penalty_pct": round(100.0 * (sec_thermo - sec_ref) / sec_ref, 1),
    }


def model_desalination_scenarios(fx_inr_per_usd: float = 85.0) -> dict[str, Any]:
    """Model coastal SWRO/CCRO LCOW (INR/m^3) from 2026 baseline to an ~80%+ reduction 2045 regime."""
    thermo = compute_thermo_min_sec(salinity_g_l=39.0, recovery=0.50, temp_c=28.0)

    specs = [
        {
            "id": "baseline_2026",
            "label": "2026 Baseline (Grid SWRO)",
            "year": 2026,
            "sec_kwh_m3": 3.10,
            "energy_tariff_inr_kwh": 5.50,
            "capacity_factor": 0.90,
            "capex_usd_per_m3d": 1150.0,
            "wacc": 0.090,
            "life_yr": 25,
            "om_chem_usd_m3": 0.180,
            "brine_net_inr_m3": 1.50,
            "water_storage_hours": 4,
            "notes": "Conventional coastal SWRO on commercial grid tariff, 90% baseload, ocean brine outfall.",
        },
        {
            "id": "solar_flex_2032",
            "label": "2032 Solar-Flex Hybrid",
            "year": 2032,
            "sec_kwh_m3": 2.45,
            "energy_tariff_inr_kwh": 2.40,
            "capacity_factor": 0.72,
            "capex_usd_per_m3d": 780.0,
            "wacc": 0.075,
            "life_yr": 25,
            "om_chem_usd_m3": 0.110,
            "brine_net_inr_m3": -2.50,
            "water_storage_hours": 18,
            "notes": "Kutch captive solar+wind flex power + CCRO membranes + saltworks/Br2 brine credit.",
        },
        {
            "id": "breakthrough_2040",
            "label": "2040 Modular CCRO + ZLD Brine",
            "year": 2040,
            "sec_kwh_m3": 1.85,
            "energy_tariff_inr_kwh": 1.50,
            "capacity_factor": 0.62,
            "capex_usd_per_m3d": 450.0,
            "wacc": 0.065,
            "life_yr": 28,
            "om_chem_usd_m3": 0.060,
            "brine_net_inr_m3": -4.50,
            "water_storage_hours": 36,
            "notes": "High-permeability batch/CCRO + factory-modular skids + chlor-alkali/Mg(OH)2 brine valorization.",
        },
        {
            "id": "limit_80pct_2045",
            "label": "2045 Ultra-Low (~84% Reduction)",
            "year": 2045,
            "sec_kwh_m3": 1.65,
            "energy_tariff_inr_kwh": 1.15,
            "capacity_factor": 0.58,
            "capex_usd_per_m3d": 340.0,
            "wacc": 0.060,
            "life_yr": 30,
            "om_chem_usd_m3": 0.045,
            "brine_net_inr_m3": -5.50,
            "water_storage_hours": 48,
            "notes": "Near-practical thermodynamic floor + curtailed DC solar + full Kutch mineral brine mining.",
        },
    ]

    scenarios: dict[str, dict[str, Any]] = {}
    baseline_total = None
    for s in specs:
        crf = _crf(s["wacc"], s["life_yr"])
        capex_inr_m3 = (s["capex_usd_per_m3d"] * fx_inr_per_usd * crf) / (365.0 * s["capacity_factor"])
        energy_inr_m3 = s["sec_kwh_m3"] * s["energy_tariff_inr_kwh"]
        om_chem_inr_m3 = s["om_chem_usd_m3"] * fx_inr_per_usd
        brine_net_inr_m3 = s["brine_net_inr_m3"]
        gross_prod = capex_inr_m3 + energy_inr_m3 + om_chem_inr_m3
        total_net = gross_prod + brine_net_inr_m3
        if baseline_total is None:
            baseline_total = total_net
        pct_red = 100.0 * (baseline_total - total_net) / baseline_total
        scenarios[s["id"]] = {
            **s,
            "capex_inr_m3": round(capex_inr_m3, 2),
            "energy_inr_m3": round(energy_inr_m3, 2),
            "om_chem_inr_m3": round(om_chem_inr_m3, 2),
            "brine_net_inr_m3": round(brine_net_inr_m3, 2),
            "gross_coastal_inr_m3": round(gross_prod, 2),
            "total_coastal_inr_m3": round(total_net, 2),
            "total_coastal_usd_m3": round(total_net / fx_inr_per_usd, 3),
            "pct_reduction_vs_baseline": round(pct_red, 1),
            "ratio_to_thermo_floor": round(s["sec_kwh_m3"] / thermo["thermo_min_kwh_m3"], 2),
        }

    breakthrough_roadmap = [
        {
            "id": "batch_ccro_membranes",
            "title": "Batch / Closed-Circuit RO + Antifouling Membranes",
            "trl": "TRL 7-8 (scaling)",
            "bottleneck": "Kutch high turbidity/salinity (39 g/L) causes fouling & concentration polarization.",
            "physics_ceiling": "1.65-1.85 kWh/m^3 practical (vs 1.19 kWh/m^3 thermo min at 39 g/L)",
            "cost_lever_inr_m3": "-8 to -12 INR/m^3 (energy + chem/replacement)",
        },
        {
            "id": "solar_water_buffer",
            "title": "Direct-DC Daytime Solar + Water-as-Battery Buffering",
            "trl": "TRL 8-9 (deployment)",
            "bottleneck": "24x7 grid tariffs (5.5 INR/kWh) or 8-hr BESS add huge cost; variable RO hurts membranes.",
            "physics_ceiling": "1.15-1.50 INR/kWh captive Kutch PV; 24-48 hr terminal reservoirs replace BESS.",
            "cost_lever_inr_m3": "-12 to -15 INR/m^3 (tariff cut despite 58-72% CF)",
        },
        {
            "id": "modular_gigascale",
            "title": "Factory-Built Modular Desal Skids & Low-WACC Infra",
            "trl": "TRL 6-7 (industrialization)",
            "bottleneck": "Bespoke concrete civil plants take 4-5 yrs and $1,150/(m^3/d) CAPEX.",
            "physics_ceiling": "Standardized containerized 50-100 MLD trains cut CAPEX toward $340-450/(m^3/d).",
            "cost_lever_inr_m3": "-15 to -20 INR/m^3 (annualized CAPEX)",
        },
        {
            "id": "brine_valorization",
            "title": "Gulf of Kutch ZLD Brine Mining (Salt, Mg, Br2, Chlor-Alkali)",
            "trl": "TRL 6-8 (regional cluster)",
            "bottleneck": "Shallow Gulf of Kutch has limited tidal flushing for gigascale brine outfall.",
            "physics_ceiling": "Gujarat already supplies >80% of India salt; solar ponds + Mg(OH)2/NaOH/Cl2 turn waste to revenue.",
            "cost_lever_inr_m3": "-4 to -7 INR/m^3 net credit",
        },
        {
            "id": "row_large_bore_conveyance",
            "title": "Large-Bore (4-5 m) Buried Conduits in NH/Rail RoW",
            "trl": "TRL 9 (civil execution)",
            "bottleneck": "Open canals lose ~27,000 m^3/km/yr to 1.8 m/yr Thar PET; small pipes suffer 1/D^5 friction.",
            "physics_ceiling": "Pressurized 5 m trunk at 1.3 m/s loses <23 m head / 100 km (0.08 kWh/m^3/100 km).",
            "cost_lever_inr_m3": "Enables 200-400 km transport for +6 to +11 INR/m^3 all-in",
        },
        {
            "id": "closed_loop_reuse",
            "title": "75-85% Urban & Industrial Closed-Loop Recycling",
            "trl": "TRL 8-9 (NEWater/ZLD)",
            "bottleneck": "Single-pass water use requires 3x more coastal desal CAPEX and inland pumping.",
            "physics_ceiling": "Cuts net fresh coastal makeup to 35-45 LPCD domestic + 15-20% industrial makeup.",
            "cost_lever_inr_m3": "Divides effective system CAPEX per m^3 of economic output by 3x-4x",
        },
    ]

    return {
        "fx_inr_per_usd": fx_inr_per_usd,
        "thermodynamics": thermo,
        "scenarios": scenarios,
        "breakthrough_roadmap": breakthrough_roadmap,
    }


def _conveyance_unit_economics(
    length_km: float,
    static_lift_m: float,
    pipe_diam_m: float,
    flow_m3_s: float,
    energy_tariff_inr_kwh: float,
    tunnel_share: float = 0.08,
    pump_eff: float = 0.82,
    wacc: float = 0.07,
    life_yr: int = 40,
) -> dict[str, float]:
    """Compute Darcy-Weisbach pumping energy + buried RoW conduit CAPEX/OPEX per m^3 delivered."""
    area = math.pi * (pipe_diam_m / 2.0) ** 2
    vel = flow_m3_s / area
    f_dw = 0.014
    friction_head_m = f_dw * (length_km * 1000.0 / pipe_diam_m) * (vel ** 2) / (2.0 * 9.81)
    total_head_m = static_lift_m + friction_head_m
    pump_kwh_m3 = (9810.0 * total_head_m) / (3.6e6 * pump_eff)
    pump_opex_inr_m3 = pump_kwh_m3 * energy_tariff_inr_kwh

    # Buried cut-and-cover trunk scales roughly with D^1.35 around Rs 42 Cr/km at D=5m; TBM tunnel ~Rs 210 Cr/km
    diam_scale = (pipe_diam_m / 5.0) ** 1.35
    surface_cr_per_km = 42.0 * diam_scale
    tunnel_cr_per_km = 210.0 * diam_scale
    blended_cr_per_km = (1.0 - tunnel_share) * surface_cr_per_km + tunnel_share * tunnel_cr_per_km
    total_capex_inr = blended_cr_per_km * 1e7 * length_km

    annual_m3 = flow_m3_s * 86400.0 * 365.0 * 0.90  # 90% trunk utilization (water buffer / flood skim)
    annual_cost_inr = total_capex_inr * (_crf(wacc, life_yr) + 0.012)  # CRF + 1.2%/yr pipeline O&M
    pipe_capex_om_inr_m3 = annual_cost_inr / annual_m3

    return {
        "pipe_diam_m": pipe_diam_m,
        "flow_m3_s": flow_m3_s,
        "flow_mld": round(flow_m3_s * 86.4, 1),
        "velocity_m_s": round(vel, 2),
        "friction_head_m": round(friction_head_m, 1),
        "static_lift_m": round(static_lift_m, 1),
        "pump_kwh_m3": round(pump_kwh_m3, 3),
        "pump_opex_inr_m3": round(pump_opex_inr_m3, 2),
        "pipe_capex_om_inr_m3": round(pipe_capex_om_inr_m3, 2),
        "total_conveyance_inr_m3": round(pipe_capex_om_inr_m3 + pump_opex_inr_m3, 2),
        "capex_cr_inr": round(total_capex_inr / 1e7, 0),
    }


def _load_osm_layers() -> dict[str, pd.DataFrame]:
    names = [
        "rail_corridors",
        "nh_trunk_corridors",
        "power_substations",
        "waterways_major",
        "quarries",
        "protected_forests",
    ]
    out: dict[str, pd.DataFrame] = {}
    for n in names:
        p = OSM_SPINE_DIR / f"{n}.parquet"
        if p.exists():
            df = pd.read_parquet(p)
            # Pre-filter to Western India broad box for fast proximity sweeps
            out[n] = df[(df["lat"] >= 21.0) & (df["lat"] <= 28.0) & (df["lon"] >= 68.0) & (df["lon"] <= 75.0)].copy()
    return out


def _osm_near_polyline(osm_layers: dict[str, pd.DataFrame], pts: list[dict], radius_deg: float = 0.14) -> dict[str, int]:
    """Count unique OSM features within ~15 km (0.14 deg) of any sampled corridor point."""
    sample_pts = pts[:: max(1, len(pts) // 25)]
    p_lats = np.array([p["lat"] for p in sample_pts])[:, None]
    p_lons = np.array([p["lon"] for p in sample_pts])[:, None]
    counts: dict[str, int] = {}
    r2 = radius_deg ** 2
    for name, df in osm_layers.items():
        if df.empty:
            counts[name] = 0
            continue
        lats = df["lat"].to_numpy()[None, :]
        lons = df["lon"].to_numpy()[None, :]
        d2 = (lats - p_lats) ** 2 + (lons - p_lons) ** 2
        near = (d2 <= r2).any(axis=0)
        counts[name] = int(near.sum())
    return counts


def _load_district_climate(target_districts: list[str]) -> list[dict[str, Any]]:
    meta_p = MONSOON_WATER_RESULTS / "districts_meta.json"
    clim_p = MONSOON_WATER_RESULTS / "district_climate_metrics.json"
    if not meta_p.exists() or not clim_p.exists():
        return []
    meta = json.loads(meta_p.read_text())["districts"]
    clim = json.loads(clim_p.read_text())["districts"]
    clim_map = {c["censuscode"]: c for c in clim}
    wanted = {d.lower() for d in target_districts}
    rows = []
    for d in meta:
        if d["district"].lower() in wanted and d["state"] in ("Gujarat", "Rajasthan"):
            c = clim_map.get(d["censuscode"], {})
            rec = c.get("recent_1996_2025", {})
            rows.append({
                "censuscode": d["censuscode"],
                "district": d["district"],
                "state": d["state"],
                "pop_2011_m": round((d.get("population") or 0) / 1e6, 2),
                "pop_2026_est_m": round(((d.get("population") or 0) * 1.20) / 1e6, 2),
                "elev_mean_m": round(d.get("elev_mean_m") or 0.0, 1),
                "annual_rain_mm": round(rec.get("annual_mm") or 0.0, 1),
                "jjas_rain_mm": round(rec.get("jjas_mm") or 0.0, 1),
                "wet_days": round(rec.get("wet_days") or 0.0, 1),
                "pet_mm": round(rec.get("pet_mm") or 0.0, 1),
                "p_minus_pet_mm": round(rec.get("p_minus_pet_mm") or 0.0, 1),
                "rx1day_mm": round(rec.get("rx1day_mm") or 0.0, 1),
                "whiplash_index": round(c.get("whiplash_index") or 0.0, 3),
                "dual_significant_whiplash": bool(c.get("dual_significant_whiplash", False)),
            })
    return sorted(rows, key=lambda r: (r["state"], r["p_minus_pet_mm"]))


def model_kutch_rajasthan_corridors(desal_scenarios: dict[str, Any]) -> dict[str, Any]:
    """Sample Copernicus GLO-90 profiles, RoW OSM density, IMD climate & delivered water costs for 4 Kutch-RJ spines."""
    osm_layers = _load_osm_layers()
    scen_map = desal_scenarios["scenarios"]

    corridor_specs = [
        {
            "id": "kutch_khavda_anchor",
            "name": "Mundra -> Kandla -> Bhachau -> Khavda RE Park",
            "subtitle": "Coastal GW-scale Solar + Green Hydrogen Anchor (Gujarat)",
            "waypoints": [(22.83, 69.72), (23.03, 70.22), (23.29, 70.35), (23.84, 69.73)],
            "milestones": ["Mundra Desal", "Kandla Port", "Bhachau Hub", "Khavda 30 GW RE"],
            "design_diam_m": 4.0,
            "design_flow_m3_s": 16.0,
            "tunnel_share": 0.05,
            "districts": ["Kachchh"],
            "role": "Immediate first-wave industrial & Green H2 anchor beside 30 GW Khavda RE park + saltworks brine sink.",
        },
        {
            "id": "kutch_barmer_spine",
            "name": "Kandla -> Little Rann -> Sanchore -> Barmer -> Pachpadra",
            "subtitle": "Monotonic Low-Head Thar Industrial & Refinery Spine (GJ -> RJ)",
            "waypoints": [(23.03, 70.22), (23.60, 71.20), (24.75, 71.77), (25.75, 71.39), (25.92, 72.24)],
            "milestones": ["Kandla Intake", "Little Rann Edge", "Sanchore (Narmada Tail)", "Barmer Hub", "Pachpadra Refinery"],
            "design_diam_m": 5.0,
            "design_flow_m3_s": 25.0,
            "tunnel_share": 0.08,
            "districts": ["Kachchh", "Patan", "Banas Kantha", "Jalor", "Barmer"],
            "role": "Primary Gujarat-Rajasthan Reverse River: zero mountain crests, meets Narmada tail at Sanchore, frees canal water for farming.",
        },
        {
            "id": "sanchore_jodhpur_extension",
            "name": "Kandla -> Sanchore -> Jalore -> Pali -> Jodhpur",
            "subtitle": "Outer 500 km Thar Urban & ZLD Textile Belt Extension (GJ -> RJ)",
            "waypoints": [(23.03, 70.22), (23.60, 71.20), (24.75, 71.77), (25.35, 72.62), (25.77, 73.32), (26.24, 73.02)],
            "milestones": ["Kandla", "Little Rann", "Sanchore", "Jalore", "Pali Textiles", "Jodhpur Metro"],
            "design_diam_m": 5.0,
            "design_flow_m3_s": 25.0,
            "tunnel_share": 0.10,
            "districts": ["Kachchh", "Jalor", "Sirohi", "Pali", "Jodhpur"],
            "role": "Tests outer ~500 km economic limit serving Pali/Jodhpur/Balotra industrial clusters & metro buffer.",
        },
        {
            "id": "saurashtra_dholera_intertie",
            "name": "Jamnagar -> Morbi -> Surendranagar -> Dholera SIR",
            "subtitle": "Saurashtra Ceramics to Semiconductor/EV Greenfield Mesh (GJ)",
            "waypoints": [(22.47, 70.05), (22.82, 70.83), (22.73, 71.64), (22.25, 72.19)],
            "milestones": ["Jamnagar Desal", "Morbi Ceramics", "Surendranagar", "Dholera SIR"],
            "design_diam_m": 4.0,
            "design_flow_m3_s": 16.0,
            "tunnel_share": 0.08,
            "districts": ["Jamnagar", "Surendranagar", "Ahmadabad"],
            "role": "Connects existing Jamnagar desal base to Morbi gas/ceramic cluster and Dholera semiconductor/EV city.",
        },
    ]

    corridors_out: dict[str, Any] = {}
    all_target_districts: set[str] = set()

    for spec in corridor_specs:
        all_target_districts.update(spec["districts"])
        wps = spec["waypoints"]
        n_per_seg = 36
        pts: list[dict[str, Any]] = []
        cum_km = 0.0
        milestone_pts = []
        sources_used: set[str] = set()

        for seg_idx in range(len(wps) - 1):
            la1, lo1 = wps[seg_idx]
            la2, lo2 = wps[seg_idx + 1]
            seg_km = haversine_km(la1, lo1, la2, lo2)
            if seg_idx == 0:
                s0 = sample_point(la1, lo1, res="90m")
                milestone_pts.append({"name": spec["milestones"][0], "dist_km": 0.0, "elev_m": round(s0["elev_m"] or 0.0, 1)})
            for j in range(n_per_seg):
                if seg_idx > 0 and j == 0:
                    continue
                f = j / (n_per_seg - 1)
                la = la1 + f * (la2 - la1)
                lo = lo1 + f * (lo2 - lo1)
                s = sample_point(la, lo, res="auto")
                if s["source"] != "missing":
                    sources_used.add(s["source"])
                pts.append({
                    "dist_km": round(cum_km + f * seg_km, 2),
                    "lat": round(la, 4),
                    "lon": round(lo, 4),
                    "elev_m": round(s["elev_m"] if s["elev_m"] is not None else 0.0, 1),
                })
            cum_km += seg_km
            s_end = sample_point(la2, lo2, res="auto")
            milestone_pts.append({
                "name": spec["milestones"][seg_idx + 1],
                "dist_km": round(cum_km, 1),
                "elev_m": round(s_end["elev_m"] or 0.0, 1),
            })

        elevs = [p["elev_m"] for p in pts]
        start_elev = elevs[0]
        end_elev = elevs[-1]
        max_elev = max(elevs)
        static_lift = max(0.0, max_elev - start_elev)

        # Pipe diameter sweep showing 1/D^5 friction sensitivity
        sweep_cases = [
            (2.0, 5.0),
            (3.0, 10.0),
            (4.0, 16.0),
            (5.0, 25.0),
        ]
        diam_sweep = [
            _conveyance_unit_economics(
                length_km=cum_km,
                static_lift_m=static_lift,
                pipe_diam_m=d_m,
                flow_m3_s=q_s,
                energy_tariff_inr_kwh=scen_map["breakthrough_2040"]["energy_tariff_inr_kwh"],
                tunnel_share=spec["tunnel_share"],
            )
            for d_m, q_s in sweep_cases
        ]

        # Delivered cost along scenario curves at terminus
        delivered_by_scenario = {}
        for sid, sdata in scen_map.items():
            conv = _conveyance_unit_economics(
                length_km=cum_km,
                static_lift_m=static_lift,
                pipe_diam_m=spec["design_diam_m"],
                flow_m3_s=spec["design_flow_m3_s"],
                energy_tariff_inr_kwh=sdata["energy_tariff_inr_kwh"],
                tunnel_share=spec["tunnel_share"],
            )
            delivered_total = sdata["total_coastal_inr_m3"] + conv["total_conveyance_inr_m3"]
            delivered_by_scenario[sid] = {
                "coastal_desal_inr_m3": sdata["total_coastal_inr_m3"],
                "pipe_capex_om_inr_m3": conv["pipe_capex_om_inr_m3"],
                "pump_opex_inr_m3": conv["pump_opex_inr_m3"],
                "pump_kwh_m3": conv["pump_kwh_m3"],
                "total_system_kwh_m3": round(sdata["sec_kwh_m3"] + conv["pump_kwh_m3"], 2),
                "delivered_inr_m3": round(delivered_total, 2),
                "delivered_usd_m3": round(delivered_total / desal_scenarios["fx_inr_per_usd"], 3),
            }

        # Distance checkpoints (50, 100, 150, 200, 300, 400, end) for interactive plot
        checkpoints = []
        targets_km = [d for d in [50, 100, 150, 200, 300, 400] if d < cum_km - 15] + [round(cum_km, 1)]
        for tkm in targets_km:
            sub_elevs = [p["elev_m"] for p in pts if p["dist_km"] <= tkm] or [start_elev]
            sub_lift = max(0.0, max(sub_elevs) - start_elev)
            row = {"dist_km": tkm, "max_elev_m": round(max(sub_elevs), 1)}
            for sid, sdata in scen_map.items():
                conv_cp = _conveyance_unit_economics(
                    length_km=max(1.0, tkm),
                    static_lift_m=sub_lift,
                    pipe_diam_m=spec["design_diam_m"],
                    flow_m3_s=spec["design_flow_m3_s"],
                    energy_tariff_inr_kwh=sdata["energy_tariff_inr_kwh"],
                    tunnel_share=spec["tunnel_share"],
                )
                row[sid] = round(sdata["total_coastal_inr_m3"] + conv_cp["total_conveyance_inr_m3"], 2)
            checkpoints.append(row)

        osm_counts = _osm_near_polyline(osm_layers, pts)

        # Open-canal evaporation comparison (15 m equivalent open channel width, 1.80 m/yr net pan PET)
        canal_evap_m3_per_km_yr = 15.0 * 1.80 * 1000.0  # 27,000 m^3/km/yr
        canal_evap_total_mcm_yr = round((canal_evap_m3_per_km_yr * cum_km) / 1e6, 2)
        annual_trunk_mcm = round(spec["design_flow_m3_s"] * 86400 * 365 * 0.90 / 1e6, 1)

        corridors_out[spec["id"]] = {
            "id": spec["id"],
            "name": spec["name"],
            "subtitle": spec["subtitle"],
            "role": spec["role"],
            "total_km": round(cum_km, 1),
            "sources": sorted(sources_used),
            "start_elev_m": round(start_elev, 1),
            "end_elev_m": round(end_elev, 1),
            "max_elev_m": round(max_elev, 1),
            "static_lift_m": round(static_lift, 1),
            "design_diam_m": spec["design_diam_m"],
            "design_flow_m3_s": spec["design_flow_m3_s"],
            "design_flow_mld": round(spec["design_flow_m3_s"] * 86.4, 1),
            "tunnel_share": spec["tunnel_share"],
            "milestones": milestone_pts,
            "diameter_sweep": diam_sweep,
            "delivered_by_scenario": delivered_by_scenario,
            "distance_checkpoints": checkpoints,
            "osm_proximity_15km": osm_counts,
            "open_canal_evap_mcm_yr": canal_evap_total_mcm_yr,
            "open_canal_evap_pct_of_flow": round(100.0 * canal_evap_total_mcm_yr / max(1.0, annual_trunk_mcm), 2),
            "points": pts,
        }

    # Include extra Rajasthan hub districts for full regional drought context
    all_target_districts.update(["Jaisalmer", "Mahesana", "Gandhinagar"])
    district_climate = _load_district_climate(sorted(all_target_districts))

    return {
        "corridors": corridors_out,
        "district_climate": district_climate,
    }


def model_industries_and_cities(
    desal_scenarios: dict[str, Any],
    corridors_bundle: dict[str, Any],
) -> dict[str, Any]:
    """Model industry water-cost share, urban archetypes & 2045 Kutch-Rajasthan corridor aggregate."""
    corridors = corridors_bundle["corridors"]
    # Three benchmark delivery price points across scenarios
    price_nodes = {
        "kutch_100km": {
            "label": "Kutch / Khavda Hub (~100 km)",
            "rates": {
                sid: next(c[sid] for c in corridors["kutch_khavda_anchor"]["distance_checkpoints"] if c["dist_km"] >= 95)
                for sid in desal_scenarios["scenarios"]
            },
        },
        "barmer_460km": {
            "label": "Sanchore -> Barmer / Pachpadra (~460 km)",
            "rates": {
                sid: corridors["kutch_barmer_spine"]["delivered_by_scenario"][sid]["delivered_inr_m3"]
                for sid in desal_scenarios["scenarios"]
            },
        },
        "jodhpur_495km": {
            "label": "Pali -> Jodhpur Belt (~495 km)",
            "rates": {
                sid: corridors["sanchore_jodhpur_extension"]["delivered_by_scenario"][sid]["delivered_inr_m3"]
                for sid in desal_scenarios["scenarios"]
            },
        },
    }

    industries_spec = [
        {
            "id": "semiconductor_battery",
            "name": "Semiconductor Fabs, Solar Wafers & Battery Gigafactories",
            "unit": "per 1 wafer / equiv. $1,000 output",
            "gross_m3_per_unit": 10.0,
            "recycle_rate": 0.78,
            "product_value_inr_per_unit": 85000.0,
            "typical_plant_net_mld": 25.0,
            "target_nodes": "Dholera SIR, Sanand, Mundra/Khavda",
            "synergy": "High-purity RO permeate is already ultrapure-grade feed; lowest UPW polishing cost.",
        },
        {
            "id": "ai_datacenter",
            "name": "Hyperscale AI / Compute Data Centers (Closed-Loop Liquid)",
            "unit": "per MWh compute load",
            "gross_m3_per_unit": 1.20,
            "recycle_rate": 0.75,
            "product_value_inr_per_unit": 18000.0,
            "typical_plant_net_mld": 8.0,
            "target_nodes": "Khavda RE Zone, Barmer, Jodhpur",
            "synergy": "Co-located with GW-scale Kutch/Thar solar + closed-loop adiabatic chillers.",
        },
        {
            "id": "green_hydrogen",
            "name": "Green Hydrogen & Green Ammonia (Electrolysis + Cooling)",
            "unit": "per tonne H2",
            "gross_m3_per_unit": 22.0,
            "recycle_rate": 0.35,
            "product_value_inr_per_unit": 220000.0,
            "typical_plant_net_mld": 35.0,
            "target_nodes": "Kandla, Mundra, Khavda, Barmer",
            "synergy": "Stoichiometric feed is 9 t water/t H2; even at Rs 80/m^3 water is <0.6% of H2 cost.",
        },
        {
            "id": "refining_brine_chem",
            "name": "Refining, Petrochemicals & Brine Chlor-Alkali / Mg(OH)2",
            "unit": "per tonne refined/chem output",
            "gross_m3_per_unit": 2.8,
            "recycle_rate": 0.70,
            "product_value_inr_per_unit": 62000.0,
            "typical_plant_net_mld": 90.0,
            "target_nodes": "Pachpadra (Barmer), Jamnagar, Kandla/Mundra",
            "synergy": "Consumes desalinated freshwater inland AND turns coastal reject brine into NaOH/Cl2/Mg.",
        },
        {
            "id": "ceramics_green_steel",
            "name": "Ceramics, Float Glass & H2-DRI Green Steel",
            "unit": "per tonne product",
            "gross_m3_per_unit": 3.2,
            "recycle_rate": 0.75,
            "product_value_inr_per_unit": 45000.0,
            "typical_plant_net_mld": 18.0,
            "target_nodes": "Morbi, Kutch, Barmer",
            "synergy": "Replaces depleted Saurashtra/Thar groundwater in Morbi & green-iron clusters.",
        },
        {
            "id": "zld_textiles",
            "name": "ZLD Textile & Dyeing Parks (Balotra / Pali / Jodhpur)",
            "unit": "per tonne finished fabric",
            "gross_m3_per_unit": 65.0,
            "recycle_rate": 0.85,
            "product_value_inr_per_unit": 280000.0,
            "typical_plant_net_mld": 30.0,
            "target_nodes": "Balotra (Barmer), Pali, Jodhpur",
            "synergy": "Eliminates Luni basin industrial effluent conflict via 85% ZLD closed-loop + reliable makeup.",
        },
        {
            "id": "cea_hydroponics",
            "name": "Controlled-Environment Hydroponic / Shade-Net Horticulture",
            "unit": "per tonne high-value produce",
            "gross_m3_per_unit": 28.0,
            "recycle_rate": 0.55,
            "product_value_inr_per_unit": 75000.0,
            "typical_plant_net_mld": 12.0,
            "target_nodes": "Sanchore, Barmer, Kutch Agro-Parks",
            "synergy": "90% lower evapotranspiration than open-field Thar farming; works under 2040-2045 delivered rates.",
        },
        {
            "id": "open_field_staples",
            "name": "Open-Field Staple Crops (Wheat / Cotton / Sugarcane) [Control]",
            "unit": "per tonne grain/crop",
            "gross_m3_per_unit": 1400.0,
            "recycle_rate": 0.0,
            "product_value_inr_per_unit": 24000.0,
            "typical_plant_net_mld": 200.0,
            "target_nodes": "Negative control (must use monsoon/Narmada/treated return flows)",
            "synergy": "Direct desal fails physics; instead, shifting cities/industry onto desal frees Narmada & urban reuse water for farms.",
        },
    ]

    industries = []
    for ind in industries_spec:
        net_m3 = ind["gross_m3_per_unit"] * (1.0 - ind["recycle_rate"])
        val_density = ind["product_value_inr_per_unit"] / net_m3
        cost_share = {}
        for node_id, node_info in price_nodes.items():
            cost_share[node_id] = {
                sid: round(100.0 * (net_m3 * rate) / ind["product_value_inr_per_unit"], 3)
                for sid, rate in node_info["rates"].items()
            }
        industries.append({
            **ind,
            "net_m3_per_unit": round(net_m3, 2),
            "value_density_inr_per_net_m3": round(val_density, 0),
            "max_affordable_inr_m3_at_2pct": round(0.02 * val_density, 1),
            "water_cost_pct_of_value": cost_share,
            "viable_barmer_2040": cost_share["barmer_460km"]["breakthrough_2040"] <= 2.5,
        })

    # Urban archetypes
    barmer_rates = price_nodes["barmer_460km"]["rates"]
    kutch_rates = price_nodes["kutch_100km"]["rates"]
    jodhpur_rates = price_nodes["jodhpur_495km"]["rates"]

    urban_defs = [
        {
            "id": "greenfield_industrial_city",
            "name": "Greenfield Solar-Industrial City (Khavda / Dholera / Pachpadra)",
            "pop_target_m": 1.5,
            "gross_lpcd": 135.0,
            "reuse_pct": 0.72,
            "rates_source": kutch_rates,
            "location_note": "Dual potable/recycled piping built from Day 1; ~100 km from coast.",
        },
        {
            "id": "spine_quasi_urban_hub",
            "name": "Spine Quasi-Urban Logistics & Agro-Tech Hub (Sanchore / Barmer)",
            "pop_target_m": 1.0,
            "gross_lpcd": 125.0,
            "reuse_pct": 0.65,
            "rates_source": barmer_rates,
            "location_note": "New town anchored at Sanchore Narmada intertie & Barmer refinery/MAR storage.",
        },
        {
            "id": "desert_metro_retrofit",
            "name": "Existing Arid Metro Buffer (Jodhpur / Pali / Bhuj-Gandhidham)",
            "pop_target_m": 3.0,
            "gross_lpcd": 140.0,
            "reuse_pct": 0.55,
            "rates_source": jodhpur_rates,
            "location_note": "Decouples metro peaks from depleted groundwater & erratic monsoon reservoirs.",
        },
    ]

    urban_archetypes = []
    hh_size = 4.5
    for u in urban_defs:
        net_lpcd = u["gross_lpcd"] * (1.0 - u["reuse_pct"])
        net_mld_per_1m = net_lpcd  # 1 LPCD * 1e6 = 1 MLD!
        # Remaining ~25% of gross after evaporation/losses is recoverable as treated return flow for peri-urban agri
        agri_return_mld_per_1m = round(u["gross_lpcd"] * max(0.0, 0.85 - u["reuse_pct"]), 1)
        hh_m3_month = (u["gross_lpcd"] * hh_size * 30.0) / 1000.0
        net_hh_m3_month = (net_lpcd * hh_size * 30.0) / 1000.0
        monthly_bill = {
            sid: round(net_hh_m3_month * rate, 0)
            for sid, rate in u["rates_source"].items()
        }
        urban_archetypes.append({
            "id": u["id"],
            "name": u["name"],
            "pop_target_m": u["pop_target_m"],
            "gross_lpcd": u["gross_lpcd"],
            "reuse_pct": round(u["reuse_pct"] * 100.0, 0),
            "net_desal_makeup_lpcd": round(net_lpcd, 1),
            "net_mld_per_1m_pop": round(net_mld_per_1m, 1),
            "peri_urban_agri_return_mld_per_1m": agri_return_mld_per_1m,
            "hh_gross_m3_month": round(hh_m3_month, 1),
            "hh_net_makeup_m3_month": round(net_hh_m3_month, 1),
            "hh_monthly_makeup_bill_inr": monthly_bill,
            "location_note": u["location_note"],
        })

    # 2045 Regional Aggregate Buildout: 20M urban/quasi-urban residents + industrial clusters across Kutch-Saurashtra-West RJ
    pop_2045_m = 20.0
    avg_net_lpcd = 45.0
    urban_net_mld = pop_2045_m * avg_net_lpcd  # 900 MLD
    industrial_net_mld = 1600.0  # ~40 GW H2/ammonia, Pachpadra/Jamnagar, Dholera fabs, Morbi, Pali/Balotra ZLD, DCs
    total_net_mld = urban_net_mld + industrial_net_mld  # 2,500 MLD
    total_m3_s = total_net_mld / 86.4  # ~28.9 m^3/s
    total_bcm_yr = (total_net_mld * 365.0) / 1e6  # ~0.91 BCM/yr
    # Average system SEC ~1.85 desal + 0.80 pumping = 2.65 kWh/m^3 at 2040 tech
    avg_sys_kwh_m3 = 2.65
    annual_twh = total_bcm_yr * 1e9 * avg_sys_kwh_m3 / 1e9
    solar_gw_needed = annual_twh / 1.95  # Kutch/Thar ~1,950 kWh/kWp/yr yield

    aggregate_2045 = {
        "urban_pop_supported_m": pop_2045_m,
        "urban_net_makeup_mld": urban_net_mld,
        "industrial_net_makeup_mld": industrial_net_mld,
        "total_net_mld": total_net_mld,
        "total_flow_m3_s": round(total_m3_s, 1),
        "total_bcm_yr": round(total_bcm_yr, 2),
        "equivalent_5m_trunks_at_25m3s": round(total_m3_s / 25.0, 2),
        "annual_energy_twh": round(annual_twh, 2),
        "dedicated_solar_gw_needed": round(solar_gw_needed, 2),
        "share_of_khavda_30gw_park_pct": round(100.0 * solar_gw_needed / 30.0, 1),
    }

    return {
        "delivery_price_nodes": price_nodes,
        "industries": industries,
        "urban_archetypes": urban_archetypes,
        "aggregate_2045_kutch_rajasthan": aggregate_2045,
    }


def build_kutch_rajasthan_study() -> dict[str, Any]:
    """Build complete Kutch-Rajasthan Reverse River engineering & economic study payload."""
    desal = model_desalination_scenarios(fx_inr_per_usd=85.0)
    corridors = model_kutch_rajasthan_corridors(desal)
    demand = model_industries_and_cities(desal, corridors)
    return {
        "title": "Kutch-Rajasthan Reverse River & Desalination Physics Study",
        "desalination": desal,
        "corridors": corridors["corridors"],
        "district_climate": corridors["district_climate"],
        "demand": demand,
    }
