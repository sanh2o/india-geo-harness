#!/usr/bin/env python3
"""Run real 30 m Copernicus GLO-30 hydrologically-connected & 2D diffusive-wave surge analysis for Greater Mumbai."""
from __future__ import annotations

from contextlib import nullcontext
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import time

MAIN_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(MAIN_DIR))

try:
    from compute_yield import urgent_compute_claim  # type: ignore[import-not-found]
except ImportError:
    def urgent_compute_claim(*_args, **_kwargs):
        return nullcontext()

from geoharness.hydro2d import (  # noqa: E402
    analyze_coastal_levels,
    compute_depression_storage,
    load_dem_window,
    route_diffusive_surge_2d,
)

DEM_DIR = Path(os.environ.get("IGH_DEM_GLO30_DIR", "data/dem_copernicus_glo30"))
OUT_JSON = MAIN_DIR / "data" / "hydro2d_mumbai_glo30.json"
OUT_MD = MAIN_DIR / "docs" / "HYDRO2D_G30_REPORT.md"


def main() -> int:
    t0 = time.monotonic()
    with urgent_compute_claim("IndiaGeoHarness", ttl_min=20, reason="30m GLO-30 Mumbai 2D hydro solver"):
        dem, meta = load_dem_window(DEM_DIR, west=72.77, south=18.88, east=73.02, north=19.32)
        dep = compute_depression_storage(dem, meta["cell_area_m2"])
        levels = analyze_coastal_levels(dem, meta["cell_area_m2"], levels_m=(2.5, 3.0, 3.5, 4.0))
        surge_25 = route_diffusive_surge_2d(
            dem, meta["dx_m"], meta["dy_m"], peak_level_m=2.5, duration_s=10800.0, downsample=2, max_steps=1200
        )
        surge_35 = route_diffusive_surge_2d(
            dem, meta["dx_m"], meta["dy_m"], peak_level_m=3.5, duration_s=10800.0, downsample=2, max_steps=1200
        )

    elapsed = round(time.monotonic() - t0, 2)
    report = {
        "schema_version": "1.0",
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "elapsed_s": elapsed,
        "region": "Greater Mumbai (18.88-19.32 N, 72.77-73.02 E)",
        "dem_meta": meta,
        "depression_storage": dep,
        "static_vs_connected_levels": levels,
        "diffusive_wave_2d": [surge_25, surge_35],
        "disclaimer": "Copernicus GLO-30 DSM screening hydrology (excludes seawalls, flap gates, and urban drains). Not an operational flood-warning product.",
    }
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_MD.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Greater Mumbai 30 m GLO-30 Hydrologically-Connected & 2D Diffusive-Wave Flood Report",
        "",
        f"> {report['disclaimer']}",
        "",
        f"_Generated {report['generated_at']} in **{elapsed}s** over `{meta['shape'][0]}×{meta['shape'][1]}` real 30 m pixels ({meta['ram_mb']} MB float32 DEM array, `{meta['valid_land_km2']} km²` land)._",
        "",
        "## Bathtub vs. Ocean-Connected Coastal Inundation",
        "",
        "| Water level | Bathtub (km²) | Ocean-connected (km²) | Isolated inland low (km²) | Isolated share |",
        "|---:|---:|---:|---:|---:|",
    ]
    for r in levels:
        md.append(
            f"| +{r['level_m']:.1f} m | {r['bathtub_area_km2']:.2f} | "
            f"{r['ocean_connected_area_km2']:.2f} | {r['isolated_inland_low_km2']:.2f} | "
            f"{r['isolated_share_of_bathtub_pct']:.1f}% |"
        )
    md.extend([
        "",
        "## 2D Explicit Manning Diffusive-Wave Surge (3-hr sinusoidal tide, `n=0.045`)",
        "",
        "| Peak surge | Dynamic wet (km²) | Static connected (km²) | Attenuation ratio | Mean / p95 / Max depth (m) |",
        "|---:|---:|---:|---:|---:|",
    ])
    for s in report["diffusive_wave_2d"]:
        md.append(
            f"| +{s['peak_level_m']:.1f} m | {s['dynamic_inundated_km2']:.2f} | "
            f"{s['static_connected_km2']:.2f} | {s['attenuation_ratio']:.3f} | "
            f"{s['mean_depth_m']:.2f} / {s['p95_depth_m']:.2f} / {s['max_depth_m']:.2f} |"
        )
    md.extend([
        "",
        "## Closed Inland Depressions (`depth >= 0.25 m`)",
        f"- **Area:** `{dep['depression_area_km2']:.2f} km²` · **Ponding volume:** `{dep['depression_volume_mm3']:.2f} Mm³` · **Max depth:** `{dep['max_depth_m']:.2f} m`",
        "",
    ])
    OUT_MD.write_text("\n".join(md), encoding="utf-8")
    print(f"Wrote {OUT_JSON} and {OUT_MD} ({elapsed}s)")
    print("  shape:", meta["shape"], "land_km2:", meta["valid_land_km2"])
    for r in levels:
        print(f"  +{r['level_m']:.1f}m: bathtub={r['bathtub_area_km2']} conn={r['ocean_connected_area_km2']} iso={r['isolated_inland_low_km2']} km2")
    for s in report["diffusive_wave_2d"]:
        print(f"  2D +{s['peak_level_m']:.1f}m: dyn={s['dynamic_inundated_km2']} static={s['static_connected_km2']} ratio={s['attenuation_ratio']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
