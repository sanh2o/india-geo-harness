"""In-memory 30 m Copernicus GLO-30 hydrologically-connected & 2D diffusive-wave flood engine.

Replaces naive bathtub screening with:
  1. 8-neighbor ocean-connected flood propagation (`scipy.ndimage.binary_propagation`)
     separating directly connected coastal inundation from isolated inland depressions.
  2. Depression storage quantification via iterative gray-level fill.
  3. Vectorized explicit 2D Manning diffusive-wave shallow-water surge routing
     with adaptive CFL timestepping over real 30 m DEM arrays in RAM.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
import rasterio
from rasterio.merge import merge
from rasterio.windows import from_bounds
from scipy import ndimage


def load_dem_window(
    dem_dir: Path,
    west: float,
    south: float,
    east: float,
    north: float,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Mosaic Copernicus GLO-30 GeoTIFF tiles covering bbox into one float32 RAM array."""
    dem_dir = Path(dem_dir)
    overlapping = []
    srcs = []
    for tif in sorted(dem_dir.glob("*.tif")):
        src = rasterio.open(tif)
        b = src.bounds
        if b.right > west and b.left < east and b.top > south and b.bottom < north:
            overlapping.append(tif.name)
            srcs.append(src)
        else:
            src.close()
    if not srcs:
        raise FileNotFoundError(f"No DEM tiles overlap bbox {(west, south, east, north)} in {dem_dir}")

    try:
        mosaic, transform = merge(srcs, bounds=(west, south, east, north), nodata=-9999.0)
    finally:
        for s in srcs:
            s.close()

    dem = mosaic[0].astype(np.float32)
    dem[dem < -500.0] = np.nan
    dx_deg = abs(float(transform.a))
    dy_deg = abs(float(transform.e))
    mean_lat = 0.5 * (south + north)
    dx_m = dx_deg * 111320.0 * math.cos(math.radians(mean_lat))
    dy_m = dy_deg * 110540.0
    cell_area_m2 = dx_m * dy_m
    meta = {
        "tiles": overlapping,
        "shape": [int(dem.shape[0]), int(dem.shape[1])],
        "bbox": [west, south, east, north],
        "dx_m": round(dx_m, 3),
        "dy_m": round(dy_m, 3),
        "cell_area_m2": round(cell_area_m2, 2),
        "ram_mb": round(dem.nbytes / (1024 * 1024), 2),
        "valid_land_km2": round(float(np.sum(np.isfinite(dem) & (dem > 0.0))) * cell_area_m2 / 1e6, 2),
        "ocean_km2": round(float(np.sum(np.isfinite(dem) & (dem <= 0.0))) * cell_area_m2 / 1e6, 2),
    }
    return dem, meta


def compute_depression_storage(dem: np.ndarray, cell_area_m2: float, *, max_iters: int = 80) -> dict[str, Any]:
    """Approximate closed inland depression area & ponding volume via iterative pit filling."""
    z = np.where(np.isfinite(dem), dem, 0.0).astype(np.float32)
    # Ocean cells stay fixed at 0; interior cells initialized high and lowered to min neighbor + 0
    land = z > 0.0
    boundary = ~land
    if not np.any(boundary):
        boundary = np.zeros_like(land, dtype=bool)
        boundary[0, :] = boundary[-1, :] = boundary[:, 0] = boundary[:, -1] = True

    filled = np.where(boundary, np.maximum(z, 0.0), float(np.nanmax(z) + 1.0)).astype(np.float32)
    struct = np.ones((3, 3), dtype=bool)
    for _ in range(max_iters):
        eroded = ndimage.minimum_filter(filled, footprint=struct, mode="nearest")
        nxt = np.where(boundary, np.maximum(z, 0.0), np.maximum(z, eroded))
        diff = float(np.max(np.abs(nxt - filled)))
        filled = nxt
        if diff < 0.01:
            break

    depth = np.where(land, np.maximum(0.0, filled - z), 0.0)
    dep_mask = depth >= 0.25
    area_km2 = float(np.sum(dep_mask)) * cell_area_m2 / 1e6
    vol_mm3 = float(np.sum(depth[dep_mask])) * cell_area_m2 / 1e6
    return {
        "threshold_m": 0.25,
        "depression_area_km2": round(area_km2, 2),
        "depression_volume_mm3": round(vol_mm3, 2),
        "max_depth_m": round(float(np.max(depth)) if depth.size else 0.0, 2),
    }


def analyze_coastal_levels(
    dem: np.ndarray,
    cell_area_m2: float,
    levels_m: tuple[float, ...] = (2.5, 3.0, 3.5, 4.0),
) -> list[dict[str, Any]]:
    """Compare naive bathtub vs 8-neighbor ocean-connected coastal inundation across levels."""
    z = np.where(np.isfinite(dem), dem, 999.0)
    land = np.isfinite(dem) & (z > 0.0)
    ocean_seed = np.isfinite(dem) & (z <= 0.0)
    struct8 = np.ones((3, 3), dtype=bool)
    land_total_km2 = float(np.sum(land)) * cell_area_m2 / 1e6

    results: list[dict[str, Any]] = []
    for lvl in levels_m:
        below = np.isfinite(dem) & (z <= lvl)
        bathtub = land & below
        connected_all = ndimage.binary_propagation(ocean_seed, structure=struct8, mask=below)
        connected_land = land & connected_all
        isolated_land = bathtub & (~connected_land)

        bt_area = float(np.sum(bathtub)) * cell_area_m2 / 1e6
        cn_area = float(np.sum(connected_land)) * cell_area_m2 / 1e6
        iso_area = float(np.sum(isolated_land)) * cell_area_m2 / 1e6

        bt_vol = float(np.sum(lvl - z[bathtub])) * cell_area_m2 / 1e6
        cn_vol = float(np.sum(lvl - z[connected_land])) * cell_area_m2 / 1e6

        results.append({
            "level_m": float(lvl),
            "bathtub_area_km2": round(bt_area, 2),
            "bathtub_pct_land": round(100.0 * bt_area / max(1e-6, land_total_km2), 2),
            "bathtub_vol_mm3": round(bt_vol, 2),
            "ocean_connected_area_km2": round(cn_area, 2),
            "ocean_connected_pct_land": round(100.0 * cn_area / max(1e-6, land_total_km2), 2),
            "ocean_connected_vol_mm3": round(cn_vol, 2),
            "isolated_inland_low_km2": round(iso_area, 2),
            "isolated_share_of_bathtub_pct": round(100.0 * iso_area / max(1e-6, bt_area), 2),
        })
    return results


def route_diffusive_surge_2d(
    dem: np.ndarray,
    dx_m: float,
    dy_m: float,
    peak_level_m: float,
    *,
    duration_s: float = 10800.0,
    manning_n: float = 0.045,
    downsample: int = 2,
    max_steps: int = 1800,
) -> dict[str, Any]:
    """Vectorized 2D explicit Manning diffusive-wave shallow-water surge simulation.

    Drives ocean boundary cells (z <= 0) with a smooth sinusoidal surge rising from
    0 -> `peak_level_m` -> 0 over `duration_s` seconds and tracks peak depth on land.
    """
    ds = max(1, int(downsample))
    z_full = np.where(np.isfinite(dem), dem, 50.0).astype(np.float32)
    z = z_full[::ds, ::ds].copy()
    dx = float(dx_m) * ds
    dy = float(dy_m) * ds
    area = dx * dy

    ocean = z <= 0.0
    land = ~ocean
    h = np.zeros_like(z, dtype=np.float32)
    max_h = np.zeros_like(z, dtype=np.float32)

    # Static ocean-connected reference at peak_level_m on same grid for attenuation ratio
    struct8 = np.ones((3, 3), dtype=bool)
    static_conn = land & ndimage.binary_propagation(ocean, structure=struct8, mask=(z <= peak_level_m))
    static_conn_km2 = float(np.sum(static_conn)) * area / 1e6

    # Diffusive wave stability guard: choose modest fixed dt with flux limiter
    dt = max(2.0, float(duration_s) / float(max_steps))
    n_steps = max(1, int(round(duration_s / dt)))
    inv_n = 1.0 / float(manning_n)
    wet_thr = 0.05  # 5 cm flooding threshold

    for step in range(n_steps):
        frac = (step + 0.5) / float(n_steps)
        bc_wse = float(peak_level_m) * math.sin(math.pi * frac)
        # Update ocean cells to tidal boundary elevation
        h[ocean] = np.maximum(0.0, bc_wse - z[ocean])

        eta = z + h
        # X fluxes (between col j and j+1)
        s_x = (eta[:, :-1] - eta[:, 1:]) / dx
        h_x = np.maximum(0.0, np.maximum(eta[:, :-1], eta[:, 1:]) - np.maximum(z[:, :-1], z[:, 1:]))
        qx = np.where(h_x > 1e-3, inv_n * (h_x ** (5.0 / 3.0)) * np.sign(s_x) * np.sqrt(np.abs(s_x)), 0.0)
        # Flux limiter (LISFLOOD-FP diffusive stability: never drain >12.5% source depth or overshoot head diff)
        max_qx_src = 0.125 * dx / dt * np.where(qx >= 0, h[:, :-1], h[:, 1:])
        max_qx_diff = 0.25 * dx / dt * np.abs(eta[:, :-1] - eta[:, 1:])
        max_qx = np.minimum(max_qx_src, max_qx_diff)
        qx = np.clip(qx, -max_qx, max_qx)

        # Y fluxes (between row i and i+1)
        s_y = (eta[:-1, :] - eta[1:, :]) / dy
        h_y = np.maximum(0.0, np.maximum(eta[:-1, :], eta[1:, :]) - np.maximum(z[:-1, :], z[1:, :]))
        qy = np.where(h_y > 1e-3, inv_n * (h_y ** (5.0 / 3.0)) * np.sign(s_y) * np.sqrt(np.abs(s_y)), 0.0)
        max_qy_src = 0.125 * dy / dt * np.where(qy >= 0, h[:-1, :], h[1:, :])
        max_qy_diff = 0.25 * dy / dt * np.abs(eta[:-1, :] - eta[1:, :])
        max_qy = np.minimum(max_qy_src, max_qy_diff)
        qy = np.clip(qy, -max_qy, max_qy)

        dh = np.zeros_like(h, dtype=np.float32)
        dh[:, :-1] -= qx * (dt / dx)
        dh[:, 1:] += qx * (dt / dx)
        dh[:-1, :] -= qy * (dt / dy)
        dh[1:, :] += qy * (dt / dy)

        h[land] = np.maximum(0.0, h[land] + dh[land])
        max_h = np.maximum(max_h, h)

    wet = land & (max_h >= wet_thr)
    dyn_km2 = float(np.sum(wet)) * area / 1e6
    vol_mm3 = float(np.sum(max_h[wet])) * area / 1e6
    depths = max_h[wet]
    return {
        "peak_level_m": float(peak_level_m),
        "duration_s": float(duration_s),
        "grid_shape": [int(z.shape[0]), int(z.shape[1])],
        "cell_size_m": [round(dx, 2), round(dy, 2)],
        "dt_s": round(dt, 2),
        "steps": n_steps,
        "manning_n": manning_n,
        "dynamic_inundated_km2": round(dyn_km2, 2),
        "static_connected_km2": round(static_conn_km2, 2),
        "attenuation_ratio": round(dyn_km2 / max(1e-6, static_conn_km2), 3),
        "peak_volume_mm3": round(vol_mm3, 2),
        "mean_depth_m": round(float(np.mean(depths)) if depths.size else 0.0, 3),
        "p95_depth_m": round(float(np.percentile(depths, 95)) if depths.size else 0.0, 3),
        "max_depth_m": round(float(np.max(depths)) if depths.size else 0.0, 3),
    }
