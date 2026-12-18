#!/usr/bin/env python3
"""Build non-destructive IndiaGeoHarness catalog + precomputed 30m/90m counterfactual transects."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from geoharness.dem import sample_transect

ROOT = Path(".")
HYDRO = Path("./data/hydrodata")


def dir_size_mb(p: Path) -> float:
    if not p.exists():
        return 0.0
    if p.is_file():
        return round(p.stat().st_size / (1024 * 1024), 2)
    total = sum(f.stat().st_size for f in p.rglob("*") if f.is_file())
    return round(total / (1024 * 1024), 1)


def main() -> None:
    dem_idx = json.loads((HYDRO / "raw" / "dem_copernicus_index.json").read_text())
    osm_sum = json.loads((HYDRO / "derived" / "osm_spine" / "osm_spine_summary.json").read_text())

    base_layers = [
        {
            "id": "copernicus_glo90",
            "name": "Copernicus DEM GLO-90 (Pan-India)",
            "resolution": "90 m (3 arcsec COG)",
            "coverage": f"100% India ({dem_idx['glo90']['tile_count']} tiles, 1°×1°)",
            "local_path": "~/hydrodata/raw/dem_copernicus_glo90",
            "symlink": "main/base/dem_copernicus_glo90",
            "size_mb": dir_size_mb(HYDRO / "raw" / "dem_copernicus_glo90"),
            "status": "ready",
        },
        {
            "id": "copernicus_glo30",
            "name": "Copernicus DEM GLO-30 (Corridor Pack + On-Demand)",
            "resolution": "30 m (1 arcsec COG)",
            "coverage": f"Western Ghats / Mumbai–Pune ({dem_idx['glo30']['tile_count']} local; {dem_idx['glo30']['available_india_tiles']} S3 tiles available)",
            "local_path": "~/hydrodata/raw/dem_copernicus_glo30",
            "symlink": "main/base/dem_copernicus_glo30",
            "size_mb": dir_size_mb(HYDRO / "raw" / "dem_copernicus_glo30"),
            "status": "ready",
        },
        {
            "id": "terrarium_z7",
            "name": "AWS Terrarium DEM Tiles (z7)",
            "resolution": "~1.2 km web tiles",
            "coverage": "Pan-India (143 tiles)",
            "local_path": "~/projects/TeraIndia/main/base/dem_terrarium_z7",
            "symlink": "main/base/dem_terrarium_z7",
            "size_mb": dir_size_mb(Path("./data/dem_terrarium_z7")),
            "status": "ready",
        },
        {
            "id": "osm_spine",
            "name": "OSM India Built-Environment Spine",
            "resolution": "Vector Parquet (single-pass extract)",
            "coverage": (
                f"{osm_sum['layers']['rail_corridors']['count']:,} rail ways · "
                f"{osm_sum['layers']['nh_trunk_corridors']['count']:,} NH/trunk · "
                f"{osm_sum['layers']['power_substations']['count']:,} substations · "
                f"{osm_sum['layers']['waterways_major']['count']:,} waterways · "
                f"{osm_sum['layers']['quarries']['count']:,} quarries · "
                f"{osm_sum['layers']['protected_forests']['count']:,} forests/reserves"
            ),
            "local_path": "~/hydrodata/derived/osm_spine",
            "symlink": "main/base/osm_spine",
            "size_mb": dir_size_mb(HYDRO / "derived" / "osm_spine"),
            "status": "ready",
        },
        {
            "id": "imd_rain_temp",
            "name": "IMD Gridded Rainfall (0.25°) & Temperature (1.0°)",
            "resolution": "Daily 1901–2025 (rain), 1951–2025 (temp)",
            "coverage": "All-India gridded NetCDF",
            "local_path": "~/hydrodata/raw/{imd_rain,imd_temp}",
            "symlink": "main/base/{imd_rain,imd_temp}",
            "size_mb": round(dir_size_mb(HYDRO / "raw" / "imd_rain") + dir_size_mb(HYDRO / "raw" / "imd_temp"), 1),
            "status": "ready",
        },
        {
            "id": "datameet_maps",
            "name": "DataMeet Administrative Boundaries",
            "resolution": "641 Census Districts + 36 States",
            "coverage": "Pan-India vector",
            "local_path": "~/hydrodata/raw/datameet_maps",
            "symlink": "main/base/datameet_maps",
            "size_mb": dir_size_mb(HYDRO / "raw" / "datameet_maps"),
            "status": "ready",
        },
    ]

    projects = [
        # Layer 1: Transport & Mobility
        {
            "id": "india-rail-sim",
            "layer": "Transport & Mobility",
            "title": "IndiaRailSim",
            "status": "published · GitHub Pages",
            "url": "https://sanh2o.github.io/india-rail-sim/",
            "path": "~/projects/TeraIndia/main/themes/rail/",
            "uses_layers": ["datameet_maps", "osm_spine (rail_corridors)", "copernicus_glo90 (grade/tunnels)"],
            "notes": "8,986 stations, 9,999 trains; future pipe/basalt-ERW freight RoW backbone.",
        },
        {
            "id": "mumbai-rail-sim",
            "layer": "Transport & Mobility",
            "title": "MumbaiRailSim",
            "status": "published · GitHub Pages",
            "url": "https://sanh2o.github.io/mumbai-rail-sim/",
            "path": "~/projects/MumbaiRailSim/",
            "uses_layers": ["copernicus_glo30 (Mumbai basin)", "osm_spine (rail, forests)"],
            "notes": "6 suburban corridors; urban transit counterfactual precedent (Aarey / Mithi).",
        },
        {
            "id": "indiabus",
            "layer": "Transport & Mobility",
            "title": "IndiaBusAtlas",
            "status": "published · GitHub Pages",
            "url": "https://sanh2o.github.io/india-bus-atlas/",
            "path": "~/projects/TeraIndia/main/themes/bus/",
            "uses_layers": ["terrarium_z7 (143 tiles)", "datameet_maps", "copernicus_glo90"],
            "notes": "68,066 GTFS routes across 26 states; 8,497 DEM hill routes.",
        },
        {
            "id": "mahabus",
            "layer": "Transport & Mobility",
            "title": "MahaBus",
            "status": "published · GitHub Pages",
            "url": "https://sanh2o.github.io/mahabus-routes/",
            "path": "~/projects/TeraIndia/main/themes/bus/states/maharashtra/",
            "uses_layers": ["copernicus_glo30 (Western Ghats)", "terrarium_z7"],
            "notes": "3,884 MH routes, 717 Ghat routes, 18 solar/swap hubs.",
        },
        {
            "id": "ferry",
            "layer": "Transport & Mobility",
            "title": "Maharashtra Hydrofoil Ferry",
            "status": "video complete",
            "url": None,
            "path": "~/projects/TeraIndia/main/themes/ferry/",
            "uses_layers": ["osm_spine (waterways)", "copernicus_glo30 (coastline)"],
            "notes": "Marathi explainer on electric hydrofoils along Konkan/Mumbai waterways.",
        },
        # Layer 2: Water, Drought & Climate
        {
            "id": "monsoon-water",
            "layer": "Water & Climate",
            "title": "IndiaMonsoonWater",
            "status": "staged · GitHub ready",
            "url": None,
            "path": "~/projects/TeraIndia/main/themes/monsoon-water/",
            "uses_layers": ["imd_rain_temp", "datameet_maps"],
            "notes": "641-district monsoon whiplash (1901–2025) + 365-day storage simulator.",
        },
        {
            "id": "india-water-sim",
            "layer": "Water & Climate",
            "title": "IndiaWaterSim",
            "status": "paused (HydroSHEDS 403)",
            "url": None,
            "path": "~/projects/IndiaWaterSim/",
            "uses_layers": ["copernicus_glo90 (unblocks DEM!)", "osm_spine (waterways)", "imd_rain_temp"],
            "notes": "Copernicus GLO-90 + OSM hydro-burning unblocks sub-basin delineation.",
        },
        {
            "id": "india-earth-atlas",
            "layer": "Water & Climate",
            "title": "IndiaEarthAtlas",
            "status": "live (tailnet P4 active)",
            "url": None,
            "path": "~/projects/IndiaEarthAtlas/",
            "uses_layers": ["imd_rain_temp", "copernicus_glo30 (P2/P6)", "osm_spine"],
            "notes": "P1–P8 open hydromet archive, P2 MahaRain circle drought, P6 Western Ghats landslides.",
        },
        {
            "id": "drought-interp-lab",
            "layer": "Water & Climate",
            "title": "DroughtInterpLab",
            "status": "published · GitHub Pages",
            "url": "https://sanh2o.github.io/drought-interp-lab/",
            "path": "~/projects/DroughtInterpLab/",
            "uses_layers": ["Spatial CV & conformal UQ benchmark"],
            "notes": "Proved gauge density (+500 COOP) beats ML complexity; feeds P2 & IndiaWaterSim.",
        },
        # Layer 3: Energy & Agriculture
        {
            "id": "heat-grid",
            "layer": "Energy & Agriculture",
            "title": "IndiaHeatGrid",
            "status": "seeded (Stage 00)",
            "url": None,
            "path": "~/projects/TeraIndia/main/themes/heat-grid/",
            "uses_layers": ["imd_rain_temp", "osm_spine (power_substations)", "datameet_maps"],
            "notes": "Wet-bulb stress vs. peak cooling demand & substation grid vulnerability.",
        },
        {
            "id": "solar-agri",
            "layer": "Energy & Agriculture",
            "title": "IndiaSolarAgri",
            "status": "seeded (Stage 00)",
            "url": None,
            "path": "~/projects/TeraIndia/main/themes/solar-agri/",
            "uses_layers": ["osm_spine (power_substations)", "copernicus_glo90 (pumping head)"],
            "notes": "PM-KUSUM daytime solar pump shifting across 641 districts.",
        },
        {
            "id": "agri-ceiling",
            "layer": "Energy & Agriculture",
            "title": "IndiaAgriCeiling",
            "status": "seeded (Stage 00)",
            "url": None,
            "path": "~/projects/TeraIndia/main/themes/agri-ceiling/",
            "uses_layers": ["imd_rain_temp", "osm_spine (quarries for Deccan ERW)", "datameet_maps"],
            "notes": "641-district 7-layer crop yield ceiling waterfall; natural base for basalt ERW.",
        },
        # Layer 4: Counterfactual Sandboxes
        {
            "id": "sandbox-ghats-tunnel",
            "layer": "Counterfactual Sandboxes",
            "title": "Western Ghats 20 km Tunnel Sandbox",
            "status": "live in IndiaGeoHarness",
            "url": "https://sanh2o.github.io/india-geo-harness/#transects",
            "path": "~/projects/IndiaGeoHarness/",
            "uses_layers": ["copernicus_glo30", "osm_spine (waterways, forests, substations)"],
            "notes": "Quantifies Konkan-to-Deccan gravity vs. 600 m lift pumping kWh/m^3 vs. SWRO.",
        },
        {
            "id": "sandbox-desal-pipe",
            "layer": "Counterfactual Sandboxes",
            "title": "Desalination + Inland Trunk Pipe Lab",
            "status": "live in IndiaGeoHarness",
            "url": "https://sanh2o.github.io/india-geo-harness/#transects",
            "path": "~/projects/IndiaGeoHarness/",
            "uses_layers": ["copernicus_glo30", "copernicus_glo90", "osm_spine (rail/NH RoW)"],
            "notes": "Compares SWRO (~3.0 kWh/m^3) + coastal-to-Deccan RoW pipe lift & friction.",
        },
        {
            "id": "sandbox-kutch-rajasthan-reverse-river",
            "layer": "Counterfactual Sandboxes",
            "title": "Kutch-Rajasthan Reverse River & Desalination Study",
            "status": "live in IndiaGeoHarness",
            "url": "https://sanh2o.github.io/india-geo-harness/reverse-river/",
            "path": "~/projects/IndiaGeoHarness/",
            "uses_layers": ["copernicus_glo90", "osm_spine (rail/NH/substations/quarries)", "imd_rain_temp"],
            "notes": "Models 80%-cheaper SWRO/CCRO + Kutch solar + 4 low-head GJ->RJ reverse river spines + industry/urban viability.",
        },
        {
            "id": "civic-layers-v2",
            "layer": "Civic Geospatial Transparency (v2)",
            "title": "Civic Catchment Resolver, Video Corridors & Tender Pilot",
            "status": "live in IndiaGeoHarness v2",
            "url": "https://sanh2o.github.io/india-geo-harness/#civic",
            "path": "~/projects/IndiaGeoHarness/",
            "uses_layers": ["datameet_maps (States/Districts/PC/AC/Divisions/SOI)", "osm_spine", "MargaGrid hubs"],
            "notes": "Layer A official catchment & 'is NOT' resolver + open-data absence ledger; Layer C geostamped infra YouTube corridors; Layer B 1-source road tender pilot.",
        },
    ]

    presets = [
        {
            "id": "western-ghats-tunnel",
            "name": "Western Ghats Tunnel (Konkan -> Bhima)",
            "subtitle": "Karjat/Ulhas Foot (65m) across Sahyadri Crest to Bhima Basin",
            "lat1": 18.92, "lon1": 73.32,
            "lat2": 18.88, "lon2": 73.56,
            "note": "Tests why pure gravity requires >600 m high-altitude intakes where catchment is small, while low-elevation Konkan runoff pays ~2.3 kWh/m^3 lift over the escarpment.",
        },
        {
            "id": "desal-mumbai-pune",
            "name": "Coastal Desal Pipe (Navi Mumbai -> Pune)",
            "subtitle": "Arabian Sea Intake (Uran) across Bor Ghat via Rail/NH48 RoW",
            "lat1": 18.88, "lon1": 72.92,
            "lat2": 18.52, "lon2": 73.85,
            "note": "Shows horizontal friction over 106 km (~0.11 kWh/m^3) is tiny compared to the +600 m Bor Ghat vertical climb (~2.2 kWh/m^3) + ~3.0 kWh/m^3 SWRO.",
        },
        {
            "id": "mumbai-aarey-mithi",
            "name": "Mumbai Counterfactual (SGNP -> Aarey -> Kanjurmarg)",
            "subtitle": "SGNP Forest Ridge across Aarey Colony & Mithi Basin to Eastern Salt Pans",
            "lat1": 19.19, "lon1": 72.89,
            "lat2": 19.13, "lon2": 72.94,
            "note": "Illustrates the 30 m DEM contrast between SGNP hills, Aarey green belt, and tidal Kanjurmarg flats.",
        },
        {
            "id": "narmada-kutch",
            "name": "Sardar Sarovar -> Kutch Gravity/Lift Trunk",
            "subtitle": "Narmada Main Canal Corridor to Arid Kutch Plains",
            "lat1": 21.83, "lon1": 73.75,
            "lat2": 23.25, "lon2": 69.67,
            "note": "440 km gentle-grade plains transect: low static lift shows why flat corridors scale far better than escarpment climbs.",
        },
        {
            "id": "upper-ganga-head",
            "name": "Himalayan Drop (Uttarkashi -> Haridwar)",
            "subtitle": "Bhagirathi Valley Drop along NH34 Corridor",
            "lat1": 30.73, "lon1": 78.44,
            "lat2": 29.95, "lon2": 78.16,
            "note": "Steep Himalayan valley drop (~900 m over 90 km) illustrating run-of-river head potential & sediment/landslide gradient.",
        },
    ]

    transects = {}
    for pr in presets:
        tr = sample_transect(pr["lat1"], pr["lon1"], pr["lat2"], pr["lon2"], n_pts=140, res="auto")
        transects[pr["id"]] = {**pr, **tr}

    catalog = {
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "base_layers": base_layers,
        "osm_spine": osm_sum,
        "dem_index_summary": {
            "glo90_tiles": dem_idx["glo90"]["tile_count"],
            "glo30_local_tiles": dem_idx["glo30"]["tile_count"],
            "glo30_available_india_tiles": dem_idx["glo30"]["available_india_tiles"],
            "grid_4km": dem_idx["grid_4km"],
        },
        "projects": projects,
    }

    cat_json = json.dumps(catalog, indent=2)
    tr_json = json.dumps(transects, indent=2)
    (ROOT / "data" / "harness_catalog.json").write_text(cat_json)
    (ROOT / "data" / "transects_30m.json").write_text(tr_json)
    (ROOT / "web" / "data" / "harness_catalog.json").write_text(cat_json)
    (ROOT / "web" / "data" / "transects_30m.json").write_text(tr_json)
    print("Wrote harness_catalog.json and transects_30m.json to data/ and web/data/")


if __name__ == "__main__":
    main()
