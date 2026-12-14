"""Unit tests for the Kutch-Rajasthan Reverse River & Desalination Physics Study."""
from __future__ import annotations

import json
import sys
from pathlib import Path

MAIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(MAIN))

from geoharness.reverse_river import (
    compute_thermo_min_sec,
    model_desalination_scenarios,
    model_industries_and_cities,
    model_kutch_rajasthan_corridors,
)


def test_thermodynamic_floor_and_kutch_penalty():
    ocean = compute_thermo_min_sec(salinity_g_l=35.0, recovery=0.50, temp_c=25.0)
    kutch = compute_thermo_min_sec(salinity_g_l=39.0, recovery=0.50, temp_c=28.0)

    assert 1.02 <= ocean["thermo_min_kwh_m3"] <= 1.12
    assert kutch["thermo_min_kwh_m3"] > ocean["thermo_min_kwh_m3"]
    assert 1.15 <= kutch["thermo_min_kwh_m3"] <= 1.25
    assert kutch["kutch_salinity_penalty_pct"] >= 10.0
    assert kutch["practical_engineered_floor_kwh_m3"] > kutch["thermo_min_kwh_m3"]


def test_desalination_scenarios_physics_and_80pct_target():
    desal = model_desalination_scenarios(fx_inr_per_usd=85.0)
    thermo_min = desal["thermodynamics"]["thermo_min_kwh_m3"]
    sc = desal["scenarios"]
    order = ["baseline_2026", "solar_flex_2032", "breakthrough_2040", "limit_80pct_2045"]

    prev_cost = float("inf")
    for sid in order:
        row = sc[sid]
        # Never violate second-law thermodynamic minimum
        assert row["sec_kwh_m3"] > thermo_min
        assert row["ratio_to_thermo_floor"] > 1.0
        # Strict monotonic cost reduction across scenarios
        assert row["total_coastal_inr_m3"] < prev_cost
        prev_cost = row["total_coastal_inr_m3"]

    assert sc["limit_80pct_2045"]["pct_reduction_vs_baseline"] >= 80.0
    assert len(desal["breakthrough_roadmap"]) == 6


def test_kutch_rajasthan_corridors_dem_osm_climate():
    desal = model_desalination_scenarios()
    bundle = model_kutch_rajasthan_corridors(desal)
    corridors = bundle["corridors"]

    assert set(corridors.keys()) == {
        "kutch_khavda_anchor",
        "kutch_barmer_spine",
        "sanchore_jodhpur_extension",
        "saurashtra_dholera_intertie",
    }

    barmer = corridors["kutch_barmer_spine"]
    assert 400.0 <= barmer["total_km"] <= 520.0
    assert barmer["max_elev_m"] <= 260.0
    assert barmer["delivered_by_scenario"]["breakthrough_2040"]["pump_kwh_m3"] < 1.3
    assert barmer["open_canal_evap_mcm_yr"] > 8.0

    # Verify 1/D^5 friction drop between 2 m pipe and 5 m trunk
    sweep = {row["pipe_diam_m"]: row for row in barmer["diameter_sweep"]}
    assert sweep[5.0]["friction_head_m"] < sweep[2.0]["friction_head_m"]

    # Real OSM proximity counts & IMD climate metrics
    assert barmer["osm_proximity_15km"]["rail_corridors"] > 50
    assert barmer["osm_proximity_15km"]["nh_trunk_corridors"] > 50
    assert barmer["osm_proximity_15km"]["power_substations"] > 10

    clim = {d["district"]: d for d in bundle["district_climate"]}
    assert "Barmer" in clim and "Kachchh" in clim
    assert clim["Barmer"]["pet_mm"] > 1500.0
    assert clim["Barmer"]["p_minus_pet_mm"] < -1000.0


def test_industries_and_urban_viability():
    desal = model_desalination_scenarios()
    bundle = model_kutch_rajasthan_corridors(desal)
    demand = model_industries_and_cities(desal, bundle)

    inds = {i["id"]: i for i in demand["industries"]}
    for high_val in ["semiconductor_battery", "ai_datacenter", "green_hydrogen", "refining_brine_chem"]:
        assert inds[high_val]["water_cost_pct_of_value"]["barmer_460km"]["breakthrough_2040"] < 1.0
        assert inds[high_val]["viable_barmer_2040"] is True

    # Open-field staple agriculture negative control remains unviable on direct desal
    assert inds["open_field_staples"]["water_cost_pct_of_value"]["barmer_460km"]["limit_80pct_2045"] > 100.0
    assert inds["open_field_staples"]["viable_barmer_2040"] is False

    agg = demand["aggregate_2045_kutch_rajasthan"]
    assert agg["urban_pop_supported_m"] == 20.0
    assert 0.5 <= agg["total_bcm_yr"] <= 1.5
    assert 0.5 <= agg["dedicated_solar_gw_needed"] <= 5.0


def test_generated_json_artifacts_synced():
    p_data = MAIN / "data" / "kutch_rajasthan_reverse_river.json"
    p_web = MAIN / "web" / "data" / "kutch_rajasthan_reverse_river.json"
    assert p_data.exists() and p_web.exists()
    d1 = json.loads(p_data.read_text())
    d2 = json.loads(p_web.read_text())
    assert d1["desalination"]["scenarios"]["limit_80pct_2045"]["pct_reduction_vs_baseline"] >= 80.0
    assert d1["corridors"]["kutch_barmer_spine"]["total_km"] == d2["corridors"]["kutch_barmer_spine"]["total_km"]


def test_dedicated_dashboard_assets_present():
    rr_web = MAIN / "web" / "reverse-river"
    for fname in ["index.html", "styles.css", "dashboard.js"]:
        p = rr_web / fname
        assert p.exists() and p.stat().st_size > 500, f"Missing or empty {p}"

    for rel in [
        "vendor/d3.v7.min.js",
        "vendor/india_states.json",
        "data/india_dem_4km.json",
        "data/kutch_rajasthan_reverse_river.json",
    ]:
        assert (MAIN / "web" / rel).exists(), f"Missing referenced web asset: {rel}"

