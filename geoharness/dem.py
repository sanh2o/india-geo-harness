"""Unified local DEM sampling (Copernicus GLO-30 -> GLO-90 -> AWS Terrarium z7) and
transect physics (tunnel overburden, static head, Darcy-Weisbach pumping kWh/m^3).
"""
from __future__ import annotations

import math
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image
import rasterio
import requests

BASE_DIR = Path(__file__).resolve().parents[1] / "base"
GLO30_DIR = Path("./data/hydrodata/raw/dem_copernicus_glo30")
GLO90_DIR = Path("./data/hydrodata/raw/dem_copernicus_glo90")
TERRARIUM_Z7 = BASE_DIR / "dem_terrarium_z7"
GLO30_BASE = "https://copernicus-dem-30m.s3.amazonaws.com"


def _tile_name(res_code: str, lat: float, lon: float) -> str:
    ilat = int(math.floor(lat))
    ilon = int(math.floor(lon))
    ns = "N" if ilat >= 0 else "S"
    ew = "E" if ilon >= 0 else "W"
    return f"Copernicus_DSM_COG_{res_code}_{ns}{abs(ilat):02d}_00_{ew}{abs(ilon):03d}_00_DEM"


@lru_cache(maxsize=64)
def _open_raster(path_str: str):
    return rasterio.open(path_str)


def _sample_cog(tif_path: Path, lat: float, lon: float) -> float | None:
    ds = _open_raster(str(tif_path))
    row, col = ds.index(lon, lat)
    if row < 0 or col < 0 or row >= ds.height or col >= ds.width:
        return None
    val = float(ds.read(1, window=((row, row + 1), (col, col + 1)))[0, 0])
    if not math.isfinite(val) or val < -500.0 or val > 9000.0:
        return None
    return val


def _sample_terrarium_z7(lat: float, lon: float) -> float | None:
    if not TERRARIUM_Z7.exists():
        return None
    n = 1 << 7
    xt = int((lon + 180.0) / 360.0 * n)
    lat_r = math.radians(lat)
    yt = int((1.0 - math.asinh(math.tan(lat_r)) / math.pi) / 2.0 * n)
    p = TERRARIUM_Z7 / f"{xt}_{yt}.png"
    if not p.exists():
        p2 = TERRARIUM_Z7 / f"7_{xt}_{yt}.png"
        if not p2.exists():
            return None
        p = p2
    img = Image.open(p).convert("RGB")
    x_exact = (lon + 180.0) / 360.0 * n
    y_exact = (1.0 - math.asinh(math.tan(lat_r)) / math.pi) / 2.0 * n
    px = min(255, max(0, int((x_exact - xt) * 256)))
    py = min(255, max(0, int((y_exact - yt) * 256)))
    r, g, b = img.getpixel((px, py))
    return (r * 256.0 + g + b / 256.0) - 32768.0


def sample_point(lat: float, lon: float, res: str = "auto") -> dict:
    """Sample elevation (m) preferring local 30 m GLO-30 -> 90 m GLO-90 -> Terrarium z7."""
    if res in ("auto", "30m"):
        t30 = _tile_name("10", lat, lon)
        p30 = GLO30_DIR / f"{t30}.tif"
        if p30.exists():
            val = _sample_cog(p30, lat, lon)
            if val is not None:
                return {"lat": lat, "lon": lon, "elev_m": round(val, 2), "source": "Copernicus_GLO30", "res_m": 30, "tile": t30}
    if res in ("auto", "90m", "30m"):
        t90 = _tile_name("30", lat, lon)
        p90 = GLO90_DIR / f"{t90}.tif"
        if p90.exists():
            val = _sample_cog(p90, lat, lon)
            if val is not None:
                return {"lat": lat, "lon": lon, "elev_m": round(val, 2), "source": "Copernicus_GLO90", "res_m": 90, "tile": t90}
    tz7 = _sample_terrarium_z7(lat, lon)
    if tz7 is not None:
        return {"lat": lat, "lon": lon, "elev_m": round(tz7, 2), "source": "Terrarium_z7", "res_m": 1220, "tile": "z7"}
    return {"lat": lat, "lon": lon, "elev_m": None, "source": "missing", "res_m": None, "tile": None}


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2.0 * r * math.asin(min(1.0, math.sqrt(a)))


def sample_transect(
    lat1: float,
    lon1: float,
    lat2: float,
    lon2: float,
    n_pts: int = 160,
    res: str = "auto",
    pipe_diam_m: float = 2.0,
    flow_m3_s: float = 5.0,
    pump_eff: float = 0.78,
) -> dict:
    """Sample elevation transect and compute tunnel overburden + surface pipeline pumping kWh/m^3."""
    total_km = haversine_km(lat1, lon1, lat2, lon2)
    pts = []
    sources_used = set()
    for i in range(n_pts):
        f = i / max(1, n_pts - 1)
        la = lat1 + f * (lat2 - lat1)
        lo = lon1 + f * (lon2 - lon1)
        s = sample_point(la, lo, res=res)
        elev = s["elev_m"] if s["elev_m"] is not None else 0.0
        if s["source"] != "missing":
            sources_used.add(s["source"])
        pts.append({
            "dist_km": round(f * total_km, 3),
            "lat": round(la, 5),
            "lon": round(lo, 5),
            "elev_m": round(elev, 2),
        })

    elevs = np.array([p["elev_m"] for p in pts], dtype=float)
    diffs = np.diff(elevs)
    climb_m = float(np.sum(diffs[diffs > 0]))
    descent_m = float(np.sum(-diffs[diffs < 0]))
    e_start, e_end = float(elevs[0]), float(elevs[-1])
    e_max, e_min = float(np.max(elevs)), float(np.min(elevs))

    # Straight-line tunnel bore between portal elevations
    bore = np.linspace(e_start, e_end, n_pts)
    overburden = elevs - bore
    max_overburden_m = float(np.max(overburden))
    for i, p in enumerate(pts):
        p["bore_m"] = round(float(bore[i]), 2)
        p["overburden_m"] = round(float(overburden[i]), 2)

    # Pumping energy: static lift to highest crest above intake + Darcy-Weisbach friction (f=0.015)
    # 1 m water head = rho*g / (3.6e6 * eta) kWh/m^3
    static_lift_m = max(0.0, e_max - e_start)
    area = math.pi * (pipe_diam_m / 2.0) ** 2
    vel = flow_m3_s / area
    friction_f = 0.015
    length_m = total_km * 1000.0
    head_loss_m = friction_f * (length_m / pipe_diam_m) * (vel ** 2) / (2.0 * 9.81)
    kwh_per_m3_surface = (9810.0 * (static_lift_m + head_loss_m)) / (3.6e6 * pump_eff)

    tunnel_lift_m = max(0.0, e_end - e_start)
    kwh_per_m3_tunnel = (9810.0 * (tunnel_lift_m + head_loss_m)) / (3.6e6 * pump_eff)

    return {
        "total_km": round(total_km, 2),
        "n_pts": n_pts,
        "sources": sorted(sources_used),
        "start_elev_m": round(e_start, 1),
        "end_elev_m": round(e_end, 1),
        "min_elev_m": round(e_min, 1),
        "max_elev_m": round(e_max, 1),
        "total_climb_m": round(climb_m, 1),
        "total_descent_m": round(descent_m, 1),
        "max_overburden_m": round(max_overburden_m, 1),
        "surface_static_lift_m": round(static_lift_m, 1),
        "friction_head_m": round(head_loss_m, 1),
        "kwh_per_m3_surface_pipe": round(kwh_per_m3_surface, 3),
        "kwh_per_m3_tunnel": round(kwh_per_m3_tunnel, 3),
        "gravity_feasible_tunnel": e_start >= e_end + head_loss_m,
        "points": pts,
    }


def fetch_glo30_bbox(min_lat: float, min_lon: float, max_lat: float, max_lon: float) -> dict:
    """Download any missing 1x1 deg Copernicus GLO-30 tiles covering bbox into hydrodata."""
    GLO30_DIR.mkdir(parents=True, exist_ok=True)
    lat0, lat1 = int(math.floor(min_lat)), int(math.floor(max_lat))
    lon0, lon1 = int(math.floor(min_lon)), int(math.floor(max_lon))
    wanted = [_tile_name("10", la, lo) for la in range(lat0, lat1 + 1) for lo in range(lon0, lon1 + 1)]
    r = requests.get(f"{GLO30_BASE}/tileList.txt", timeout=30)
    r.raise_for_status()
    avail = {line.strip().rstrip("/") for line in r.text.splitlines() if line.strip()}
    targets = [t for t in wanted if t in avail]

    def _dl(t: str):
        out = GLO30_DIR / f"{t}.tif"
        if out.exists() and out.stat().st_size > 10_000:
            return t, "cached"
        tmp = GLO30_DIR / f"{t}.tif.tmp"
        url = f"{GLO30_BASE}/{t}/{t}.tif"
        with requests.get(url, stream=True, timeout=60) as resp:
            resp.raise_for_status()
            with tmp.open("wb") as f:
                for chunk in resp.iter_content(chunk_size=1 << 16):
                    if chunk:
                        f.write(chunk)
        tmp.replace(out)
        return t, "downloaded"

    res = {}
    with ThreadPoolExecutor(max_workers=6) as ex:
        futs = [ex.submit(_dl, t) for t in targets]
        for f in as_completed(futs):
            t, st = f.result()
            res[t] = st
    return {"requested": wanted, "available_tiles": targets, "results": res}
