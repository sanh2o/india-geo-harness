"""Tests for IndiaGeoHarness DEMs, OSM spine, symlinks, and catalog."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

MAIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(MAIN))

from geoharness.dem import sample_point, sample_transect


def test_symlinks_intact():
    base = MAIN / "base"
    assert base.is_dir()
    for p in base.iterdir():
        assert p.exists(), f"Broken symlink: {p}"


def test_copernicus_tile_counts():
    idx = json.loads(Path("./data/hydrodata/raw/dem_copernicus_index.json").read_text())
    assert idx["glo90"]["tile_count"] >= 390
    assert idx["glo30"]["tile_count"] >= 12


def test_elevation_sanity():
    # Mumbai coast / Aarey: ~0..150 m (GLO-30)
    mumbai = sample_point(19.15, 72.88)
    assert mumbai["source"] == "Copernicus_GLO30"
    assert 0 <= mumbai["elev_m"] <= 150

    # Mahabaleshwar / Western Ghats plateau: ~1100..1450 m
    mhab = sample_point(17.92, 73.66)
    assert mhab["source"] == "Copernicus_GLO30"
    assert 1000 <= mhab["elev_m"] <= 1450

    # Pune basin: ~520..620 m
    pune = sample_point(18.52, 73.85)
    assert pune["source"] == "Copernicus_GLO30"
    assert 500 <= pune["elev_m"] <= 650

    # Leh Ladakh (GLO-90): > 3000 m
    leh = sample_point(34.15, 77.58)
    assert leh["source"] == "Copernicus_GLO90"
    assert leh["elev_m"] >= 3000


def test_transect_physics():
    tr = sample_transect(18.92, 73.32, 18.88, 73.56, n_pts=60)
    assert 20.0 <= tr["total_km"] <= 35.0
    assert tr["max_elev_m"] > 500.0
    assert tr["max_overburden_m"] > 100.0
    assert tr["kwh_per_m3_surface_pipe"] > 1.5


def test_osm_spine_parquets():
    osm_dir = MAIN / "base" / "osm_spine"
    for name in [
        "rail_corridors",
        "nh_trunk_corridors",
        "power_substations",
        "waterways_major",
        "quarries",
        "protected_forests",
    ]:
        p = osm_dir / f"{name}.parquet"
        assert p.exists(), f"Missing {p}"
        df = pd.read_parquet(p)
        assert len(df) > 100, f"Too few rows in {name}: {len(df)}"


def test_catalog_and_web_assets():
    cat = json.loads((MAIN / "data" / "harness_catalog.json").read_text())
    assert len(cat["base_layers"]) >= 6
    assert len(cat["projects"]) >= 12
    assert (MAIN / "web" / "vendor" / "d3.v7.min.js").exists()
    assert (MAIN / "web" / "vendor" / "india_states.json").exists()
