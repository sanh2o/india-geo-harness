"""CLI entry point for IndiaGeoHarness (`python3 -m geoharness ...`)."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .catchment import resolve_catchment
from .dem import fetch_glo30_bbox, sample_point, sample_transect
from .reverse_river import build_kutch_rajasthan_study
from .tenders import load_tender_pilot, validate_tender_pilot

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    p = argparse.ArgumentParser(prog="geoharness")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status", help="Show base layer & tile inventory")

    sp = sub.add_parser("sample", help="Sample elevation at lat lon")
    sp.add_argument("lat", type=float)
    sp.add_argument("lon", type=float)
    sp.add_argument("--res", default="auto", choices=["auto", "30m", "90m"])

    st = sub.add_parser("transect", help="Sample elevation profile & tunnel/pumping physics")
    st.add_argument("lat1", type=float)
    st.add_argument("lon1", type=float)
    st.add_argument("lat2", type=float)
    st.add_argument("lon2", type=float)
    st.add_argument("--pts", type=int, default=120)

    sf = sub.add_parser("fetch-dem", help="Fetch missing Copernicus GLO-30 30m tiles for bbox")
    sf.add_argument("min_lat", type=float)
    sf.add_argument("min_lon", type=float)
    sf.add_argument("max_lat", type=float)
    sf.add_argument("max_lon", type=float)

    sub.add_parser("catalog", help="Print unified project & base-layer catalog JSON")
    sub.add_parser("reverse-river", help="Print Kutch-Rajasthan Reverse River study summary")

    sc = sub.add_parser("catchment", help="Resolve official catchments & 'is NOT in' neighbors at lat lon")
    sc.add_argument("lat", type=float)
    sc.add_argument("lon", type=float)
    sc.add_argument("--radius-km", type=float, default=20.0)

    sub.add_parser("tenders", help="Validate and summarize Layer B tender pilot JSON")

    args = p.parse_args()
    if args.cmd == "status":
        glo90 = list(Path("./data/hydrodata/raw/dem_copernicus_glo90").glob("*.tif"))
        glo30 = list(Path("./data/hydrodata/raw/dem_copernicus_glo30").glob("*.tif"))
        osm_sum = Path("./data/hydrodata/derived/osm_spine/osm_spine_summary.json")
        out = {
            "glo90_tiles": len(glo90),
            "glo30_tiles": len(glo30),
            "osm_spine": json.loads(osm_sum.read_text())["layers"] if osm_sum.exists() else None,
            "symlinks_ok": all(p.exists() for p in (ROOT / "base").iterdir()),
        }
        print(json.dumps(out, indent=2))
    elif args.cmd == "sample":
        print(json.dumps(sample_point(args.lat, args.lon, res=args.res), indent=2))
    elif args.cmd == "transect":
        res = sample_transect(args.lat1, args.lon1, args.lat2, args.lon2, n_pts=args.pts)
        res_summary = {k: v for k, v in res.items() if k != "points"}
        print(json.dumps(res_summary, indent=2))
    elif args.cmd == "fetch-dem":
        print(json.dumps(fetch_glo30_bbox(args.min_lat, args.min_lon, args.max_lat, args.max_lon), indent=2))
    elif args.cmd == "catalog":
        cat_p = ROOT / "data" / "harness_catalog.json"
        print(cat_p.read_text() if cat_p.exists() else "{}")
    elif args.cmd == "reverse-river":
        rr_p = ROOT / "data" / "kutch_rajasthan_reverse_river.json"
        data = json.loads(rr_p.read_text()) if rr_p.exists() else build_kutch_rajasthan_study()
        summary = {
            "title": data["title"],
            "thermodynamics": data["desalination"]["thermodynamics"],
            "scenarios": {
                k: {
                    "sec_kwh_m3": v["sec_kwh_m3"],
                    "total_coastal_inr_m3": v["total_coastal_inr_m3"],
                    "pct_reduction_vs_baseline": v["pct_reduction_vs_baseline"],
                }
                for k, v in data["desalination"]["scenarios"].items()
            },
            "corridors": {
                k: {
                    "total_km": v["total_km"],
                    "max_elev_m": v["max_elev_m"],
                    "delivered_2040_inr_m3": v["delivered_by_scenario"]["breakthrough_2040"]["delivered_inr_m3"],
                    "delivered_2045_inr_m3": v["delivered_by_scenario"]["limit_80pct_2045"]["delivered_inr_m3"],
                }
                for k, v in data["corridors"].items()
            },
            "aggregate_2045": data["demand"]["aggregate_2045_kutch_rajasthan"],
        }
        print(json.dumps(summary, indent=2))
    elif args.cmd == "catchment":
        print(json.dumps(resolve_catchment(args.lat, args.lon, radius_km=args.radius_km), indent=2))
    elif args.cmd == "tenders":
        bundle = load_tender_pilot()
        issues = validate_tender_pilot(bundle)
        out = {
            "pilot_id": bundle.get("pilot_id"),
            "record_count": len(bundle.get("records", [])),
            "validation_ok": len(issues) == 0,
            "issues": issues,
        }
        print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
