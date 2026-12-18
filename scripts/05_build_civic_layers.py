#!/usr/bin/env python3
"""Build static browser-ready Civic Layers (A: Catchment, B: Tender Pilot, C: Video Corridors).

Reads strictly read-only DataMeet maps, OSM India Spine Parquets, and MargaGrid hubs via
`geoharness.catchment` and emits compact, GitHub Pages-ready JSON bundles into both
`main/data/` and `main/web/data/`:
  - civic_catchment_index.json
  - corridor_videos.json
  - tender_pilot.json
"""
from __future__ import annotations

import json
import math
import sys
import time
import urllib.parse
from pathlib import Path
from typing import Any

import numpy as np
from shapely.geometry import MultiPolygon, Polygon

MAIN_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(MAIN_ROOT))

from geoharness.catchment import (
    MISSING_OPEN_DATA_LAYERS,
    POST_2011_DISTRICT_VINTAGE_NOTES,
    SNAPSHOT_METADATA,
    _load_boundary_layers,
    _load_point_tables,
    resolve_catchment,
)
from geoharness.tenders import NEUTRAL_DISCLAIMER, TenderRecord, validate_tender_pilot

REPO_ISSUES_BASE = "https://github.com/sanh2o/india-geo-harness/issues/new"


def _geom_to_quantized_rings(geom: Polygon | MultiPolygon, tolerance: float) -> list[list[int]]:
    """Simplify polygon and quantize outer rings to flat [lon*1000, lat*1000, ...] int arrays."""
    simp = geom.simplify(tolerance, preserve_topology=True)
    if simp.is_empty:
        simp = geom
    polys = list(simp.geoms) if isinstance(simp, MultiPolygon) else [simp]
    # Keep substantial rings (skip tiny sub-pixel slivers < 0.0005 deg^2 unless it's the only ring)
    polys.sort(key=lambda p: p.area, reverse=True)
    rings: list[list[int]] = []
    for idx, p in enumerate(polys):
        if idx > 0 and p.area < 0.0008:
            continue
        coords = list(p.exterior.coords)
        if len(coords) < 4:
            continue
        flat: list[int] = []
        for x, y in coords[:-1]:
            flat.append(int(round(x * 1000)))
            flat.append(int(round(y * 1000)))
        if len(flat) >= 6:
            rings.append(flat)
    return rings


def _build_osm_context_grid() -> dict[str, dict[str, Any]]:
    """Aggregate OSM spine & MargaGrid hubs into a compact 0.5-deg lookup grid across India."""
    tables = _load_point_tables()
    cells: dict[str, dict[str, Any]] = {}

    def _cell_key(lat: float, lon: float) -> str:
        return f"{int(math.floor(lat * 2))},{int(math.floor(lon * 2))}"

    def _ensure(k: str) -> dict[str, Any]:
        c = cells.get(k)
        if c is None:
            c = {"nh": [], "rail_ops": [], "hubs": [], "rivers": [], "forests": [], "substations": 0}
            cells[k] = c
        return c

    # NH refs
    nh = tables.get("nh_trunk")
    if nh:
        nh_sets: dict[str, set[str]] = {}
        for ref, la, lo in zip(nh["ref"], nh["lat"], nh["lon"]):
            if not ref:
                continue
            r = str(ref).split(";")[0].strip()
            if not r:
                continue
            k = _cell_key(la, lo)
            s = nh_sets.setdefault(k, set())
            if len(s) < 5:
                s.add(r)
        for k, s in nh_sets.items():
            _ensure(k)["nh"] = sorted(s)[:5]

    # MargaGrid hubs (station names + railway zone operator)
    hubs = tables.get("margagrid_hubs")
    if hubs:
        op_sets: dict[str, set[str]] = {}
        hub_lists: dict[str, list[str]] = {}
        for name, op, htype, la, lo in zip(hubs["name"], hubs["operator"], hubs["hub_type"], hubs["lat"], hubs["lon"]):
            k = _cell_key(la, lo)
            if op:
                oset = op_sets.setdefault(k, set())
                if len(oset) < 4:
                    oset.add(str(op).strip())
            if name and htype in ("rail_station", "airport"):
                hlist = hub_lists.setdefault(k, [])
                lbl = f"{name} ({op})" if op else str(name)
                if len(hlist) < 3 and lbl not in hlist:
                    hlist.append(lbl)
        for k, s in op_sets.items():
            _ensure(k)["rail_ops"] = sorted(s)[:4]
        for k, hl in hub_lists.items():
            _ensure(k)["hubs"] = hl[:3]

    # Major waterways (named rivers/canals)
    ww = tables.get("waterways")
    if ww:
        riv_sets: dict[str, set[str]] = {}
        for name, wtype, la, lo in zip(ww["name"], ww["waterway"], ww["lat"], ww["lon"]):
            if not name or wtype not in ("river", "canal", "dam"):
                continue
            k = _cell_key(la, lo)
            s = riv_sets.setdefault(k, set())
            if len(s) < 3:
                s.add(str(name).strip())
        for k, s in riv_sets.items():
            _ensure(k)["rivers"] = sorted(s)[:3]

    # Protected forests
    pf = tables.get("forests")
    if pf:
        f_sets: dict[str, set[str]] = {}
        for name, la, lo in zip(pf["name"], pf["lat"], pf["lon"]):
            if not name:
                continue
            k = _cell_key(la, lo)
            s = f_sets.setdefault(k, set())
            if len(s) < 3:
                s.add(str(name).strip())
        for k, s in f_sets.items():
            _ensure(k)["forests"] = sorted(s)[:3]

    # Substations count per 0.5 deg cell
    sub = tables.get("substations")
    if sub:
        for la, lo in zip(sub["lat"], sub["lon"]):
            k = _cell_key(la, lo)
            _ensure(k)["substations"] += 1

    # Strip empty fields to keep JSON ultra-compact
    compact: dict[str, dict[str, Any]] = {}
    for k, v in cells.items():
        row: dict[str, Any] = {}
        if v["nh"]:
            row["nh"] = v["nh"]
        if v["rail_ops"]:
            row["ro"] = v["rail_ops"]
        if v["hubs"]:
            row["hb"] = v["hubs"]
        if v["rivers"]:
            row["rv"] = v["rivers"]
        if v["forests"]:
            row["pf"] = v["forests"]
        if v["substations"]:
            row["ss"] = v["substations"]
        if row:
            compact[k] = row
    return compact


def build_catchment_index() -> dict[str, Any]:
    """Build browser-ready Layer A catchment index JSON."""
    layers = _load_boundary_layers()

    # 1. Districts (641) with division matched via representative point
    districts_out: list[dict[str, Any]] = []
    div_layer = layers["divisions"]
    covered_div_states: set[str] = set()
    for a in div_layer.attrs:
        st = a.get("st_nm")
        if st:
            covered_div_states.add(str(st))

    for attrs, geom in zip(layers["districts"].attrs, layers["districts"].geoms):
        rings = _geom_to_quantized_rings(geom, tolerance=0.022)
        if not rings:
            continue
        minx, miny, maxx, maxy = geom.bounds
        rep = geom.representative_point()
        dh = div_layer.query_containing(rep)
        div_name = (dh[0][1].get("division") or dh[0][1].get("Division")) if dh else None
        districts_out.append(
            {
                "d": attrs.get("DISTRICT", ""),
                "s": attrs.get("ST_NM", ""),
                "c": attrs.get("censuscode", ""),
                "v": div_name,
                "b": [
                    int(round(minx * 1000)),
                    int(round(miny * 1000)),
                    int(round(maxx * 1000)),
                    int(round(maxy * 1000)),
                ],
                "p": [int(round(rep.x * 1000)), int(round(rep.y * 1000))],
                "r": rings,
            }
        )

    # 2. Parliamentary Constituencies (543)
    pcs_out: list[dict[str, Any]] = []
    for attrs, geom in zip(layers["pcs"].attrs, layers["pcs"].geoms):
        rings = _geom_to_quantized_rings(geom, tolerance=0.028)
        if not rings:
            continue
        minx, miny, maxx, maxy = geom.bounds
        rep = geom.representative_point()
        pcs_out.append(
            {
                "n": attrs.get("pc_name", ""),
                "no": attrs.get("pc_no"),
                "s": attrs.get("st_name", ""),
                "cat": attrs.get("pc_category", ""),
                "q": attrs.get("wikidata_qid", ""),
                "b": [
                    int(round(minx * 1000)),
                    int(round(miny * 1000)),
                    int(round(maxx * 1000)),
                    int(round(maxy * 1000)),
                ],
                "p": [int(round(rep.x * 1000)), int(round(rep.y * 1000))],
                "r": rings,
            }
        )

    # 3. SOI 1:50,000 exact 15'x15' lookup dict
    soi_grid: dict[str, list[str]] = {}
    for attrs, geom in zip(layers["soi_50k"].attrs, layers["soi_50k"].geoms):
        minx, miny, _maxx, _maxy = geom.bounds
        key = f"{int(round(miny * 4))},{int(round(minx * 4))}"
        sheet_250k = f"{attrs.get('Row', '')}{attrs.get('UTM_Zone', '')}{attrs.get('250K_Div', '')}"
        soi_grid[key] = [attrs.get("SheetNo", ""), attrs.get("UTM_Zone", ""), sheet_250k]

    # 4. Compact Assembly Constituency spatial index (centroid + bbox for all 4,182 ACs)
    acs_compact: list[list[Any]] = []
    for attrs, geom in zip(layers["acs"].attrs, layers["acs"].geoms):
        minx, miny, maxx, maxy = geom.bounds
        rep = geom.representative_point()
        acs_compact.append(
            [
                attrs.get("AC_NAME", ""),
                attrs.get("AC_NO", ""),
                attrs.get("ST_NAME", ""),
                attrs.get("PC_NAME", ""),
                attrs.get("STATUS", ""),
                int(round(rep.x * 1000)),
                int(round(rep.y * 1000)),
                int(round(minx * 1000)),
                int(round(miny * 1000)),
                int(round(maxx * 1000)),
                int(round(maxy * 1000)),
            ]
        )

    # 5. Curated pre-resolved Indian civic landmark anchors (full unsimplified Python resolver)
    landmark_specs = [
        ("ulwe-atal-setu", "Ulwe / Atal Setu Landing (Navi Mumbai)", 18.9700, 73.0300, "Raigad District / Maval PC — NOT Mumbai Suburban or Thane"),
        ("worli-coastal-road", "Worli Sea Face / Mumbai Coastal Road", 19.0176, 72.8162, "Reclaimed coastal corridor outside 2011 Census shoreline polygon"),
        ("aarey-sgnp", "Aarey / SGNP Forest Edge, Mumbai", 19.1650, 72.8850, "Mumbai Suburban next to Sanjay Gandhi National Park ESZ"),
        ("pune-hinjewadi", "Hinjewadi IT Park, Pune", 18.5913, 73.7389, "Peri-urban Mulshi/Pune fringe outside PMC municipal core"),
        ("gurugram-cybercity", "Gurugram Cyber City (NCR Border)", 28.4946, 77.0887, "Haryana (Gurgaon) — NOT NCT Delhi despite metro continuity"),
        ("noida-sec62", "Noida Sector 62 (UP–Delhi Border)", 28.6279, 77.3649, "Gautam Buddha Nagar, UP — NOT East Delhi or Ghaziabad"),
        ("bengaluru-whitefield", "Bengaluru Whitefield IT Corridor", 12.9698, 77.7500, "Bangalore Central PC / Mahadevapura AC — SOI 50K gridline test"),
        ("chennai-omr", "Chennai OMR / Sholinganallur", 12.9010, 80.2279, "Post-2011 district split zone (Kancheepuram / Chengalpattu / Chennai)"),
        ("hyderabad-hitec", "Hyderabad HITEC City", 17.4435, 78.3772, "Census 2011 shows Andhra Pradesh (predates 2014 Telangana split)"),
        ("belagavi-border", "Belagavi (KA–MH Inter-State Border)", 15.8497, 74.4977, "Karnataka border zone near Maharashtra & Goa"),
        ("gift-city-gujarat", "GIFT City, Gandhinagar", 23.1600, 72.6830, "Gandhinagar district — NOT Ahmedabad despite twin-city corridor"),
        ("varanasi-cantt", "Varanasi Cantt, Uttar Pradesh", 25.3268, 82.9862, "UP absent from DataMeet 16-state open divisions bundle"),
        ("kolkata-newtown", "Kolkata New Town / Salt Lake", 22.5867, 88.4170, "North 24 Parganas — NOT Kolkata district; WB division absent in open bundle"),
        ("kochi-vyttila", "Kochi Vyttila Mobility Hub, Kerala", 9.9685, 76.3183, "Ernakulam district / Central Kerala division / coastal waterways"),
    ]
    landmarks: list[dict[str, Any]] = []
    for lid, title, lat, lon, why in landmark_specs:
        res = resolve_catchment(lat, lon, radius_km=20.0)
        landmarks.append(
            {
                "id": lid,
                "title": title,
                "lat": lat,
                "lon": lon,
                "why_interesting": why,
                "resolved": {
                    "is_in": res["is_in"],
                    "is_not_in": res["is_not_in"],
                    "infrastructure_context": res["infrastructure_context"],
                    "caveats": res["caveats"],
                },
            }
        )

    osm_grid = _build_osm_context_grid()

    return {
        "schema_version": "2.0.0",
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "official_not_real_world": True,
        "summary": {
            "districts_count": len(districts_out),
            "parliamentary_constituencies_count": len(pcs_out),
            "assembly_constituencies_indexed": len(acs_compact),
            "soi_50k_sheets_indexed": len(soi_grid),
            "division_covered_states_count": len(covered_div_states),
            "division_covered_states": sorted(covered_div_states),
            "osm_context_cells": len(osm_grid),
        },
        "districts": districts_out,
        "pcs": pcs_out,
        "soi_50k_grid": soi_grid,
        "acs_index": acs_compact,
        "osm_grid_half_deg": osm_grid,
        "landmarks": landmarks,
        "missing_in_open_data": MISSING_OPEN_DATA_LAYERS,
        "vintage_notes": POST_2011_DISTRICT_VINTAGE_NOTES,
        "sources": SNAPSHOT_METADATA,
        "issue_correction_url": f"{REPO_ISSUES_BASE}?template=catchment_correction.yml",
    }


def _yt_search_url(query: str) -> str:
    return "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(query)


def build_corridor_videos() -> dict[str, Any]:
    """Build Layer C — Geostamped Infrastructure YouTube Corridor seed catalog (zero fabricated IDs)."""
    creators = [
        {
            "id": "droneman",
            "name": "Droneman",
            "focus": "High-resolution aerial drone updates across Mumbai Coastal Road, Atal Setu (MTHL), Navi Mumbai Airport, Mumbai-Pune Missing Link, and expressways.",
            "discovery_url": _yt_search_url("Droneman Mumbai infrastructure drone"),
        },
        {
            "id": "jaideep_kane",
            "name": "Jaideep Kane",
            "focus": "Ground & corridor documentation across Maharashtra highways (Mumbai-Goa NH-66, Samruddhi Mahamarg, Mumbai transit & coastal infrastructure).",
            "discovery_url": _yt_search_url("Jaideep Kane infrastructure highway"),
        },
        {
            "id": "saurabh_raut",
            "name": "Saurabh Raut",
            "focus": "Indian Railways, Mumbai-Ahmedabad High-Speed Rail (MAHSR Bullet Train), viaducts, and rail corridor engineering trackers.",
            "discovery_url": _yt_search_url("Saurabh Raut bullet train railway"),
        },
        {
            "id": "rs_live",
            "name": "RS Live",
            "focus": "Pan-India 4K aerial corridor logs across Delhi-Mumbai Expressway, MAHSR Bullet Train, Atal Setu, Samruddhi Mahamarg, and expressway megaprojects.",
            "discovery_url": _yt_search_url("RS Live expressway drone update"),
        },
        {
            "id": "open_community_slot",
            "name": "Open Regional Creator Slot",
            "focus": "Awaiting vetted local creator attribution and verified YouTube timestamp pins via GitHub Issue review.",
            "discovery_url": _yt_search_url("India infrastructure drone progress"),
        },
    ]

    corridors_raw = [
        {
            "id": "mumbai-coastal-road",
            "name": "Mumbai Coastal Road (Phase 1 & Bandra Connector)",
            "mode": "coastal_highway",
            "agency": "BMC (Brihanmumbai Municipal Corporation)",
            "states": ["Maharashtra"],
            "length_km": 10.6,
            "color": "#1A6B6D",
            "geometry": [
                [72.8230, 18.9438],
                [72.8118, 18.9605],
                [72.8058, 18.9760],
                [72.8125, 18.9945],
                [72.8162, 19.0176],
                [72.8185, 19.0355],
            ],
            "slots": [
                ("mcr-01", "Marine Drive Portal & Twin Tunnel Entry", 18.9438, 72.8230, "droneman", "Droneman", "Droneman Mumbai Coastal Road Marine Drive tunnel"),
                ("mcr-02", "Haji Ali Interchange & Reclaimed Promenade", 18.9827, 72.8090, "droneman", "Droneman", "Droneman Mumbai Coastal Road Haji Ali interchange"),
                ("mcr-03", "Worli Sea Face Arch Bridge & BWSL Connector", 19.0176, 72.8162, "jaideep_kane", "Jaideep Kane", "Jaideep Kane Mumbai Coastal Road Worli connector"),
            ],
        },
        {
            "id": "atal-setu-mthl",
            "name": "Atal Setu (Mumbai Trans Harbour Link / MTHL)",
            "mode": "sea_bridge",
            "agency": "MMRDA (Mumbai Metropolitan Region Development Authority)",
            "states": ["Maharashtra"],
            "length_km": 21.8,
            "color": "#445B7E",
            "geometry": [
                [72.8560, 19.0005],
                [72.9050, 18.9875],
                [72.9610, 18.9750],
                [73.0120, 18.9690],
                [73.0460, 18.9615],
            ],
            "slots": [
                ("mthl-01", "Sewri Interchange & Eastern Freeway Ramp", 19.0005, 72.8560, "droneman", "Droneman", "Droneman Atal Setu MTHL Sewri interchange"),
                ("mthl-02", "Thane Creek Orthotropic Steel Deck Span", 18.9810, 72.9330, "rs_live", "RS Live", "RS Live Atal Setu MTHL sea bridge"),
                ("mthl-03", "Ulwe / Chirle Navi Mumbai Landing & NMIA Link", 18.9690, 73.0180, "droneman", "Droneman", "Droneman Atal Setu Chirle Ulwe Navi Mumbai"),
            ],
        },
        {
            "id": "mahsr-bullet-train",
            "name": "Mumbai–Ahmedabad High-Speed Rail (MAHSR Bullet Train)",
            "mode": "high_speed_rail",
            "agency": "NHSRCL (National High Speed Rail Corporation Ltd)",
            "states": ["Maharashtra", "Gujarat", "Dadra & Nagar Haveli"],
            "length_km": 508.0,
            "color": "#C0553A",
            "geometry": [
                [72.8685, 19.0655],
                [72.9960, 19.1680],
                [72.8320, 19.4600],
                [72.9300, 20.3800],
                [72.8900, 21.1700],
                [73.1800, 22.3100],
                [72.5870, 23.0760],
            ],
            "slots": [
                ("mahsr-01", "BKC Underground Station Box & Shilphata Tunnel Shaft", 19.0655, 72.8685, "saurabh_raut", "Saurabh Raut", "Saurabh Raut MAHSR BKC Shilphata tunnel"),
                ("mahsr-02", "Thane Creek 21 km Undersea Tunnel Corridor", 19.1680, 72.9960, "droneman", "Droneman", "Droneman bullet train Thane Creek undersea tunnel"),
                ("mahsr-03", "Surat–Bilimora Viaduct & Narmada River Bridge", 21.1700, 72.8900, "saurabh_raut", "Saurabh Raut", "Saurabh Raut Surat Bilimora bullet train viaduct"),
                ("mahsr-04", "Sabarmati Multimodal Hub Terminal, Ahmedabad", 23.0760, 72.5870, "rs_live", "RS Live", "RS Live Sabarmati bullet train hub"),
            ],
        },
        {
            "id": "mumbai-pune-missing-link",
            "name": "Mumbai–Pune Expressway Missing Link (Khopoli–Kusgaon)",
            "mode": "tunnel_missing_link",
            "agency": "MSRDC (Maharashtra State Road Development Corporation)",
            "states": ["Maharashtra"],
            "length_km": 13.3,
            "color": "#B58129",
            "geometry": [
                [73.3200, 18.7980],
                [73.3560, 18.7740],
                [73.3950, 18.7580],
                [73.4380, 18.7510],
            ],
            "slots": [
                ("mpml-01", "Khopoli Exit Portal & Twin 8.9 km Sahyadri Tunnel", 18.7920, 73.3320, "droneman", "Droneman", "Droneman Mumbai Pune Missing Link tunnel"),
                ("mpml-02", "Tiger Valley Cable-Stayed Viaduct (Bor Ghat Bypass)", 18.7650, 73.3780, "jaideep_kane", "Jaideep Kane", "Jaideep Kane Mumbai Pune Missing Link cable stayed bridge"),
                ("mpml-03", "Kusgaon / Lonavala Eastern Merge", 18.7510, 73.4380, "droneman", "Droneman", "Droneman Mumbai Pune Missing Link Kusgaon"),
            ],
        },
        {
            "id": "samruddhi-mahamarg",
            "name": "Samruddhi Mahamarg (Mumbai–Nagpur Expressway ME-2)",
            "mode": "expressway",
            "agency": "MSRDC",
            "states": ["Maharashtra"],
            "length_km": 701.0,
            "color": "#4B7957",
            "geometry": [
                [73.1750, 19.3450],
                [73.5600, 19.7000],
                [74.4700, 19.7700],
                [75.3400, 19.8800],
                [76.6800, 20.3600],
                [77.7700, 20.8900],
                [79.0450, 21.0550],
            ],
            "slots": [
                ("sm-01", "Igatpuri–Kasara Ghat 7.78 km Twin Tunnel & Viaduct", 19.7000, 73.5600, "jaideep_kane", "Jaideep Kane", "Jaideep Kane Samruddhi Mahamarg Igatpuri Kasara tunnel"),
                ("sm-02", "Amane / Thane Western Terminus Package", 19.3450, 73.1750, "droneman", "Droneman", "Droneman Samruddhi Mahamarg Amane Igatpuri"),
                ("sm-03", "Nagpur MIHAN Zero-Mile Eastern Interchange", 21.0550, 79.0450, "rs_live", "RS Live", "RS Live Samruddhi Mahamarg Nagpur"),
            ],
        },
        {
            "id": "delhi-mumbai-expressway",
            "name": "Delhi–Mumbai Expressway (NE-4 Corridor)",
            "mode": "expressway",
            "agency": "NHAI (National Highways Authority of India)",
            "states": ["Haryana", "Rajasthan", "Madhya Pradesh", "Gujarat", "Maharashtra"],
            "length_km": 1350.0,
            "color": "#6D4C7D",
            "geometry": [
                [77.0700, 28.2480],
                [76.3300, 26.8900],
                [75.8600, 25.1800],
                [74.6300, 23.3300],
                [73.1800, 22.3000],
                [72.9900, 21.7000],
                [72.8800, 19.4600],
            ],
            "slots": [
                ("dme-01", "Sohna–Dausa Operational Section & Interchange", 27.6000, 76.8500, "rs_live", "RS Live", "RS Live Delhi Mumbai Expressway Sohna Dausa"),
                ("dme-02", "Vadodara–Bharuch–Kim Gujarat Packages", 22.0000, 73.0800, "rs_live", "RS Live", "RS Live Delhi Mumbai Expressway Vadodara Bharuch"),
                ("dme-03", "Virar–JNPT Maharashtra Spur Corridor", 19.4600, 72.8800, "droneman", "Droneman", "Droneman Delhi Mumbai Expressway Virar JNPT"),
            ],
        },
        {
            "id": "bengaluru-suburban-metro",
            "name": "Bengaluru Suburban Rail (BSRP) & Airport Metro Blue Line",
            "mode": "suburban_rail_metro",
            "agency": "K-RIDE / BMRCL",
            "states": ["Karnataka"],
            "length_km": 148.0,
            "color": "#2E7D6F",
            "geometry": [
                [77.5710, 12.9780],
                [77.6410, 12.9905],
                [77.6800, 13.0050],
                [77.6300, 13.0600],
                [77.7060, 13.1986],
            ],
            "slots": [
                ("blr-01", "Baiyappanahalli–KR Pura–Hebbal Blue Line Viaduct", 13.0050, 77.6800, "open_community_slot", "Open Regional Creator Slot", "Bengaluru Namma Metro Blue Line Airport drone"),
                ("blr-02", "KSR Bengaluru–Yelahanka–Devanahalli BSRP Corridor", 13.1000, 77.6100, "open_community_slot", "Open Regional Creator Slot", "Bengaluru Suburban Rail BSRP K-RIDE progress"),
            ],
        },
        {
            "id": "mumbai-goa-nh66",
            "name": "Mumbai–Goa Highway (NH-66 Four-Laning Corridor)",
            "mode": "coastal_highway",
            "agency": "MoRTH / NHAI / Maharashtra PWD",
            "states": ["Maharashtra", "Goa"],
            "length_km": 471.0,
            "color": "#9E5A3C",
            "geometry": [
                [73.1170, 18.9890],
                [73.2450, 18.4350],
                [73.4120, 17.8900],
                [73.5100, 17.5330],
                [73.5500, 17.1850],
                [73.7100, 16.0100],
            ],
            "slots": [
                ("nh66-01", "Panvel–Indapur Widening & Nagothane Section", 18.5350, 73.1950, "jaideep_kane", "Jaideep Kane", "Jaideep Kane Mumbai Goa Highway NH66 Panvel Indapur"),
                ("nh66-02", "Kashedi Ghat Twin Tunnel & Poladpur Bypass", 17.8900, 73.4120, "jaideep_kane", "Jaideep Kane", "Jaideep Kane Kashedi Ghat tunnel Mumbai Goa Highway"),
                ("nh66-03", "Chiplun Flyover & Parshuram Ghat Realignment", 17.5330, 73.5100, "jaideep_kane", "Jaideep Kane", "Jaideep Kane Chiplun Parshuram Ghat NH66"),
            ],
        },
    ]

    corridors_out: list[dict[str, Any]] = []
    total_slots = 0
    for c in corridors_raw:
        slots_out: list[dict[str, Any]] = []
        for sid, seg_title, lat, lon, creator_id, creator_name, search_q in c["slots"]:
            res = resolve_catchment(lat, lon, radius_km=15.0)
            dist_obj = res["is_in"]["district_census_2011"] or {}
            pc_obj = res["is_in"]["parliamentary_constituency_2019"] or {}
            soi_obj = res["is_in"]["soi_50k_toposheet"] or {}
            slots_out.append(
                {
                    "slot_id": sid,
                    "corridor_id": c["id"],
                    "segment_title": seg_title,
                    "lat": lat,
                    "lon": lon,
                    "creator_id": creator_id,
                    "creator_name": creator_name,
                    "status": "seed_corridor_slot",
                    "verified": False,
                    "youtube_video_id": None,
                    "watch_url": None,
                    "timestamp_sec": None,
                    "capture_date": None,
                    "upload_date": None,
                    "search_discovery_url": _yt_search_url(search_q),
                    "pin_issue_url": (
                        f"{REPO_ISSUES_BASE}?template=corridor_video_pin.yml"
                        "&title=" + urllib.parse.quote_plus(f"[Video Pin] {c['name']} — {seg_title}")
                    ),
                    "catchment_anchor": {
                        "state": res["is_in"]["state"],
                        "district_2011": dist_obj.get("district") or dist_obj.get("nearest_district"),
                        "pc_2019": pc_obj.get("pc_name"),
                        "soi_50k": soi_obj.get("sheet_no"),
                    },
                }
            )
            total_slots += 1
        corridors_out.append(
            {
                "id": c["id"],
                "name": c["name"],
                "mode": c["mode"],
                "agency": c["agency"],
                "states": c["states"],
                "length_km": c["length_km"],
                "color": c["color"],
                "geometry": c["geometry"],
                "video_slots": slots_out,
            }
        )

    return {
        "schema_version": "2.0.0",
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "attribution_policy": (
            "Outward YouTube links, timestamps, corridor coordinates, and creator attribution ONLY. "
            "IndiaGeoHarness never downloads, mirrors, or rehosts creator video files. "
            "All unverified seed slots carry status='seed_corridor_slot' and verified=false until a human reviewer pins a verified YouTube video ID."
        ),
        "summary": {
            "corridor_count": len(corridors_out),
            "slot_count": total_slots,
            "verified_video_pins": 0,
            "seed_slots_awaiting_pin": total_slots,
        },
        "creators": creators,
        "corridors": corridors_out,
        "issue_pin_url": f"{REPO_ISSUES_BASE}?template=corridor_video_pin.yml",
    }


def build_tender_pilot() -> dict[str, Any]:
    """Build Layer B — 1-Source Public Works & Road Tender Pilot (Maharashtra NH-66 / NH-48)."""
    pilot_slots = [
        (
            "MH-NH66-SLOT-01",
            "SLOT-AWAITING-VERIFIED-NIT-01",
            "MoRTH / NHAI (Maharashtra RO)",
            "mumbai-goa-nh66",
            "Mumbai–Goa Highway (NH-66)",
            "NH-66 Panvel–Indapur Four-Laning & Nagothane Bypass Corridor Package (Schema Pilot Slot)",
            18.5350,
            73.1950,
            "NH-66 km 0–84 (Panvel–Indapur corridor anchor)",
            "Central Public Procurement Portal (eTenders.gov.in)",
            "https://etenders.gov.in/eprocure/app",
            "Schema pilot slot awaiting verified NIT ID, PDF link, and published estimated/awarded figure via Indian-egress portal check or community PR.",
        ),
        (
            "MH-NH66-SLOT-02",
            "SLOT-AWAITING-VERIFIED-NIT-02",
            "Maharashtra PWD (NH Division)",
            "mumbai-goa-nh66",
            "Mumbai–Goa Highway (NH-66)",
            "NH-66 Kashedi Ghat Twin-Tunnel Approaches & Poladpur Slope Protection Works (Schema Pilot Slot)",
            17.8900,
            73.4120,
            "NH-66 Kashedi Ghat / Poladpur–Khed tunnel portal anchor",
            "Maharashtra e-Tendering Portal (MahaTenders)",
            "https://mahatenders.gov.in/nicgep/app",
            "Schema pilot slot anchored to Kashedi Ghat tunnel zone; verify exact chainage and published NIT on MahaTenders.",
        ),
        (
            "MH-NH66-SLOT-03",
            "SLOT-AWAITING-VERIFIED-NIT-03",
            "Maharashtra PWD (NH Division)",
            "mumbai-goa-nh66",
            "Mumbai–Goa Highway (NH-66)",
            "NH-66 Chiplun Flyover & Parshuram Ghat Carriageway Realignment Package (Schema Pilot Slot)",
            17.5330,
            73.5100,
            "NH-66 Chiplun–Parshuram Ghat corridor anchor",
            "Maharashtra e-Tendering Portal (MahaTenders)",
            "https://mahatenders.gov.in/nicgep/app",
            "Cross-linked to Layer C NH-66 Chiplun corridor slot for visual verification once a verified NIT ID is attached.",
        ),
        (
            "MH-NH48-SLOT-04",
            "SLOT-AWAITING-VERIFIED-NIT-04",
            "MSRDC (Maharashtra State Road Development Corp)",
            "mumbai-pune-missing-link",
            "Mumbai–Pune Expressway Missing Link (NH-48 Interface)",
            "Khopoli–Kusgaon Missing Link Tunnel Ventilation, Safety & Bor Ghat Interface Works (Schema Pilot Slot)",
            18.7740,
            73.3560,
            "Mumbai–Pune Expressway Khopoli–Kusgaon missing link anchor",
            "Maharashtra e-Tendering Portal (MahaTenders)",
            "https://mahatenders.gov.in/nicgep/app",
            "Anchored to MSRDC Missing Link corridor; no rupee figure invented prior to official NIT attachment.",
        ),
        (
            "MH-MTHL-SLOT-05",
            "SLOT-AWAITING-VERIFIED-NIT-05",
            "MMRDA / NHAI Interface",
            "atal-setu-mthl",
            "Atal Setu (MTHL) Chirle–JNPT Connector",
            "Chirle Interchange–JNPT / NH-348 Approach Connector Maintenance & Signalling (Schema Pilot Slot)",
            18.9615,
            73.0460,
            "Chirle / Ulwe MTHL eastern dispersal anchor",
            "Maharashtra e-Tendering Portal (MahaTenders)",
            "https://mahatenders.gov.in/nicgep/app",
            "Demonstrates jurisdiction handoff at Ulwe/Chirle (Raigad District, Maval PC) between MMRDA sea bridge and NHAI trunk corridor.",
        ),
        (
            "MH-NH66-SLOT-06",
            "SLOT-AWAITING-VERIFIED-NIT-06",
            "MoRTH / Maharashtra PWD (NH Division)",
            "mumbai-goa-nh66",
            "Mumbai–Goa Highway (NH-66)",
            "NH-66 Sangameshwar–Lanja–Rajapur Four-Laning & Bridge Strengthening (Schema Pilot Slot)",
            17.1850,
            73.5500,
            "NH-66 Ratnagiri mid-corridor anchor",
            "MoRTH / eTenders Portal",
            "https://morth.nic.in/",
            "Pilot slot covering Ratnagiri district NH-66 segment; awaiting verified NIT ID and published tender value.",
        ),
    ]

    records_out: list[dict[str, Any]] = []
    for (
        record_id,
        tender_id,
        agency,
        corridor_id,
        corridor_name,
        work_title,
        lat,
        lon,
        chainage_label,
        source_portal,
        source_url,
        notes,
    ) in pilot_slots:
        res = resolve_catchment(lat, lon, radius_km=15.0)
        dist_obj = res["is_in"]["district_census_2011"] or {}
        pc_obj = res["is_in"]["parliamentary_constituency_2019"] or {}
        soi_obj = res["is_in"]["soi_50k_toposheet"] or {}
        rec = TenderRecord(
            record_id=record_id,
            record_status="schema_example",
            tender_id=tender_id,
            agency=agency,
            corridor_id=corridor_id,
            corridor_name=corridor_name,
            work_title=work_title,
            quoted_or_estimated_inr_crore=None,
            cost_basis="schema_placeholder",
            published_date=None,
            lat=lat,
            lon=lon,
            chainage_label=chainage_label,
            geocoding_confidence="schema_example",
            source_portal=source_portal,
            source_url=source_url,
            verified_by_human=False,
            neutral_disclaimer=NEUTRAL_DISCLAIMER,
            catchment_summary={
                "state": res["is_in"]["state"],
                "district_2011": dist_obj.get("district") or dist_obj.get("nearest_district"),
                "pc_2019": pc_obj.get("pc_name"),
                "soi_50k": soi_obj.get("sheet_no"),
            },
            notes=notes,
        )
        records_out.append(rec.to_dict())

    bundle: dict[str, Any] = {
        "schema_version": "2.0.0",
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "pilot_id": "mh-nh-morth-pwd-pilot-v1",
        "pilot_scope": {
            "title": "1-Source Public Works & Road Tender Pilot — Maharashtra NH-66 / NH-48 / MTHL Corridors",
            "primary_agencies": ["MoRTH", "NHAI", "Maharashtra PWD (NH Division)", "MSRDC", "MMRDA"],
            "portal_references": [
                {"name": "Central Public Procurement Portal (eTenders)", "url": "https://etenders.gov.in/eprocure/app"},
                {"name": "Maharashtra e-Tendering Portal (MahaTenders)", "url": "https://mahatenders.gov.in/nicgep/app"},
                {"name": "Ministry of Road Transport & Highways (MoRTH)", "url": "https://morth.nic.in/"},
            ],
            "crawl_posture": (
                "Static schema pilot — zero unapproved scraping or portal hammering without Indian egress. "
                "Every slot uses record_status='schema_example' and quoted_or_estimated_inr_crore=null until a verified "
                "public NIT PDF / portal record is attached and human-reviewed."
            ),
        },
        "framing_policy": {
            "banner": NEUTRAL_DISCLAIMER,
            "zero_allegations": True,
            "zero_bidder_pii": True,
            "geocoding_confidence_levels": {
                "exact_chainage": "Matched to published NH/SH km chainage posts or coordinates inside official NIT.",
                "corridor_match": "Matched to named highway/bridge corridor segment from official tender title.",
                "approximate": "Matched to district/taluka/village centroid only; exact work site must be verified on site.",
                "schema_example": "Unpopulated pilot corridor slot awaiting a verified public NIT record.",
            },
        },
        "summary": {
            "total_slots": len(records_out),
            "verified_public_records": 0,
            "schema_example_slots": len(records_out),
        },
        "records": records_out,
        "issue_submit_url": f"{REPO_ISSUES_BASE}?template=tender_record.yml",
    }

    issues = validate_tender_pilot(bundle)
    if issues:
        raise RuntimeError(f"Tender pilot failed validation: {issues}")
    return bundle


def main() -> None:
    t0 = time.time()
    catchment_index = build_catchment_index()
    corridor_videos = build_corridor_videos()
    tender_pilot = build_tender_pilot()

    outputs = [
        ("civic_catchment_index.json", catchment_index, True),
        ("corridor_videos.json", corridor_videos, False),
        ("tender_pilot.json", tender_pilot, False),
    ]
    for fname, obj, compact in outputs:
        text = json.dumps(obj, separators=(",", ":")) if compact else json.dumps(obj, indent=2)
        for folder in (MAIN_ROOT / "data", MAIN_ROOT / "web" / "data"):
            folder.mkdir(parents=True, exist_ok=True)
            out_path = folder / fname
            out_path.write_text(text, encoding="utf-8")
        sz_kb = len(text.encode("utf-8")) / 1024.0
        print(f"Wrote {fname}: {sz_kb:.1f} KB (to data/ and web/data/)")

    print(f"Built all 3 Civic Layer artifacts in {time.time() - t0:.2f}s")


if __name__ == "__main__":
    main()
