"""Tests for 30 m hydrologically-connected & 2D diffusive-wave flood engine."""
from __future__ import annotations

import numpy as np

from geoharness.hydro2d import (
    analyze_coastal_levels,
    compute_depression_storage,
    route_diffusive_surge_2d,
)


def _synthetic_coastal_dem() -> np.ndarray:
    """Ocean on left (x<5), coastal plain (1 m), ridge/seawall (6 m) at x=12, protected inland basin (1 m)."""
    dem = np.full((24, 24), 4.0, dtype=np.float32)
    dem[:, :5] = -2.0       # ocean
    dem[:, 5:12] = 1.0      # exposed coastal plain
    dem[:, 12:14] = 6.0     # seawall/ridge
    dem[6:18, 14:21] = 1.0  # protected low inland pocket
    return dem


def test_ocean_connected_excludes_protected_inland_pocket() -> None:
    dem = _synthetic_coastal_dem()
    cell_area = 30.0 * 30.0
    res = analyze_coastal_levels(dem, cell_area, levels_m=(2.5,))[0]
    assert res["bathtub_area_km2"] > res["ocean_connected_area_km2"]
    assert res["isolated_inland_low_km2"] > 0.0
    expected_iso = 12 * 7 * cell_area / 1e6
    assert abs(res["isolated_inland_low_km2"] - round(expected_iso, 2)) <= 0.02


def test_depression_storage_detects_inland_basin() -> None:
    dem = _synthetic_coastal_dem()
    dep = compute_depression_storage(dem, 30.0 * 30.0)
    assert dep["depression_area_km2"] > 0.0
    assert dep["depression_volume_mm3"] > 0.0
    assert dep["max_depth_m"] >= 2.5


def test_diffusive_wave_2d_stable_and_attenuated() -> None:
    dem = _synthetic_coastal_dem()
    s = route_diffusive_surge_2d(dem, 30.0, 30.0, peak_level_m=2.5, duration_s=3600.0, downsample=1, max_steps=400)
    assert s["dynamic_inundated_km2"] > 0.0
    assert s["dynamic_inundated_km2"] <= s["static_connected_km2"] * 1.05
    assert s["mean_depth_m"] >= 0.0
    assert s["max_depth_m"] <= 2.6
