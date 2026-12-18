"""Regression tests for development evidence and release verification."""

import hashlib
import json
import runpy
from pathlib import Path

from kems_core.diagnostic_summary import changes, summary

ROOT = Path(__file__).parents[1]
verify = runpy.run_path(str(ROOT / "scripts/kems_dev.py"))["verify"]


def test_summary_keeps_meter_and_model_separate_and_excludes_private_data():
    data = {
        "snapshot": {"grid_export_kw": 0, "battery_soc": float("nan")},
        "simulation": {"current_simulated_battery_export_power_kw": 1.964},
        "options": {"token": "sensitive"},
        "integration": {"version": 3},
        "last_exception": "sensitive",
    }
    result = summary({"data": data, "integration_manifest": {"version": "1.2.3"}})
    assert result["running_version"] == "1.2.3"
    assert result["snapshot.grid_export_kw"] == 0
    assert result["snapshot.battery_soc"] is None
    assert result["simulation.current_simulated_battery_export_power_kw"] == 1.964
    assert "sensitive" not in json.dumps(result, allow_nan=False)
    assert summary(data)["running_version"] is None
    assert changes(data, data) == {}
    assert changes(data, {})["snapshot.grid_export_kw"] == {"before": 0, "after": None}


def test_release_verification_rejects_wrong_tag_digest_or_draft():
    release = {"tag_name": "1", "draft": False, "published_at": "today"}
    components = {name: {"version": "1"} for name in ("kems_core", "dashboard")}
    bundle = json.dumps({"bundle": "1", "components": components}).encode()
    checksum = hashlib.sha256(bundle).hexdigest() + "  kems-bundle.json"
    assert verify("1", "a", "a", release, bundle, checksum)["verified"]
    for tag, meta, digest in (
        ("b", release, checksum),
        ("a", release, "wrong"),
        ("a", dict(release, draft=True), checksum),
    ):
        try:
            verify("1", "a", tag, meta, bundle, digest)
        except ValueError:
            continue
        raise AssertionError("Invalid publication accepted")
