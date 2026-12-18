"""Layer A — Official Catchment & Jurisdiction Resolver ("Whose Catchment Is It — and Is It NOT?").

Resolves any WGS84 (lat, lon) coordinate in India strictly from open public geospatial layers:
  - DataMeet India States (Admin2.shp, 36 States/UTs)
  - DataMeet Census 2011 Districts (2011_Dist.shp, 641 districts — with explicit vintage caveat)
  - DataMeet Parliamentary Constituencies (india_pc_2019_simplified.geojson, 543 Lok Sabha PCs)
  - DataMeet Assembly Constituencies (India_AC.shp, 4,182 Vidhan Sabha ACs)
  - DataMeet Administrative Divisions (divisions/*.topo.json — 16 states covered; 20 explicitly missing)
  - Survey of India OSM 1:50,000 Toposheet Index (OSM_50K_Index.shp, 5,112 tiles)
  - OSM India Built-Environment Spine (NH/trunk corridors, rail corridors, substations, waterways, protected forests, quarries)
  - MargaGrid India National Multimodal Hubs (optional read-only railway zone / station operator enrichment)

Explicitly reports:
  1. Official jurisdictions containing the point ("is_in").
  2. Nearest adjacent jurisdictions that do NOT contain the point ("is_not_in") with boundary distances.
  3. Critical civic layers absent from open pan-India public data ("missing_in_open_data" — never guessed).
  4. Transparent "official != real world" caveats, snapshot dates, and source citations.
"""
from __future__ import annotations

import json
import math
import os
import struct
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow.parquet as pq
from shapely.geometry import MultiPolygon, Point, Polygon, shape
from shapely.strtree import STRtree

MAIN_ROOT = Path(__file__).resolve().parents[1]

SNAPSHOT_METADATA: dict[str, dict[str, str]] = {
    "states": {
        "source": "DataMeet Community Maps — India States (Admin2.shp)",
        "url": "https://github.com/datameet/maps/tree/master/States",
        "license": "CC-BY-2.5 India / DataMeet Open",
        "vintage": "2019-2020 snapshot (36 States/UTs)",
    },
    "districts": {
        "source": "DataMeet Community Maps — Census 2011 Districts (2011_Dist.shp)",
        "url": "https://github.com/datameet/maps/tree/master/Districts",
        "license": "CC-BY-2.5 India / DataMeet Open",
        "vintage": "Census 2011 snapshot (641 districts; post-2011 splits not reflected)",
    },
    "parliamentary_constituencies": {
        "source": "DataMeet Community Maps — Lok Sabha PCs (india_pc_2019_simplified.geojson)",
        "url": "https://github.com/datameet/maps/tree/master/parliamentary-constituencies",
        "license": "CC-BY-2.5 India / DataMeet Open",
        "vintage": "2019 General Election snapshot (543 PCs, pre-2026 delimitation)",
    },
    "assembly_constituencies": {
        "source": "DataMeet Community Maps — Vidhan Sabha ACs (India_AC.shp)",
        "url": "https://github.com/datameet/maps/tree/master/assembly-constituencies",
        "license": "CC-BY-2.5 India / DataMeet Open",
        "vintage": "ECI / DataMeet community archive (4,182 polygons; includes pre/post delimitation tags)",
    },
    "divisions": {
        "source": "DataMeet Community Maps — Administrative Divisions (divisions/*.topo.json)",
        "url": "https://github.com/datameet/maps/tree/master/divisions",
        "license": "CC-BY-2.5 India / DataMeet Open",
        "vintage": "Partial open coverage (16 states only; 20 states/UTs absent in open bundle)",
    },
    "soi_50k": {
        "source": "Survey of India Open Series Map (OSM) 1:50,000 WGS84 Index via DataMeet",
        "url": "https://github.com/datameet/maps/tree/master/Survey-of-India-Index-Maps",
        "license": "Open Series Map Index / DataMeet",
        "vintage": "WGS84 UTM 15'x15' index grid (5,112 sheets)",
    },
    "osm_spine": {
        "source": "OpenStreetMap India Extract (single-pass built-environment Parquet spine)",
        "url": "https://www.openstreetmap.org/copyright",
        "license": "ODbL 1.0 (OpenStreetMap contributors)",
        "vintage": "2026-11-15 Geofabrik India PBF extract",
    },
    "margagrid_hubs": {
        "source": "MargaGrid India National Multimodal Hub Spine (OSM-derived rail/air hubs)",
        "url": "https://www.openstreetmap.org/copyright",
        "license": "ODbL 1.0",
        "vintage": "Read-only hub snapshot (15,395 hubs)",
    },
}

MISSING_OPEN_DATA_LAYERS: list[dict[str, str]] = [
    {
        "layer": "Municipal Corporation / ULB & Ward Boundary",
        "status": "Missing in open public data — NOT guessed",
        "why_missing": (
            "No authoritative pan-India machine-readable WGS84 ward register exists; city wards "
            "(BMC, NMMC, BBMP, MCD, PMC, etc.) are scattered PDFs or undated GIS files subject to frequent delimitation."
        ),
        "how_to_verify": "Check your State Election Commission gazette or municipal GIS portal.",
    },
    {
        "layer": "Electricity DISCOM & Feeder / Subdivision Circle",
        "status": "Missing in open public data — NOT guessed",
        "why_missing": (
            "Utility service areas (including parallel-license zones such as Mumbai BEST / Adani / Tata Power / MSEDCL) "
            "are not published as a unified open polygon dataset."
        ),
        "how_to_verify": "Verify consumer division on your electricity bill or state ERC tariff order.",
    },
    {
        "layer": "Police Station & Commissionerate Jurisdiction",
        "status": "Missing in open public data — NOT guessed",
        "why_missing": (
            "Notified by state Home Departments via text descriptions and road boundaries; "
            "rarely released as pan-India open WGS84 polygons."
        ),
        "how_to_verify": "Confirm with state police portal or district gazette notification.",
    },
    {
        "layer": "Revenue Tehsil / Taluka, Circle & Judicial Court Catchment",
        "status": "Missing in open public data — NOT guessed",
        "why_missing": (
            "Sub-district revenue circles, patwari halkas, and civil/sessions court territorial jurisdictions "
            "are absent from the DataMeet 2011 open bundle."
        ),
        "how_to_verify": "Verify via state Bhulekh / LGD (lgdirectory.gov.in) and eCourts district portal.",
    },
    {
        "layer": "Water Utility, Sewerage Board & Storm-Water Drain Authority",
        "status": "Missing in open public data — NOT guessed",
        "why_missing": (
            "Command areas split across municipal water works, metropolitan boards (DJB, BWSSB, CMWSSB, MMRDA), "
            "and state irrigation departments without open vector boundaries."
        ),
        "how_to_verify": "Check municipal hydraulic/water department or state WRD command-area map.",
    },
    {
        "layer": "Road Maintenance & Tolling Handover Agency (NHAI / MoRTH / MSRDC / PWD / ULB)",
        "status": "Partially tagged in OSM — ownership NOT inferred from NH label alone",
        "why_missing": (
            "OSM ref=NH* tags show highway designation, not active maintenance contractor, BOT concessionaire, "
            "or urban bypass handover to municipal/state PWD."
        ),
        "how_to_verify": "Verify active agency and chainage via MoRTH/NHAI or state PWD NIT documents.",
    },
]

POST_2011_DISTRICT_VINTAGE_NOTES: dict[str, str] = {
    "Andhra Pradesh": "Census 2011 predates Telangana bifurcation (2014) and AP's 2022 26-district reorganisation.",
    "Maharashtra": "Census 2011 merges Palghar into Thane; Raigad appears as 'Raigarh' and Chhatrapati Sambhajinagar as 'Aurangabad'.",
    "Rajasthan": "Census 2011 predates Rajasthan's 2023 district reorganisation.",
    "Tamil Nadu": "Census 2011 predates post-2019 district splits (e.g., Chengalpattu, Ranipet, Kallakurichi, Tenkasi, Mayiladuthurai).",
    "West Bengal": "Census 2011 predates Kalimpong, Jhargram, Alipurduar, and Paschim/Purba Bardhaman splits.",
    "Jammu & Kashmir": "Census 2011 predates the 2019 reorganisation into J&K and Ladakh UTs.",
    "Gujarat": "Census 2011 predates 2013 district splits (e.g., Botad, Gir Somnath, Morbi, Mahisagar, Devbhoomi Dwarka).",
    "Karnataka": "Census 2011 predates Vijayanagara split (2021) and uses pre-2014 district spellings (e.g., Bangalore).",
    "Haryana": "Census 2011 uses 'Gurgaon' / 'Mewat' spellings and predates Charkhi Dadri (2016).",
}


def resolve_hydrodata_dir() -> Path:
    """Locate hydrodata directory without hardcoding machine-specific home paths."""
    env = os.environ.get("HYDRODATA_DIR")
    if env and Path(env).exists():
        return Path(env)
    home_candidate = Path.home() / "hydrodata"
    if home_candidate.exists():
        return home_candidate
    rel_candidate = MAIN_ROOT / "data" / "hydrodata"
    if rel_candidate.exists():
        return rel_candidate
    return home_candidate


def resolve_datameet_dir() -> Path:
    """Locate DataMeet maps directory via main/base symlink or hydrodata root."""
    symlink_dir = MAIN_ROOT / "base" / "datameet_maps"
    if symlink_dir.exists():
        return symlink_dir.resolve()
    return resolve_hydrodata_dir() / "raw" / "datameet_maps"


def resolve_osm_spine_dir() -> Path:
    """Locate extracted OSM spine directory via main/base symlink or hydrodata root."""
    symlink_dir = MAIN_ROOT / "base" / "osm_spine"
    if symlink_dir.exists():
        return symlink_dir.resolve()
    return resolve_hydrodata_dir() / "derived" / "osm_spine"


def resolve_margadata_dir() -> Path | None:
    """Locate optional read-only MargaGrid national multimodal spine."""
    env = os.environ.get("MARGADATA_DIR")
    if env and Path(env).exists():
        return Path(env)
    candidate = Path.home() / "margadata" / "multimodal" / "india_national"
    if candidate.exists():
        return candidate
    return None


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in kilometers between two WGS84 points."""
    r = 6371.0088
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return 2.0 * r * math.asin(min(1.0, math.sqrt(a)))


def deg_dist_to_km(deg_dist: float, lat: float) -> float:
    """Approximate planar WGS84 degree distance to km at the given latitude."""
    km_lat = 111.132
    km_lon = 111.320 * max(0.2, math.cos(math.radians(lat)))
    scale = math.sqrt(0.5 * (km_lat * km_lat + km_lon * km_lon))
    return round(deg_dist * scale, 2)


def read_shapefile_polygons(shp_path: Path) -> list[tuple[dict[str, str], Polygon | MultiPolygon]]:
    """Pure-Python ESRI Shapefile (.shp + .dbf) polygon reader returning (attrs, shapely_geom)."""
    dbf_path = shp_path.with_suffix(".dbf")
    if not shp_path.exists() or not dbf_path.exists():
        return []

    with open(dbf_path, "rb") as f:
        hdr = f.read(32)
        num_rec, hdr_len, rec_len = struct.unpack("<IHH", hdr[4:12])
        fields: list[tuple[str, str, int]] = []
        while True:
            fd = f.read(32)
            if not fd or fd[0] == 0x0D:
                break
            name = fd[:11].split(b"\x00")[0].decode("ascii", errors="ignore")
            ftype = chr(fd[11])
            flen = fd[16]
            fields.append((name, ftype, flen))
        f.seek(hdr_len)
        records: list[dict[str, str] | None] = []
        for _ in range(num_rec):
            raw = f.read(rec_len)
            if not raw:
                break
            if raw[0] == 0x2A:
                records.append(None)
                continue
            pos = 1
            row: dict[str, str] = {}
            for name, _ftype, flen in fields:
                row[name] = raw[pos : pos + flen].decode("utf-8", errors="replace").strip()
                pos += flen
            records.append(row)

    geoms: list[Polygon | MultiPolygon | None] = []
    with open(shp_path, "rb") as f:
        f.seek(100)
        while True:
            rh = f.read(8)
            if len(rh) < 8:
                break
            _rec_num, content_len = struct.unpack(">II", rh)
            content = f.read(content_len * 2)
            if len(content) < 4:
                break
            stype = struct.unpack("<I", content[:4])[0]
            if stype == 0:
                geoms.append(None)
                continue
            if stype in (5, 15, 25):
                num_parts, num_pts = struct.unpack("<II", content[36:44])
                parts = list(struct.unpack(f"<{num_parts}I", content[44 : 44 + 4 * num_parts]))
                pts_off = 44 + 4 * num_parts
                coords = struct.unpack(f"<{2 * num_pts}d", content[pts_off : pts_off + 16 * num_pts])
                rings: list[list[tuple[float, float]]] = []
                for idx, start in enumerate(parts):
                    end = parts[idx + 1] if idx + 1 < num_parts else num_pts
                    ring = [(coords[2 * i], coords[2 * i + 1]) for i in range(start, end)]
                    if len(ring) >= 4:
                        rings.append(ring)

                outers: list[list[tuple[float, float]]] = []
                holes: list[list[tuple[float, float]]] = []
                for r in rings:
                    signed = sum(
                        r[i][0] * r[i + 1][1] - r[i + 1][0] * r[i][1] for i in range(len(r) - 1)
                    )
                    if signed <= 0:
                        outers.append(r)
                    else:
                        holes.append(r)
                if not outers and holes:
                    outers, holes = holes, []

                polys: list[Polygon] = []
                if not holes:
                    for o in outers:
                        p = Polygon(o)
                        if not p.is_valid:
                            p = p.buffer(0)
                        if not p.is_empty:
                            if isinstance(p, MultiPolygon):
                                polys.extend(list(p.geoms))
                            elif isinstance(p, Polygon):
                                polys.append(p)
                else:
                    outer_polys = [Polygon(o) for o in outers]
                    outer_holes: list[list[list[tuple[float, float]]]] = [[] for _ in outer_polys]
                    orphan_polys: list[Polygon] = []
                    for h in holes:
                        hp = Point(h[0])
                        placed = False
                        for oi, op in enumerate(outer_polys):
                            if op.contains(hp):
                                outer_holes[oi].append(h)
                                placed = True
                                break
                        if not placed:
                            p = Polygon(h)
                            if not p.is_valid:
                                p = p.buffer(0)
                            if isinstance(p, Polygon) and not p.is_empty:
                                orphan_polys.append(p)
                    for oi, o in enumerate(outers):
                        p = Polygon(o, outer_holes[oi])
                        if not p.is_valid:
                            p = p.buffer(0)
                        if not p.is_empty:
                            if isinstance(p, MultiPolygon):
                                polys.extend(list(p.geoms))
                            elif isinstance(p, Polygon):
                                polys.append(p)
                    polys.extend(orphan_polys)

                if not polys:
                    geoms.append(None)
                elif len(polys) == 1:
                    geoms.append(polys[0])
                else:
                    geoms.append(MultiPolygon(polys))
            else:
                geoms.append(None)

    return [(r, g) for r, g in zip(records, geoms) if r is not None and g is not None]


def read_topojson_polygons(topo_path: Path) -> list[tuple[dict[str, Any], Polygon | MultiPolygon]]:
    """Pure-Python TopoJSON polygon decoder for DataMeet divisions/*.topo.json."""
    if not topo_path.exists():
        return []
    topo = json.loads(topo_path.read_text(encoding="utf-8"))
    tr = topo.get("transform")
    arcs: list[list[tuple[float, float]]] = []
    for arc in topo.get("arcs", []):
        pts: list[tuple[float, float]] = []
        x, y = 0.0, 0.0
        for dx, dy in arc:
            x += dx
            y += dy
            if tr:
                pts.append(
                    (
                        x * tr["scale"][0] + tr["translate"][0],
                        y * tr["scale"][1] + tr["translate"][1],
                    )
                )
            else:
                pts.append((x, y))
        arcs.append(pts)

    def _resolve_arc(idx: int) -> list[tuple[float, float]]:
        return arcs[idx] if idx >= 0 else list(reversed(arcs[~idx]))

    def _resolve_ring(ring_arcs: list[int]) -> list[tuple[float, float]]:
        coords: list[tuple[float, float]] = []
        for idx in ring_arcs:
            seg = _resolve_arc(idx)
            if coords and seg and coords[-1] == seg[0]:
                coords.extend(seg[1:])
            else:
                coords.extend(seg)
        return coords

    out: list[tuple[dict[str, Any], Polygon | MultiPolygon]] = []
    for obj in topo.get("objects", {}).values():
        for g in obj.get("geometries", []):
            gtype = g.get("type")
            props = g.get("properties", {})
            polys: list[Polygon] = []
            if gtype == "Polygon":
                rings = [_resolve_ring(r) for r in g.get("arcs", [])]
                if rings and len(rings[0]) >= 4:
                    p = Polygon(rings[0], [h for h in rings[1:] if len(h) >= 4])
                    if not p.is_valid:
                        p = p.buffer(0)
                    if isinstance(p, MultiPolygon):
                        polys.extend(list(p.geoms))
                    elif isinstance(p, Polygon) and not p.is_empty:
                        polys.append(p)
            elif gtype == "MultiPolygon":
                for poly_arcs in g.get("arcs", []):
                    rings = [_resolve_ring(r) for r in poly_arcs]
                    if rings and len(rings[0]) >= 4:
                        p = Polygon(rings[0], [h for h in rings[1:] if len(h) >= 4])
                        if not p.is_valid:
                            p = p.buffer(0)
                        if isinstance(p, MultiPolygon):
                            polys.extend(list(p.geoms))
                        elif isinstance(p, Polygon) and not p.is_empty:
                            polys.append(p)
            if polys:
                geom: Polygon | MultiPolygon = polys[0] if len(polys) == 1 else MultiPolygon(polys)
                out.append((props, geom))
    return out


class _SpatialLayer:
    """Indexed polygon layer backed by Shapely STRtree."""

    def __init__(self, items: list[tuple[dict[str, Any], Polygon | MultiPolygon]]) -> None:
        self.attrs = [a for a, _ in items]
        self.geoms = [g for _, g in items]
        self.tree = STRtree(self.geoms) if self.geoms else None

    def query_containing(self, pt: Point) -> list[tuple[int, dict[str, Any]]]:
        if self.tree is None:
            return []
        hits: list[tuple[int, dict[str, Any]]] = []
        for idx in self.tree.query(pt):
            i = int(idx)
            if self.geoms[i].covers(pt):
                hits.append((i, self.attrs[i]))
        return hits

    def query_nearest_excluded(
        self,
        pt: Point,
        exclude_indices: set[int],
        lat: float,
        limit: int = 3,
        max_deg: float = 1.5,
    ) -> list[dict[str, Any]]:
        if self.tree is None:
            return []
        buf = pt.buffer(max_deg)
        cand = [int(i) for i in self.tree.query(buf) if int(i) not in exclude_indices]
        scored: list[tuple[float, int]] = []
        for i in cand:
            d = self.geoms[i].distance(pt)
            scored.append((d, i))
        scored.sort(key=lambda x: x[0])
        results: list[dict[str, Any]] = []
        for d, i in scored[:limit]:
            results.append(
                {
                    "index": i,
                    "attrs": self.attrs[i],
                    "distance_km": deg_dist_to_km(d, lat),
                }
            )
        return results


@lru_cache(maxsize=1)
def _load_boundary_layers() -> dict[str, _SpatialLayer]:
    dm = resolve_datameet_dir()
    layers: dict[str, _SpatialLayer] = {}

    layers["states"] = _SpatialLayer(read_shapefile_polygons(dm / "States" / "Admin2.shp"))
    layers["districts"] = _SpatialLayer(
        read_shapefile_polygons(dm / "Districts" / "Census_2011" / "2011_Dist.shp")
    )

    pc_path = dm / "parliamentary-constituencies" / "india_pc_2019_simplified.geojson"
    pc_items: list[tuple[dict[str, Any], Polygon | MultiPolygon]] = []
    if pc_path.exists():
        gj = json.loads(pc_path.read_text(encoding="utf-8"))
        for feat in gj.get("features", []):
            g = shape(feat["geometry"])
            if not g.is_valid:
                g = g.buffer(0)
            if isinstance(g, (Polygon, MultiPolygon)) and not g.is_empty:
                pc_items.append((feat.get("properties", {}), g))
    layers["pcs"] = _SpatialLayer(pc_items)

    ac_raw = [
        (r, g)
        for r, g in read_shapefile_polygons(dm / "assembly-constituencies" / "India_AC.shp")
        if (r.get("AC_NAME") or "").strip() != ""
    ]
    layers["acs"] = _SpatialLayer(ac_raw)
    layers["soi_50k"] = _SpatialLayer(
        read_shapefile_polygons(dm / "Survey-of-India-Index-Maps" / "OSM_UTM_WGS84" / "OSM_50K_Index.shp")
    )

    div_items: list[tuple[dict[str, Any], Polygon | MultiPolygon]] = []
    div_dir = dm / "divisions"
    if div_dir.exists():
        for p in sorted(div_dir.glob("*.topo.json")):
            div_items.extend(read_topojson_polygons(p))
    layers["divisions"] = _SpatialLayer(div_items)
    return layers


@lru_cache(maxsize=1)
def _load_point_tables() -> dict[str, dict[str, Any]]:
    """Load lightweight NumPy coordinate arrays + metadata for fast proximity search."""
    osm_dir = resolve_osm_spine_dir()
    tables: dict[str, dict[str, Any]] = {}
    specs = [
        ("nh_trunk", osm_dir / "nh_trunk_corridors.parquet", ["ref", "name", "highway", "lat", "lon", "length_km"]),
        ("rail", osm_dir / "rail_corridors.parquet", ["name", "railway", "gauge", "electrified", "lat", "lon", "length_km"]),
        ("waterways", osm_dir / "waterways_major.parquet", ["name", "waterway", "lat", "lon"]),
        ("substations", osm_dir / "power_substations.parquet", ["name", "voltage", "lat", "lon"]),
        ("forests", osm_dir / "protected_forests.parquet", ["name", "kind", "lat", "lon"]),
        ("quarries", osm_dir / "quarries.parquet", ["name", "resource", "lat", "lon"]),
    ]
    for key, path, cols in specs:
        if not path.exists():
            continue
        tbl = pq.read_table(path, columns=cols)
        data = {c: tbl[c].to_pylist() for c in cols}
        data["lat_arr"] = np.asarray(data["lat"], dtype=np.float64)
        data["lon_arr"] = np.asarray(data["lon"], dtype=np.float64)
        tables[key] = data

    marga = resolve_margadata_dir()
    if marga and (marga / "hubs.parquet").exists():
        hcols = ["hub_type", "mode", "name", "operator", "iata", "lat", "lon"]
        tbl = pq.read_table(marga / "hubs.parquet", columns=hcols)
        data = {c: tbl[c].to_pylist() for c in hcols}
        data["lat_arr"] = np.asarray(data["lat"], dtype=np.float64)
        data["lon_arr"] = np.asarray(data["lon"], dtype=np.float64)
        tables["margagrid_hubs"] = data
    return tables


def _nearest_points(
    table: dict[str, Any] | None,
    lat: float,
    lon: float,
    radius_km: float,
    label_fields: list[str],
    limit: int = 3,
    require_nonempty: str | None = None,
) -> list[dict[str, Any]]:
    if not table:
        return []
    dlat = radius_km / 111.0
    dlon = radius_km / (111.0 * max(0.25, math.cos(math.radians(lat))))
    lat_arr = table["lat_arr"]
    lon_arr = table["lon_arr"]
    mask = (
        (lat_arr >= lat - dlat)
        & (lat_arr <= lat + dlat)
        & (lon_arr >= lon - dlon)
        & (lon_arr <= lon + dlon)
    )
    idxs = np.nonzero(mask)[0]
    if len(idxs) == 0:
        return []
    scored: list[tuple[float, int]] = []
    for i in idxs:
        ii = int(i)
        if require_nonempty:
            v = table[require_nonempty][ii]
            if not v or str(v).strip() == "":
                continue
        d = haversine_km(lat, lon, float(lat_arr[ii]), float(lon_arr[ii]))
        if d <= radius_km:
            scored.append((d, ii))
    scored.sort(key=lambda x: x[0])
    out: list[dict[str, Any]] = []
    seen_labels: set[str] = set()
    for d, ii in scored:
        rec = {f: table[f][ii] for f in label_fields}
        sig = "|".join(str(rec.get(f) or "") for f in label_fields[:2]).strip("|")
        if sig and sig in seen_labels:
            continue
        if sig:
            seen_labels.add(sig)
        rec["distance_km"] = round(d, 2)
        out.append(rec)
        if len(out) >= limit:
            break
    return out


def resolve_catchment(lat: float, lon: float, radius_km: float = 20.0) -> dict[str, Any]:
    """Resolve official catchments ('is_in'), excluded neighbors ('is_not_in'), and open-data gaps.

    Args:
        lat: Latitude in decimal degrees (WGS84), India roughly 6.0..37.6.
        lon: Longitude in decimal degrees (WGS84), India roughly 68.0..97.6.
        radius_km: Search radius in km for nearest OSM spine & MargaGrid infrastructure context.

    Returns:
        Structured dict with `is_in`, `is_not_in`, `missing_in_open_data`, `infrastructure_context`,
        `caveats`, and `sources`.
    """
    layers = _load_boundary_layers()
    pt = Point(lon, lat)

    # 1. State / UT
    st_hits = layers["states"].query_containing(pt)
    st_excl = {i for i, _ in st_hits}
    state_name = st_hits[0][1].get("ST_NM") if st_hits else None
    st_near = layers["states"].query_nearest_excluded(pt, st_excl, lat, limit=3, max_deg=1.0)
    near_states = [
        {"state": x["attrs"].get("ST_NM"), "distance_km": x["distance_km"]}
        for x in st_near
        if x["distance_km"] <= 60.0
    ]

    # 2. Census 2011 District
    dist_hits = layers["districts"].query_containing(pt)
    dist_excl = {i for i, _ in dist_hits}
    dist_rec = None
    coastal_note = None
    if dist_hits:
        a = dist_hits[0][1]
        dist_rec = {
            "district": a.get("DISTRICT"),
            "state_2011": a.get("ST_NM"),
            "census_code": a.get("censuscode"),
            "match_type": "exact_polygon",
            "vintage": "Census 2011",
        }
    else:
        near_d = layers["districts"].query_nearest_excluded(pt, set(), lat, limit=1, max_deg=0.15)
        if near_d and near_d[0]["distance_km"] <= 10.0:
            a = near_d[0]["attrs"]
            coastal_note = (
                f"Point lies {near_d[0]['distance_km']} km outside the 2011 Census district polygon "
                f"(nearest: {a.get('DISTRICT')}, {a.get('ST_NM')}) — typical of coastal reclamation, "
                "sea bridges, or coarse 2011 shoreline generalization."
            )
            dist_rec = {
                "district": None,
                "nearest_district": a.get("DISTRICT"),
                "nearest_state_2011": a.get("ST_NM"),
                "distance_to_shoreline_km": near_d[0]["distance_km"],
                "match_type": "outside_2011_shoreline_polygon",
                "vintage": "Census 2011",
            }
            dist_excl.add(near_d[0]["index"])

    dist_not_in = [
        {
            "district": x["attrs"].get("DISTRICT"),
            "state_2011": x["attrs"].get("ST_NM"),
            "distance_km": x["distance_km"],
        }
        for x in layers["districts"].query_nearest_excluded(pt, dist_excl, lat, limit=4, max_deg=1.2)
    ]

    # 3. Lok Sabha Parliamentary Constituency (2019)
    pc_hits = layers["pcs"].query_containing(pt)
    pc_excl = {i for i, _ in pc_hits}
    pc_rec = None
    if pc_hits:
        a = pc_hits[0][1]
        pc_rec = {
            "pc_name": a.get("pc_name"),
            "pc_no": a.get("pc_no"),
            "state": a.get("st_name"),
            "category": a.get("pc_category"),
            "wikidata_qid": a.get("wikidata_qid"),
            "vintage": "ECI 2019",
        }
    pc_not_in = [
        {
            "pc_name": x["attrs"].get("pc_name"),
            "state": x["attrs"].get("st_name"),
            "distance_km": x["distance_km"],
        }
        for x in layers["pcs"].query_nearest_excluded(pt, pc_excl, lat, limit=3, max_deg=1.2)
    ]

    # 4. Vidhan Sabha Assembly Constituency
    ac_hits = layers["acs"].query_containing(pt)
    ac_excl = {i for i, _ in ac_hits}
    ac_rec = None
    if ac_hits:
        a = ac_hits[0][1]
        ac_rec = {
            "ac_name": a.get("AC_NAME"),
            "ac_no": a.get("AC_NO"),
            "pc_name_in_ac_layer": a.get("PC_NAME"),
            "district_in_ac_layer": a.get("DIST_NAME"),
            "state": a.get("ST_NAME"),
            "delimitation_status": a.get("STATUS") or "unspecified",
        }
    ac_not_in = [
        {
            "ac_name": x["attrs"].get("AC_NAME"),
            "state": x["attrs"].get("ST_NAME"),
            "distance_km": x["distance_km"],
        }
        for x in layers["acs"].query_nearest_excluded(pt, ac_excl, lat, limit=3, max_deg=0.6)
    ]

    # 5. Administrative Division (16 states covered in DataMeet)
    div_hits = layers["divisions"].query_containing(pt)
    if div_hits:
        a = div_hits[0][1]
        div_rec: dict[str, Any] = {
            "division": a.get("division") or a.get("Division"),
            "state": a.get("st_nm"),
            "coverage_status": "resolved_from_datameet_divisions",
        }
    else:
        div_rec = {
            "division": None,
            "state": state_name,
            "coverage_status": (
                "missing_in_open_data — DataMeet divisions covers 16 states only; NOT guessed"
                if state_name
                else "outside_covered_division_polygons"
            ),
        }

    # 6. Survey of India 1:50,000 Toposheet
    soi_hits = layers["soi_50k"].query_containing(pt)
    soi_rec = None
    if soi_hits:
        a = soi_hits[0][1]
        soi_rec = {
            "sheet_no": a.get("SheetNo"),
            "utm_zone": a.get("UTM_Zone"),
            "sheet_250k": f"{a.get('Row', '')}{a.get('UTM_Zone', '')}{a.get('250K_Div', '')}",
            "scale": "1:50,000 (WGS84 OSM series)",
        }

    # 7. Infrastructure proximity context (OSM Spine + MargaGrid)
    tables = _load_point_tables()
    infra = {
        "search_radius_km": radius_km,
        "nearest_nh_corridors": _nearest_points(
            tables.get("nh_trunk"),
            lat,
            lon,
            radius_km,
            ["ref", "name", "highway"],
            limit=3,
            require_nonempty="ref",
        ),
        "nearest_rail_corridors": _nearest_points(
            tables.get("rail"),
            lat,
            lon,
            radius_km,
            ["name", "railway", "electrified", "gauge"],
            limit=3,
        ),
        "nearest_rail_hubs": _nearest_points(
            tables.get("margagrid_hubs"),
            lat,
            lon,
            radius_km,
            ["name", "operator", "hub_type", "iata"],
            limit=3,
            require_nonempty="name",
        ),
        "nearest_waterways": _nearest_points(
            tables.get("waterways"),
            lat,
            lon,
            radius_km,
            ["name", "waterway"],
            limit=3,
            require_nonempty="name",
        ),
        "nearest_substations": _nearest_points(
            tables.get("substations"),
            lat,
            lon,
            radius_km,
            ["name", "voltage"],
            limit=2,
        ),
        "nearest_protected_forests": _nearest_points(
            tables.get("forests"),
            lat,
            lon,
            max(radius_km, 25.0),
            ["name", "kind"],
            limit=2,
            require_nonempty="name",
        ),
    }

    # 8. Caveats & Official != Real World Flags
    caveats: list[str] = [
        "Official polygon != real-world jurisdiction: administrative boundaries change faster than open shapefiles, and on-ground agency responsibility (NHAI vs PWD vs municipal) often differs from map labels."
    ]
    if state_name and state_name in POST_2011_DISTRICT_VINTAGE_NOTES:
        caveats.append(f"District vintage ({state_name}): {POST_2011_DISTRICT_VINTAGE_NOTES[state_name]}")
    if coastal_note:
        caveats.append(coastal_note)
    if infra["nearest_protected_forests"] and infra["nearest_protected_forests"][0]["distance_km"] <= 10.0:
        pf = infra["nearest_protected_forests"][0]
        caveats.append(
            f"Protected-area proximity: {pf['name']} ({pf['kind']}) is ~{pf['distance_km']} km away — "
            "verify Eco-Sensitive Zone (ESZ) / Forest Dept clearance separately."
        )

    in_india_bbox = (6.0 <= lat <= 37.6) and (68.0 <= lon <= 97.6)

    return {
        "query": {"lat": round(lat, 6), "lon": round(lon, 6), "in_india_bbox": in_india_bbox},
        "official_not_real_world": True,
        "is_in": {
            "state": state_name,
            "district_census_2011": dist_rec,
            "parliamentary_constituency_2019": pc_rec,
            "assembly_constituency": ac_rec,
            "administrative_division": div_rec,
            "soi_50k_toposheet": soi_rec,
        },
        "is_not_in": {
            "adjacent_districts": dist_not_in,
            "adjacent_parliamentary_constituencies": pc_not_in,
            "adjacent_assembly_constituencies": ac_not_in,
            "nearby_other_states_within_60km": near_states,
        },
        "missing_in_open_data": MISSING_OPEN_DATA_LAYERS,
        "infrastructure_context": infra,
        "caveats": caveats,
        "sources": SNAPSHOT_METADATA,
    }
