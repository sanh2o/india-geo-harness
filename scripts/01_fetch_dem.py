#!/usr/bin/env python3
"""Download 100% India Copernicus GLO-90 (90m) + Western Ghats/Mumbai GLO-30 (30m) COGs,
build spatial tile index, and compile a lightweight Pan-India 0.04 deg (~4.4 km) raster.
"""
from __future__ import annotations

import base64
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import numpy as np
import rasterio
import requests
from shapely.geometry import box, shape
from shapely.ops import unary_union
from shapely.prepared import prep

HYDRO_RAW = Path("./data/hydrodata/raw")
GLO90_DIR = HYDRO_RAW / "dem_copernicus_glo90"
GLO30_DIR = HYDRO_RAW / "dem_copernicus_glo30"
INDEX_PATH = HYDRO_RAW / "dem_copernicus_index.json"
INDIA_GEO = HYDRO_RAW / "datameet_maps" / "Country" / "india-composite.geojson"
OUT_GRID = Path("./data/india_dem_4km.json")

GLO90_BASE = "https://copernicus-dem-90m.s3.amazonaws.com"
GLO30_BASE = "https://copernicus-dem-30m.s3.amazonaws.com"
TILE_RE = re.compile(r"Copernicus_DSM_COG_(10|30)_([NS])(\d{2})_00_([EW])(\d{3})_00_DEM")


def parse_tile_coords(tile_name: str) -> tuple[int, int] | None:
    m = TILE_RE.match(tile_name.strip())
    if not m:
        return None
    _, ns, lat_s, ew, lon_s = m.groups()
    lat = int(lat_s) * (1 if ns == "N" else -1)
    lon = int(lon_s) * (1 if ew == "E" else -1)
    return lat, lon


def build_india_mask():
    gj = json.loads(INDIA_GEO.read_text())
    geoms = [shape(f["geometry"]) for f in gj["features"]] if gj.get("type") == "FeatureCollection" else [shape(gj["geometry"])]
    india_poly = unary_union(geoms).buffer(0.30)
    # Explicitly include Andaman & Nicobar and Lakshadweep island groups
    islands = unary_union([box(91.8, 6.5, 94.5, 14.0), box(71.4, 8.0, 74.2, 12.5)])
    return prep(unary_union([india_poly, islands])), prep(unary_union(geoms).buffer(0.08))


def fetch_tile_list(url: str) -> list[str]:
    r = requests.get(url, timeout=30)
    r.raise_for_status()
    return [line.strip().rstrip("/") for line in r.text.splitlines() if line.strip()]


def download_tile(base_url: str, tile_name: str, out_dir: Path) -> tuple[str, bool, str]:
    out_path = out_dir / f"{tile_name}.tif"
    if out_path.exists() and out_path.stat().st_size > 10_000:
        return tile_name, True, "cached"
    url = f"{base_url}/{tile_name}/{tile_name}.tif"
    tmp = out_dir / f"{tile_name}.tif.tmp"
    for attempt in range(3):
        try:
            with requests.get(url, stream=True, timeout=45) as r:
                if r.status_code == 404:
                    return tile_name, False, "404"
                r.raise_for_status()
                with tmp.open("wb") as f:
                    for chunk in r.iter_content(chunk_size=1 << 16):
                        if chunk:
                            f.write(chunk)
            if tmp.stat().st_size < 10_000:
                raise RuntimeError("truncated tif")
            tmp.replace(out_path)
            return tile_name, True, "downloaded"
        except Exception as exc:
            if tmp.exists():
                tmp.unlink(missing_ok=True)
            if attempt == 2:
                return tile_name, False, str(exc)
            time.sleep(1.0 + attempt)
    return tile_name, False, "failed"


def compile_pan_india_4km(glo90_tiles: list[str], mask_strict) -> dict:
    # 0.04 deg (~4.4 km) grid covering India 6.0N..37.6N, 68.0E..97.6E
    lat_min, lat_max = 6.0, 37.6
    lon_min, lon_max = 68.0, 97.6
    step = 0.04
    n_rows = int(round((lat_max - lat_min) / step))  # 790 (top-down: lat_max -> lat_min)
    n_cols = int(round((lon_max - lon_min) / step))  # 740
    grid = np.full((n_rows, n_cols), -32768, dtype=np.int16)

    for tile in glo90_tiles:
        coords = parse_tile_coords(tile)
        if not coords:
            continue
        t_lat, t_lon = coords
        p = GLO90_DIR / f"{tile}.tif"
        if not p.exists():
            continue
        with rasterio.open(p) as ds:
            arr = ds.read(1)
            h, w = arr.shape
            # Compute target grid indices inside [t_lat, t_lat+1] x [t_lon, t_lon+1]
            c0 = max(0, int(np.floor((t_lon - lon_min) / step)))
            c1 = min(n_cols, int(np.ceil((t_lon + 1.0 - lon_min) / step)))
            r0 = max(0, int(np.floor((lat_max - (t_lat + 1.0)) / step)))
            r1 = min(n_rows, int(np.ceil((lat_max - t_lat) / step)))
            for r in range(r0, r1):
                lat_c = lat_max - (r + 0.5) * step
                if not (t_lat <= lat_c < t_lat + 1.0):
                    continue
                py = min(h - 1, max(0, int(round((t_lat + 1.0 - lat_c) * h))))
                for c in range(c0, c1):
                    lon_c = lon_min + (c + 0.5) * step
                    if not (t_lon <= lon_c < t_lon + 1.0):
                        continue
                    px = min(w - 1, max(0, int(round((lon_c - t_lon) * w))))
                    val = float(arr[py, px])
                    if np.isfinite(val) and -500.0 <= val <= 9000.0:
                        grid[r, c] = int(round(val))

    valid_vals = grid[grid > -32768]
    raw_b64 = base64.b64encode(grid.tobytes()).decode("ascii")
    payload = {
        "source": "Copernicus DEM GLO-90 (90m COG resampled to 0.04 deg ~4.4 km)",
        "lat_min": lat_min,
        "lat_max": lat_max,
        "lon_min": lon_min,
        "lon_max": lon_max,
        "step_deg": step,
        "rows": n_rows,
        "cols": n_cols,
        "nodata": -32768,
        "min_elev_m": int(valid_vals.min()) if len(valid_vals) else 0,
        "max_elev_m": int(valid_vals.max()) if len(valid_vals) else 0,
        "valid_cells": int(len(valid_vals)),
        "dtype": "int16_le_b64",
        "data_b64": raw_b64,
    }
    OUT_GRID.parent.mkdir(parents=True, exist_ok=True)
    OUT_GRID.write_text(json.dumps(payload))
    return {
        "path": str(OUT_GRID),
        "rows": n_rows,
        "cols": n_cols,
        "valid_cells": payload["valid_cells"],
        "min_elev_m": payload["min_elev_m"],
        "max_elev_m": payload["max_elev_m"],
        "size_bytes": OUT_GRID.stat().st_size,
    }


def main():
    GLO90_DIR.mkdir(parents=True, exist_ok=True)
    GLO30_DIR.mkdir(parents=True, exist_ok=True)

    mask_buffered, mask_strict = build_india_mask()
    all_90 = fetch_tile_list(f"{GLO90_BASE}/tileList.txt")
    all_30 = fetch_tile_list(f"{GLO30_BASE}/tileList.txt")

    india_90 = []
    for t in all_90:
        c = parse_tile_coords(t)
        if not c:
            continue
        lat, lon = c
        if mask_buffered.intersects(box(lon, lat, lon + 1.0, lat + 1.0)):
            india_90.append(t)

    # Priority 30m Western Ghats / Mumbai-Konkan-Pune-Marathwada corridor pack
    # Covers 16N..20N, 72E..76E (all tiles available in GLO-30 tileList)
    wg_30 = []
    for t in all_30:
        c = parse_tile_coords(t)
        if not c:
            continue
        lat, lon = c
        if 16 <= lat <= 20 and 72 <= lon <= 75:
            wg_30.append(t)

    print(f"Selected {len(india_90)} India GLO-90 tiles and {len(wg_30)} Western Ghats/Mumbai GLO-30 tiles")

    def run_batch(base_url, tiles, out_dir, workers=16):
        ok_list, fail_list = [], []
        cached = dl = 0
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = [ex.submit(download_tile, base_url, t, out_dir) for t in tiles]
            for fut in as_completed(futs):
                t, ok, msg = fut.result()
                if ok:
                    ok_list.append(t)
                    if msg == "cached":
                        cached += 1
                    else:
                        dl += 1
                else:
                    fail_list.append((t, msg))
        return sorted(ok_list), fail_list, cached, dl

    t0 = time.time()
    ok90, fail90, c90, d90 = run_batch(GLO90_BASE, india_90, GLO90_DIR, workers=16)
    print(f"GLO-90 done in {time.time()-t0:.1f}s: ok={len(ok90)} (cached={c90}, downloaded={d90}), fail={len(fail90)}")
    if fail90:
        print("GLO-90 failures:", fail90[:10])

    t1 = time.time()
    ok30, fail30, c30, d30 = run_batch(GLO30_BASE, wg_30, GLO30_DIR, workers=10)
    print(f"GLO-30 done in {time.time()-t1:.1f}s: ok={len(ok30)} (cached={c30}, downloaded={d30}), fail={len(fail30)}")
    if fail30:
        print("GLO-30 failures:", fail30[:10])

    grid_info = compile_pan_india_4km(ok90, mask_strict)
    print("Compiled 4km grid:", grid_info)

    idx = {
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "glo90": {
            "dir": str(GLO90_DIR),
            "base_url": GLO90_BASE,
            "tile_count": len(ok90),
            "tiles": ok90,
        },
        "glo30": {
            "dir": str(GLO30_DIR),
            "base_url": GLO30_BASE,
            "tile_count": len(ok30),
            "tiles": ok30,
            "available_india_tiles": len([t for t in all_30 if (c := parse_tile_coords(t)) and mask_buffered.intersects(box(c[1], c[0], c[1]+1, c[0]+1))]),
        },
        "grid_4km": grid_info,
    }
    INDEX_PATH.write_text(json.dumps(idx, indent=2))
    print(f"Saved index to {INDEX_PATH}")


if __name__ == "__main__":
    main()
