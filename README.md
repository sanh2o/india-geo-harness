# IndiaGeoHarness — Pan-India DEM, Civic Catchment Resolver & Infrastructure Spine

> **Sources:** Copernicus DEM, OpenStreetMap, IMD, DataMeet. **Limits:** heights include trees and buildings, and some boundaries date from 2011; for study only, not for survey, legal or engineering use.

Static, open-data geospatial harness for India uniting Copernicus elevation data, OSM infrastructure corridors, IMD climate surfaces, interactive tunnel/desalination counterfactuals, and **v2 Civic Geospatial Transparency layers**.

- **Live Explorer (GitHub Pages):** https://sanh2o.github.io/india-geo-harness/
- **Dedicated Kutch–Rajasthan Reverse River Dashboard:** https://sanh2o.github.io/india-geo-harness/reverse-river/

## What's Inside (v2)

1. **Layer A — Official Catchment & Jurisdiction Resolver (`geoharness/catchment.py`):**
   - Resolves any Indian `(lat, lon)` against DataMeet States (36), Census 2011 Districts (641), ECI 2019 Lok Sabha Parliamentary Constituencies (543), Vidhan Sabha Assembly Constituencies (4,182), Administrative Divisions (16 covered states), Survey of India 1:50,000 Toposheet Index (5,112 tiles), and OSM/MargaGrid infrastructure context.
   - Explicitly lists adjacent jurisdictions the point is **NOT** in (with boundary distances) and a 6-item **Open-Data Absence Ledger** (*Municipal Ward, Electricity DISCOM, Police Station, Revenue Tehsil/Judicial Court, Water/Sewerage Board, Road Handover Agency* — marked *"Missing in open public data — NOT guessed"*).
   - Flags **"Official ≠ Real World"** vintage caveats (e.g., post-2011 district splits and reclaimed coastal corridors outside the 2011 shoreline).
2. **Layer C — Geostamped Infrastructure YouTube Corridors (`web/data/corridor_videos.json`):**
   - Structured seed catalog mapping 8 major Indian infrastructure corridors (Mumbai Coastal Road, Atal Setu / MTHL, MAHSR Bullet Train, Mumbai–Pune Missing Link, Samruddhi Mahamarg, Delhi–Mumbai Expressway, Bengaluru Suburban Rail / Metro, Mumbai–Goa NH-66) across 24 geostamped segment slots with creator attribution (*Droneman, Jaideep Kane, Saurabh Raut, RS Live*, plus open regional slots).
   - Outward YouTube links and timestamps only — zero video files downloaded or rehosted; unverified seed slots carry explicit `status: "seed_corridor_slot"` and `verified: false` until vetted via GitHub Issue.
3. **Layer B — 1-Source Public Works & Road Tender Pilot (`geoharness/tenders.py`, `web/data/tender_pilot.json`):**
   - Neutral, PII-free schema and guardrail validator (`validate_tender_pilot`) anchored to a single focused corridor pilot (Maharashtra NH-66 / NH-48 / MTHL corridors across MoRTH, NHAI, Maharashtra PWD, MSRDC, MMRDA).
   - Enforces explicit geocoding confidence tags (`exact_chainage`, `corridor_match`, `approximate`, `schema_example`), strict neutral framing, and zero fabricated rupee figures.
4. **Pan-India DEM, OSM Spine & Counterfactual Labs:**
   - Copernicus GLO-90 (90 m) & GLO-30 (30 m) elevation sampling, straight-line tunnel overburden & pumping energy transects, and the Kutch–Rajasthan Reverse River desalination physics simulator.

5. **30 m Copernicus GLO-30 2D Flood Screening Engine (`geoharness/hydro2d.py`):**
   - In-memory hydrologically-connected coastal inundation + 2D explicit Manning diffusive-wave surge routing (`scripts/run_hydro2d_mumbai.py`).
   - Greater Mumbai screening benchmark (`docs/HYDRO2D_G30_REPORT.md`, `data/hydro2d_mumbai_glo30.json`): at `+2.5 m` tide, naive bathtub gives `97.82 km²` vs `64.06 km²` ocean-connected (`34.5%` isolated inland low pockets) vs `22.44 km²` 2D dynamic surge (`n=0.045`, 3-hr tide).

## Vetted Community Contribution Loop

All additions enter through structured GitHub Issue Forms and require human review before merging:
- [Boundary / Catchment Correction](https://github.com/sanh2o/india-geo-harness/issues/new?template=catchment_correction.yml)
- [Pin Geostamped Corridor Video ID](https://github.com/sanh2o/india-geo-harness/issues/new?template=corridor_video_pin.yml)
- [Submit Verified Public Tender Record](https://github.com/sanh2o/india-geo-harness/issues/new?template=tender_record.yml)
- [Methodology & Feedback](https://github.com/sanh2o/india-geo-harness/issues/new?template=feedback.yml)

## Local CLI

```bash
python3 -m geoharness catchment 18.97 73.03
python3 -m geoharness tenders
python3 -m geoharness sample 19.15 72.88
python3 -m geoharness transect 18.92 73.32 18.88 73.56
```
