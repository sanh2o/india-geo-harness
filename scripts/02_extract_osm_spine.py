#!/usr/bin/env python3
"""Single-pass OSM built-environment spine extractor for IndiaGeoHarness.

Uses osmium FileProcessor with C++ EmptyTagFilter + KeyFilter so untagged nodes
never enter Python, reading ~/hydrodata/raw/osm/india-261115.osm.pbf read-only
and writing reusable Parquet layers into ~/hydrodata/derived/osm_spine/.
"""
from __future__ import annotations

import json
import math
import time
from pathlib import Path

import osmium
import pandas as pd

OSM_PBF = Path("./data/hydrodata/raw/osm/india-261115.osm.pbf")
OUT_DIR = Path("./data/hydrodata/derived/osm_spine")


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2.0 * r * math.asin(min(1.0, math.sqrt(a)))


def way_stats(nodes) -> tuple[float, float, float, float, float, float, float] | None:
    pts = [(nd.lat, nd.lon) for nd in nodes if nd.location.valid()]
    if not pts:
        return None
    length = 0.0
    for i in range(len(pts) - 1):
        length += haversine_km(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1])
    mid = pts[len(pts) // 2]
    return mid[0], mid[1], length, pts[0][0], pts[0][1], pts[-1][0], pts[-1][1]


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    t0 = time.time()

    rail = []
    nh = []
    substations = []
    waterways = []
    quarries = []
    forests = []
    matched = 0

    fp = (
        osmium.FileProcessor(str(OSM_PBF))
        .with_locations("flex_mem")
        .with_filter(osmium.filter.EmptyTagFilter())
        .with_filter(
            osmium.filter.KeyFilter(
                "railway", "highway", "power", "waterway", "landuse", "boundary", "leisure", "natural"
            )
        )
    )

    for obj in fp:
        matched += 1
        t = obj.tags
        if obj.is_node():
            pwr = t.get("power")
            lu = t.get("landuse")
            ww = t.get("waterway")
            if pwr == "substation":
                substations.append({
                    "osm_id": f"n{obj.id}",
                    "name": t.get("name", ""),
                    "voltage": t.get("voltage", ""),
                    "lat": float(obj.location.lat),
                    "lon": float(obj.location.lon),
                })
            if lu == "quarry":
                quarries.append({
                    "osm_id": f"n{obj.id}",
                    "name": t.get("name", ""),
                    "resource": t.get("resource", ""),
                    "lat": float(obj.location.lat),
                    "lon": float(obj.location.lon),
                })
            if ww in ("dam", "weir"):
                waterways.append({
                    "osm_id": f"n{obj.id}",
                    "waterway": ww,
                    "name": t.get("name", ""),
                    "lat": float(obj.location.lat),
                    "lon": float(obj.location.lon),
                    "length_km": 0.0,
                })
        elif obj.is_way():
            rw = t.get("railway")
            hw = t.get("highway")
            pwr = t.get("power")
            ww = t.get("waterway")
            lu = t.get("landuse")
            bnd = t.get("boundary")
            nat = t.get("natural")
            leis = t.get("leisure")

            interested = (
                rw in ("rail", "narrow_gauge", "light_rail", "subway")
                or hw in ("motorway", "trunk")
                or pwr == "substation"
                or ww in ("river", "canal", "dam", "weir")
                or lu == "quarry"
                or bnd == "protected_area"
                or leis == "nature_reserve"
                or (nat == "wood" and "name" in t)
            )
            if not interested:
                continue

            st = way_stats(obj.nodes)
            if st is None:
                continue
            mlat, mlon, lkm, slat, slon, elat, elon = st

            if rw in ("rail", "narrow_gauge", "light_rail", "subway"):
                rail.append({
                    "osm_id": f"w{obj.id}",
                    "railway": rw,
                    "name": t.get("name", ""),
                    "gauge": t.get("gauge", ""),
                    "electrified": t.get("electrified", ""),
                    "lat": mlat,
                    "lon": mlon,
                    "start_lat": slat,
                    "start_lon": slon,
                    "end_lat": elat,
                    "end_lon": elon,
                    "length_km": round(lkm, 4),
                })
            if hw in ("motorway", "trunk"):
                nh.append({
                    "osm_id": f"w{obj.id}",
                    "highway": hw,
                    "ref": t.get("ref", ""),
                    "name": t.get("name", ""),
                    "lat": mlat,
                    "lon": mlon,
                    "length_km": round(lkm, 4),
                })
            if pwr == "substation":
                substations.append({
                    "osm_id": f"w{obj.id}",
                    "name": t.get("name", ""),
                    "voltage": t.get("voltage", ""),
                    "lat": mlat,
                    "lon": mlon,
                })
            if ww in ("river", "canal", "dam", "weir"):
                waterways.append({
                    "osm_id": f"w{obj.id}",
                    "waterway": ww,
                    "name": t.get("name", ""),
                    "lat": mlat,
                    "lon": mlon,
                    "length_km": round(lkm, 4),
                })
            if lu == "quarry":
                quarries.append({
                    "osm_id": f"w{obj.id}",
                    "name": t.get("name", ""),
                    "resource": t.get("resource", ""),
                    "lat": mlat,
                    "lon": mlon,
                })
            if bnd == "protected_area" or leis == "nature_reserve" or (nat == "wood" and "name" in t):
                kind = "protected_area" if bnd == "protected_area" else ("nature_reserve" if leis == "nature_reserve" else "named_wood")
                forests.append({
                    "osm_id": f"w{obj.id}",
                    "kind": kind,
                    "name": t.get("name", ""),
                    "lat": mlat,
                    "lon": mlon,
                })

    elapsed = time.time() - t0
    print(f"OSM pass complete in {elapsed:.1f}s: filtered_objects={matched:,}")

    layers = {
        "rail_corridors": rail,
        "nh_trunk_corridors": nh,
        "power_substations": substations,
        "waterways_major": waterways,
        "quarries": quarries,
        "protected_forests": forests,
    }
    summary = {
        "source_pbf": str(OSM_PBF),
        "pbf_bytes": OSM_PBF.stat().st_size,
        "extracted_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "extract_seconds": round(elapsed, 2),
        "filtered_objects": matched,
        "layers": {},
    }
    for name, rows in layers.items():
        df = pd.DataFrame(rows)
        out_p = OUT_DIR / f"{name}.parquet"
        df.to_parquet(out_p, index=False)
        info = {
            "count": int(len(df)),
            "parquet": str(out_p),
            "bytes": int(out_p.stat().st_size),
        }
        if "length_km" in df.columns and len(df):
            info["total_length_km"] = round(float(df["length_km"].sum()), 1)
        summary["layers"][name] = info
        print(f"  {name}: {info}")

    qdf = pd.DataFrame(quarries)
    summary["deccan_basalt_quarries"] = (
        int(len(qdf[(qdf["lat"].between(14.0, 23.0)) & (qdf["lon"].between(73.0, 80.0))])) if len(qdf) else 0
    )
    sdf = pd.DataFrame(substations)
    summary["mumbai_pune_substations"] = (
        int(len(sdf[(sdf["lat"].between(18.4, 19.6)) & (sdf["lon"].between(72.7, 74.2))])) if len(sdf) else 0
    )

    (OUT_DIR / "osm_spine_summary.json").write_text(json.dumps(summary, indent=2))
    print("Wrote osm_spine_summary.json")


if __name__ == "__main__":
    main()
