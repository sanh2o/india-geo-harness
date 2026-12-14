#!/usr/bin/env python3
"""Build Kutch-Rajasthan Reverse River desalination, corridor & industry/urban JSON datasets."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from geoharness.reverse_river import build_kutch_rajasthan_study


def main() -> None:
    study = build_kutch_rajasthan_study()
    payload = json.dumps(study, indent=2)

    out_data = ROOT / "data" / "kutch_rajasthan_reverse_river.json"
    out_web = ROOT / "web" / "data" / "kutch_rajasthan_reverse_river.json"
    out_data.parent.mkdir(parents=True, exist_ok=True)
    out_web.parent.mkdir(parents=True, exist_ok=True)
    out_data.write_text(payload)
    out_web.write_text(payload)

    thermo = study["desalination"]["thermodynamics"]
    print(f"Thermodynamic min SEC (Kutch {thermo['salinity_g_l']} g/L @ {thermo['temp_c']}C): {thermo['thermo_min_kwh_m3']} kWh/m^3 "
          f"(practical floor {thermo['practical_engineered_floor_kwh_m3']} kWh/m^3)")
    print("\nDesalination Coastal LCOW Scenarios:")
    for sid, sc in study["desalination"]["scenarios"].items():
        print(f"  {sid:<20} | SEC={sc['sec_kwh_m3']:.2f} kWh | Tariff={sc['energy_tariff_inr_kwh']:.2f} | "
              f"CAPEX={sc['capex_inr_m3']:5.1f} + E={sc['energy_inr_m3']:5.1f} + OM={sc['om_chem_inr_m3']:4.1f} + Brine={sc['brine_net_inr_m3']:+5.1f} "
              f"= {sc['total_coastal_inr_m3']:5.1f} INR/m^3 (-{sc['pct_reduction_vs_baseline']}%)")

    print("\nKutch-Rajasthan Corridors (Copernicus GLO-90 + OSM Spine):")
    for cid, co in study["corridors"].items():
        d26 = co["delivered_by_scenario"]["baseline_2026"]["delivered_inr_m3"]
        d40 = co["delivered_by_scenario"]["breakthrough_2040"]["delivered_inr_m3"]
        d45 = co["delivered_by_scenario"]["limit_80pct_2045"]["delivered_inr_m3"]
        pk = co["delivered_by_scenario"]["breakthrough_2040"]["pump_kwh_m3"]
        print(f"  {cid:<28} | {co['total_km']:5.1f} km | Max={co['max_elev_m']:5.1f} m | Pump={pk:.3f} kWh/m^3 | "
              f"Delivered 2026={d26:5.1f} -> 2040={d40:5.1f} -> 2045={d45:5.1f} INR/m^3")

    agg = study["demand"]["aggregate_2045_kutch_rajasthan"]
    print(f"\n2045 Aggregate: {agg['urban_pop_supported_m']}M urban + {agg['industrial_net_makeup_mld']} MLD ind = "
          f"{agg['total_net_mld']} MLD ({agg['total_flow_m3_s']} m^3/s, {agg['total_bcm_yr']} BCM/yr) | "
          f"{agg['dedicated_solar_gw_needed']} GW solar ({agg['share_of_khavda_30gw_park_pct']}% of Khavda)")
    print(f"Wrote {out_data} and {out_web}")


if __name__ == "__main__":
    main()
