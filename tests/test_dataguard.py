"""End-to-end automated test suite for DataGuard (WCE Hackathon 2027 PS2).

Tests all required modules:
  - Dataset registration & metadata editing
  - CSV upload & Pandas profiling
  - Freshness, volume, schema, and missing value monitoring
  - Lineage relationships & downstream impact traversal
  - Rule-based root-cause ranking with evidence
  - Explainable 4-dimension trust score calculation
  - Governance human-in-the-loop workflow & RBAC enforcement
  - Essential demo scenario (sales_orders_raw: 10,000 -> 2,000, -80%)
  - Demo reset restoration
"""
import io
import os
import tempfile
from pathlib import Path
import pytest
from werkzeug.security import generate_password_hash

from app import create_app
from app.config import TestConfig
from app.models import db
from app.models.entities import DataAsset, GovernanceReview, Incident, User
from database.seed_data import seed_database


@pytest.fixture()
def app_ctx():
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)

        class LocalTestConfig(TestConfig):
            SAMPLE_DATA_FOLDER = str(tmp / "sample_data")
            UPLOAD_FOLDER = str(tmp / "uploads")

        os.environ["SEED_ADMIN_PASSWORD"] = "test-admin-pw-99"
        os.environ["SEED_ANALYST_PASSWORD"] = "test-analyst-pw-99"

        app = create_app(LocalTestConfig, auto_seed=False)
        with app.app_context():
            db.create_all()
            seed_database(Path(app.config["SAMPLE_DATA_FOLDER"]), reset=False)
            yield app
            db.session.remove()
            db.drop_all()


@pytest.fixture()
def client(app_ctx):
    return app_ctx.test_client()


def _login(client, username, password):
    resp = client.post("/api/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.get_json()
    return resp.get_json()["user"]


def test_seed_baseline_and_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.get_json()["status"] == "ok"

    _login(client, "admin", "test-admin-pw-99")
    dash = client.get("/api/dashboard").get_json()
    assert dash["summary"]["total_datasets"] == 6
    assert dash["summary"]["healthy_datasets"] == 6
    assert dash["summary"]["active_incidents"] == 0
    assert dash["summary"]["overall_trust_score"] >= 85.0

    # Confirm sales_orders_raw baseline is exactly 10,000 rows
    assets = client.get("/api/assets").get_json()["assets"]
    sales = next(a for a in assets if a["name"] == "sales_orders_raw")
    assert sales["baseline_record_count"] == 10000
    assert sales["current_record_count"] == 10000


def test_dataset_registration_edit_and_csv_profiling(client):
    _login(client, "admin", "test-admin-pw-99")

    # Register new asset
    create_resp = client.post("/api/assets", json={
        "name": "marketing_leads",
        "display_name": "Marketing Leads",
        "description": "Campaign lead capture table.",
        "business_domain": "Marketing",
        "owner_name": "Kiran Rao",
        "owner_email": "kiran.rao@dataguard.local",
        "source_type": "REST API Feed",
        "storage_location": "s3://landing/marketing_leads.csv",
        "expected_freshness_hours": 12,
        "baseline_record_count": 500,
    })
    assert create_resp.status_code == 201
    asset_id = create_resp.get_json()["asset"]["id"]

    # Edit metadata
    upd = client.put(f"/api/assets/{asset_id}", json={
        "description": "Updated campaign leads feed.",
        "expected_freshness_hours": 6,
    })
    assert upd.status_code == 200
    assert upd.get_json()["asset"]["expected_freshness_hours"] == 6

    # Upload & profile CSV
    csv_bytes = b"lead_id,region,score,email\n1,APAC,90,a@test.com\n2,EMEA,,b@test.com\n3,NA,72,\n"
    up_resp = client.post(
        "/api/assets/upload",
        data={
            "file": (io.BytesIO(csv_bytes), "leads_sample.csv"),
            "name": "leads_uploaded",
            "business_domain": "Marketing",
        },
        content_type="multipart/form-data",
    )
    assert up_resp.status_code == 201
    body = up_resp.get_json()
    assert body["profile"]["row_count"] == 3
    assert body["profile"]["column_count"] == 4
    score_col = next(c for c in body["profile"]["columns"] if c["column_name"] == "score")
    assert score_col["null_count"] == 1


def test_lineage_and_downstream_impact(client):
    _login(client, "admin", "test-admin-pw-99")
    assets = client.get("/api/assets").get_json()["assets"]
    sales_id = next(a["id"] for a in assets if a["name"] == "sales_orders_raw")

    graph = client.get(f"/api/lineage?focus_asset_id={sales_id}").get_json()
    assert graph["node_count"] == 6
    assert graph["edge_count"] == 5

    impact = client.get(f"/api/impact/{sales_id}").get_json()
    affected_names = {a["name"] for a in impact["affected_assets"]}
    assert {"orders_clean", "revenue_report", "monthly_forecast"}.issubset(affected_names)
    report_names = {a["name"] for a in impact["affected_reports"]}
    assert {"revenue_report", "monthly_forecast"}.issubset(report_names)


def test_full_demo_scenario_end_to_end(client):
    _login(client, "admin", "test-admin-pw-99")

    # 1. Inject -80% volume drop on sales_orders_raw (10,000 -> 2,000 records)
    sim_resp = client.post("/api/simulation/inject", json={
        "asset_name": "sales_orders_raw",
        "anomaly_type": "volume_drop",
        "params": {"target_count": 2000},
    })
    assert sim_resp.status_code == 201
    sim_data = sim_resp.get_json()

    # 2. Verify quality monitoring detected -80% deviation
    vol_result = next(r for r in sim_data["quality_scan"]["results"] if r["check_type"] == "volume")
    assert vol_result["status"] == "fail"
    assert vol_result["deviation_pct"] == pytest.approx(-80.0, abs=0.5)
    assert sim_data["quality_scan"]["asset"]["health_status"] == "critical"

    # 3. Verify incident created with ranked RCA evidence
    created_inc = sim_data["quality_scan"]["incidents_created"]
    assert len(created_inc) == 1
    inc_id = created_inc[0]["id"]
    detail = client.get(f"/api/incidents/{inc_id}").get_json()
    assert len(detail["incident"]["evidence"]) >= 3
    assert detail["incident"]["probable_root_cause"]
    assert detail["downstream_impact"]["total_reports_affected"] == 2

    # 4. Verify trust score decreased & reflects weighted formula
    trust = client.get("/api/trust").get_json()
    sales_trust = next(a for a in trust["assets"] if a["asset_name"] == "sales_orders_raw")
    expected = round(
        sales_trust["freshness_score"] * 0.25
        + sales_trust["quality_score"] * 0.35
        + sales_trust["lineage_score"] * 0.20
        + sales_trust["governance_score"] * 0.20,
        1,
    )
    assert sales_trust["overall_score"] == pytest.approx(expected, abs=0.2)
    assert sales_trust["overall_score"] < 80.0
    assert len(sales_trust["deductions"]) >= 2

    # 5. Verify governance finding created & approve with notes
    gov = client.get("/api/governance").get_json()
    assert gov["counts"]["pending"] >= 1
    finding_id = gov["reviews"][0]["id"]

    dec_resp = client.post(f"/api/governance/{finding_id}/decision", json={
        "decision": "approved",
        "notes": "Confirmed partial ERP batch; requested backfill and notified Finance.",
    })
    assert dec_resp.status_code == 200
    assert dec_resp.get_json()["review"]["decision"] == "approved"
    assert "backfill" in dec_resp.get_json()["review"]["notes"]

    # 6. Verify persistence
    gov_after = client.get("/api/governance").get_json()
    assert gov_after["counts"]["approved"] == 1
    assert len(gov_after["history"]) == 1

    # 7. Verify demo reset restores 10,000 rows & healthy state
    reset_resp = client.post("/api/simulation/reset")
    assert reset_resp.status_code == 200
    dash_after = client.get("/api/dashboard").get_json()
    assert dash_after["summary"]["healthy_datasets"] == 6
    assert dash_after["summary"]["active_incidents"] == 0
    assets_after = client.get("/api/assets").get_json()["assets"]
    sales_after = next(a for a in assets_after if a["name"] == "sales_orders_raw")
    assert sales_after["current_record_count"] == 10000


def test_other_anomaly_simulations(client):
    _login(client, "admin", "test-admin-pw-99")

    # Stale dataset
    stale = client.post("/api/simulation/inject", json={
        "asset_name": "customers",
        "anomaly_type": "stale_data",
        "params": {"hours_stale": 72},
    })
    assert stale.status_code == 201
    f_res = next(r for r in stale.get_json()["quality_scan"]["results"] if r["check_type"] == "freshness")
    assert f_res["status"] == "fail"

    # Schema drift (missing columns)
    sch = client.post("/api/simulation/inject", json={
        "asset_name": "orders_clean",
        "anomaly_type": "missing_columns",
    })
    assert sch.status_code == 201
    s_res = next(r for r in sch.get_json()["quality_scan"]["results"] if r["check_type"] == "schema")
    assert s_res["status"] == "fail"

    # Elevated missing values
    nulls = client.post("/api/simulation/inject", json={
        "asset_name": "revenue_report",
        "anomaly_type": "missing_values",
        "params": {"null_fraction": 0.60},
    })
    assert nulls.status_code == 201
    n_res = next(r for r in nulls.get_json()["quality_scan"]["results"] if r["check_type"] == "missing_values")
    assert n_res["status"] in ("warning", "fail")


def test_rbac_blocks_analyst_from_governance_decision_and_reset(client):
    # Admin triggers incident
    _login(client, "admin", "test-admin-pw-99")
    client.post("/api/simulation/inject", json={
        "asset_name": "sales_orders_raw",
        "anomaly_type": "volume_drop",
        "params": {"target_count": 2000},
    })
    finding_id = client.get("/api/governance").get_json()["reviews"][0]["id"]
    client.post("/api/auth/logout")

    # Analyst logs in
    _login(client, "analyst", "test-analyst-pw-99")
    assert client.get("/api/dashboard").status_code == 200
    assert client.get("/api/governance").status_code == 200

    # Analyst cannot approve/reject governance findings
    blocked = client.post(f"/api/governance/{finding_id}/decision", json={
        "decision": "rejected",
        "notes": "Unauthorized attempt",
    })
    assert blocked.status_code == 403

    # Analyst cannot reset demo
    assert client.post("/api/simulation/reset").status_code == 403


def test_self_healing_missing_sample_csv(app_ctx, client):
    """Simulate ephemeral container redeploy where MySQL persists but sample_data/*.csv is wiped."""
    _login(client, "admin", "test-admin-pw-99")
    sales = DataAsset.query.filter_by(name="sales_orders_raw").first()
    csv_path = Path(sales.file_path)
    assert csv_path.exists()
    csv_path.unlink()
    assert not csv_path.exists()

    # Running simulation must automatically regenerate sales_orders_raw.csv instead of 404
    sim = client.post("/api/simulation/inject", json={
        "asset_name": "sales_orders_raw",
        "anomaly_type": "volume_drop",
        "params": {"target_count": 2000},
    })
    assert sim.status_code == 201, sim.get_json()
    assert csv_path.exists()
    vol = next(r for r in sim.get_json()["quality_scan"]["results"] if r["check_type"] == "volume")
    assert vol["deviation_pct"] == pytest.approx(-80.0, abs=0.5)
