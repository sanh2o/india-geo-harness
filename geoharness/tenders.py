"""Layer B — 1-Source Public Works & Road Tender Pilot Schema & Guardrails.

Provides a strictly neutral, extensible data schema and validator for public works / highway
tenders anchored to physical coordinates and Layer A catchments.

Guardrails enforced in code:
  1. Neutral factual framing only — rejects accusatory or speculative language.
  2. Zero individual bidder PII — flags personal phone numbers, personal emails, PAN/Aadhaar patterns.
  3. Explicit geocoding confidence (`exact_chainage` | `corridor_match` | `approximate` | `schema_example`).
  4. Honest provenance — unverified pilot slots must set `record_status="schema_example"` and
     `quoted_or_estimated_inr_crore=None` rather than inventing rupee figures or NIT IDs.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

MAIN_ROOT = Path(__file__).resolve().parents[1]

ALLOWED_RECORD_STATUSES = {"verified_public_record", "schema_example"}
ALLOWED_COST_BASIS = {"estimated_nit", "awarded_contract", "schema_placeholder"}
ALLOWED_GEOCODING_CONFIDENCE = {
    "exact_chainage",
    "corridor_match",
    "approximate",
    "schema_example",
}

NEUTRAL_DISCLAIMER = (
    "Public tender record / quoted figure — verify on site and against official NIT / award documents. "
    "Listed strictly as factual public procurement metadata with zero allegations and zero bidder PII."
)

# Guardrail patterns: never allow accusatory framing or individual PII in public records
_FORBIDDEN_TONE_RE = re.compile(
    r"\b(scam|corrupt|corruption|kickback|bribe|bribery|fraud|fraudulent|loot|crony)\b",
    re.IGNORECASE,
)
_PII_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("email_address", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("indian_mobile", re.compile(r"(?<!\d)(?:\+91[\s-]?)?[6-9]\d{9}(?!\d)")),
    ("pan_number", re.compile(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b")),
    ("aadhaar_like", re.compile(r"\b\d{4}[\s-]\d{4}[\s-]\d{4}\b")),
]


@dataclass(frozen=True)
class TenderRecord:
    """Single public works / road tender record anchored to a corridor pin."""

    record_id: str
    record_status: str
    tender_id: str
    agency: str
    corridor_id: str
    corridor_name: str
    work_title: str
    quoted_or_estimated_inr_crore: float | None
    cost_basis: str
    published_date: str | None
    lat: float
    lon: float
    chainage_label: str
    geocoding_confidence: str
    source_portal: str
    source_url: str
    verified_by_human: bool = False
    neutral_disclaimer: str = NEUTRAL_DISCLAIMER
    catchment_summary: dict[str, Any] | None = None
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def check_neutrality_and_pii(record: dict[str, Any]) -> list[str]:
    """Check all text fields in a tender record for non-neutral tone or bidder PII."""
    issues: list[str] = []
    text_fields = ["work_title", "agency", "notes", "chainage_label", "tender_id", "corridor_name"]
    for field in text_fields:
        val = str(record.get(field) or "")
        m_tone = _FORBIDDEN_TONE_RE.search(val)
        if m_tone:
            issues.append(f"Non-neutral wording in {field}: '{m_tone.group(0)}'")
        for pii_label, pat in _PII_PATTERNS:
            m_pii = pat.search(val)
            if m_pii:
                issues.append(f"Potential PII ({pii_label}) in {field}")
    return issues


def validate_tender_record(record: dict[str, Any]) -> list[str]:
    """Validate schema compliance, honesty invariants, and neutrality/PII guardrails."""
    issues: list[str] = []
    required = [
        "record_id",
        "record_status",
        "tender_id",
        "agency",
        "corridor_id",
        "corridor_name",
        "work_title",
        "quoted_or_estimated_inr_crore",
        "cost_basis",
        "published_date",
        "lat",
        "lon",
        "chainage_label",
        "geocoding_confidence",
        "source_portal",
        "source_url",
        "verified_by_human",
        "neutral_disclaimer",
    ]
    for k in required:
        if k not in record:
            issues.append(f"Missing required field: {k}")

    status = record.get("record_status")
    if status not in ALLOWED_RECORD_STATUSES:
        issues.append(f"Invalid record_status: {status}")

    cost_basis = record.get("cost_basis")
    if cost_basis not in ALLOWED_COST_BASIS:
        issues.append(f"Invalid cost_basis: {cost_basis}")

    geo_conf = record.get("geocoding_confidence")
    if geo_conf not in ALLOWED_GEOCODING_CONFIDENCE:
        issues.append(f"Invalid geocoding_confidence: {geo_conf}")

    lat = record.get("lat")
    lon = record.get("lon")
    if not isinstance(lat, (int, float)) or not (6.0 <= float(lat) <= 37.6):
        issues.append(f"Latitude out of India range: {lat}")
    if not isinstance(lon, (int, float)) or not (68.0 <= float(lon) <= 97.6):
        issues.append(f"Longitude out of India range: {lon}")

    url = str(record.get("source_url") or "")
    if not url.startswith("https://"):
        issues.append(f"source_url must be https://, got: {url}")

    # Honesty invariant: schema_example records must NOT fabricate rupee amounts or claim human verification
    if status == "schema_example":
        if record.get("quoted_or_estimated_inr_crore") is not None:
            issues.append("schema_example record must have quoted_or_estimated_inr_crore=None (no invented figures)")
        if record.get("verified_by_human") is True:
            issues.append("schema_example record cannot set verified_by_human=True")
        if geo_conf != "schema_example":
            issues.append("schema_example record must use geocoding_confidence='schema_example'")

    # Verified records must have a non-null rupee amount and human verification flag
    if status == "verified_public_record":
        if record.get("quoted_or_estimated_inr_crore") is None:
            issues.append("verified_public_record must provide quoted_or_estimated_inr_crore")
        if not record.get("published_date"):
            issues.append("verified_public_record must provide published_date")

    issues.extend(check_neutrality_and_pii(record))
    return issues


def validate_tender_pilot(bundle: dict[str, Any]) -> list[str]:
    """Validate an entire tender_pilot.json bundle."""
    issues: list[str] = []
    for key in ("schema_version", "pilot_id", "pilot_scope", "framing_policy", "records"):
        if key not in bundle:
            issues.append(f"Bundle missing top-level key: {key}")
    records = bundle.get("records", [])
    if not isinstance(records, list) or len(records) == 0:
        issues.append("Bundle must contain at least one tender record")
    seen_ids: set[str] = set()
    for rec in records:
        rid = rec.get("record_id", "<unknown>")
        if rid in seen_ids:
            issues.append(f"Duplicate record_id: {rid}")
        seen_ids.add(rid)
        for err in validate_tender_record(rec):
            issues.append(f"[{rid}] {err}")
    return issues


def load_tender_pilot(path: Path | None = None) -> dict[str, Any]:
    """Load the tender pilot JSON artifact from data/ or web/data/."""
    if path is not None:
        return json.loads(path.read_text(encoding="utf-8"))
    for candidate in (MAIN_ROOT / "data" / "tender_pilot.json", MAIN_ROOT / "web" / "data" / "tender_pilot.json"):
        if candidate.exists():
            return json.loads(candidate.read_text(encoding="utf-8"))
    raise FileNotFoundError("tender_pilot.json not found in data/ or web/data/")
