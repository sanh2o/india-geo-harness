"""Tests for IndiaGeoHarness v2 Civic Layers (Layer A Catchment, Layer B Tender Pilot, Layer C Corridors, SEO/Web)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

MAIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(MAIN))

from geoharness.catchment import resolve_catchment
from geoharness.tenders import (
    NEUTRAL_DISCLAIMER,
    load_tender_pilot,
    validate_tender_pilot,
    validate_tender_record,
)


def test_catchment_ulwe_is_in_and_is_not_in():
    res = resolve_catchment(18.97, 73.03, radius_km=20.0)
    assert res["official_not_real_world"] is True
    assert res["is_in"]["state"] == "Maharashtra"
    assert res["is_in"]["district_census_2011"]["district"] == "Raigarh"
    assert res["is_in"]["parliamentary_constituency_2019"]["pc_name"] == "Maval"
    assert res["is_in"]["assembly_constituency"]["ac_name"] == "Uran"
    assert res["is_in"]["administrative_division"]["division"] == "Kokan (Mumbai Division)"
    assert res["is_in"]["soi_50k_toposheet"]["sheet_no"] == "E43H01"

    adj_dist_names = {d["district"] for d in res["is_not_in"]["adjacent_districts"]}
    assert "Thane" in adj_dist_names
    assert "Mumbai Suburban" in adj_dist_names
    assert all(d["distance_km"] > 0 for d in res["is_not_in"]["adjacent_districts"])

    # No empty AC names in excluded neighbors
    for ac in res["is_not_in"]["adjacent_assembly_constituencies"]:
        assert ac["ac_name"].strip() != ""

    # Absence ledger explicitly present
    assert len(res["missing_in_open_data"]) >= 6
    assert any("Municipal Corporation" in m["layer"] for m in res["missing_in_open_data"])
    assert any("DISCOM" in m["layer"] for m in res["missing_in_open_data"])

    # OSM + MargaGrid infrastructure context populated
    assert len(res["infrastructure_context"]["nearest_rail_hubs"]) >= 1
    assert len(res["infrastructure_context"]["nearest_waterways"]) >= 1


def test_catchment_coastal_reclamation_and_missing_division():
    # Worli Coastal Road lies just west of coarse 2011 Census shoreline polygon
    worli = resolve_catchment(19.0176, 72.8162, radius_km=15.0)
    assert worli["is_in"]["district_census_2011"]["match_type"] == "outside_2011_shoreline_polygon"
    assert any("shoreline" in c.lower() for c in worli["caveats"])

    # Varanasi (Uttar Pradesh) is outside the 16 states covered in DataMeet divisions
    varanasi = resolve_catchment(25.3268, 82.9862, radius_km=15.0)
    assert varanasi["is_in"]["state"] == "Uttar Pradesh"
    assert varanasi["is_in"]["administrative_division"]["division"] is None
    assert "NOT guessed" in varanasi["is_in"]["administrative_division"]["coverage_status"]


def test_catchment_soi_gridline_covers():
    # 77.7500 sits exactly on an SOI 15' gridline; .covers() must resolve it
    blr = resolve_catchment(12.9698, 77.7500, radius_km=15.0)
    assert blr["is_in"]["state"] == "Karnataka"
    assert blr["is_in"]["soi_50k_toposheet"] is not None
    assert blr["is_in"]["soi_50k_toposheet"]["sheet_no"] != ""


def test_corridor_videos_honesty_and_sync():
    p_data = MAIN / "data" / "corridor_videos.json"
    p_web = MAIN / "web" / "data" / "corridor_videos.json"
    assert p_data.exists() and p_web.exists()
    d1 = json.loads(p_data.read_text(encoding="utf-8"))
    d2 = json.loads(p_web.read_text(encoding="utf-8"))
    assert d1 == d2

    creator_names = {c["name"] for c in d1["creators"]}
    for expected in ("Droneman", "Jaideep Kane", "Saurabh Raut", "RS Live"):
        assert expected in creator_names

    assert len(d1["corridors"]) >= 6
    total_slots = 0
    for c in d1["corridors"]:
        assert len(c["geometry"]) >= 2
        for slot in c["video_slots"]:
            total_slots += 1
            if not slot["verified"]:
                assert slot["status"] == "seed_corridor_slot"
                assert slot["youtube_video_id"] is None
                assert slot["watch_url"] is None
                assert slot["upload_date"] is None
                assert slot["search_discovery_url"].startswith("https://www.youtube.com/results?search_query=")
    assert total_slots >= 20


def test_tender_pilot_schema_sync_and_guardrails():
    p_data = MAIN / "data" / "tender_pilot.json"
    p_web = MAIN / "web" / "data" / "tender_pilot.json"
    assert p_data.exists() and p_web.exists()
    bundle = load_tender_pilot(p_data)
    assert bundle == json.loads(p_web.read_text(encoding="utf-8"))
    assert validate_tender_pilot(bundle) == []
    assert len(bundle["records"]) >= 5

    # Verify guardrail rejects accusatory language, bidder PII, and fabricated rupee figures on schema_example
    bad_rec = dict(bundle["records"][0])
    bad_rec["work_title"] = "Alleged highway scam package contact test.user@example.com +91 9876543210"
    bad_rec["quoted_or_estimated_inr_crore"] = 999.0
    errs = validate_tender_record(bad_rec)
    assert any("Non-neutral" in e for e in errs)
    assert any("email_address" in e for e in errs)
    assert any("indian_mobile" in e for e in errs)
    assert any("quoted_or_estimated_inr_crore=None" in e for e in errs)

    # Valid verified_public_record passes
    good_verified = {
        "record_id": "TEST-VERIFIED-01",
        "record_status": "verified_public_record",
        "tender_id": "2026_MORTH_12345_1",
        "agency": "MoRTH",
        "corridor_id": "mumbai-goa-nh66",
        "corridor_name": "NH-66",
        "work_title": "Carriageway resurfacing km 12 to km 18",
        "quoted_or_estimated_inr_crore": 42.5,
        "cost_basis": "estimated_nit",
        "published_date": "2026-10-01",
        "lat": 18.535,
        "lon": 73.195,
        "chainage_label": "NH-66 km 12-18",
        "geocoding_confidence": "exact_chainage",
        "source_portal": "eTenders",
        "source_url": "https://etenders.gov.in/eprocure/app",
        "verified_by_human": True,
        "neutral_disclaimer": NEUTRAL_DISCLAIMER,
    }
    assert validate_tender_record(good_verified) == []


def test_civic_web_assets_seo_and_existing_tabs_preserved():
    web = MAIN / "web"
    for rel in [
        "civic.js",
        "og-card.png",
        "data/civic_catchment_index.json",
        "data/corridor_videos.json",
        "data/tender_pilot.json",
    ]:
        p = web / rel
        assert p.exists() and p.stat().st_size > 1000, f"Missing or tiny asset: {rel}"

    # Verify PNG header on og-card.png
    assert (web / "og-card.png").read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"

    idx_html = (web / "index.html").read_text(encoding="utf-8")
    for token in [
        'name="description"',
        'rel="canonical"',
        'property="og:title"',
        'property="og:description"',
        'property="og:image"',
        "og-card.png",
        'id="tab-civic"',
        'id="tab-transects"',
        'id="tab-reverse-river"',
        'id="tab-layers"',
        'id="tab-architecture"',
    ]:
        assert token in idx_html, f"Missing token in index.html: {token}"

    rr_html = (web / "reverse-river" / "index.html").read_text(encoding="utf-8")
    for token in ['name="description"', 'rel="canonical"', 'property="og:image"']:
        assert token in rr_html, f"Missing SEO/OG token in reverse-river/index.html: {token}"
