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


def test_ai_rca_summary_deterministic_fallback(client):
    _login(client, "admin", "test-admin-pw-99")
    sim = client.post("/api/simulation/inject", json={
        "asset_name": "sales_orders_raw",
        "anomaly_type": "volume_drop",
        "params": {"target_count": 2000},
    })
    assert sim.status_code == 201
    inc_id = sim.get_json()["quality_scan"]["incidents_created"][0]["id"]

    # Initially no persisted AI summary, evidence items include EV-# citation_id
    detail_before = client.get(f"/api/incidents/{inc_id}").get_json()
    assert detail_before["ai_summary"] is None
    assert detail_before["ai_status"]["configured"] is False
    valid_cids = {e["citation_id"] for e in detail_before["incident"]["evidence"]}
    assert "EV-1" in valid_cids

    # Generate summary -> deterministic fallback when LLM disabled
    gen = client.post(f"/api/incidents/{inc_id}/ai-summary", json={"mode": "auto"})
    assert gen.status_code == 200
    summary = gen.get_json()["ai_summary"]
    assert summary["generation_mode"] == "deterministic_fallback"
    assert summary["provider"] == "rule_engine"
    assert len(summary["cited_evidence_ids"]) >= 1
    assert set(summary["cited_evidence_ids"]).issubset(valid_cids)
    assert "does not confirm root cause" in summary["disclaimer"].lower()
    assert summary["uncertainty_note"]

    # Persisted on subsequent GET
    detail_after = client.get(f"/api/incidents/{inc_id}").get_json()
    assert detail_after["ai_summary"]["id"] == summary["id"]


def test_ai_rca_summary_llm_guardrails(app_ctx, client, monkeypatch):
    import json as _json
    from app.services import ai_rca_service

    _login(client, "admin", "test-admin-pw-99")
    sim = client.post("/api/simulation/inject", json={
        "asset_name": "sales_orders_raw",
        "anomaly_type": "volume_drop",
        "params": {"target_count": 2000},
    })
    inc_id = sim.get_json()["quality_scan"]["incidents_created"][0]["id"]

    app_ctx.config["LLM_PROVIDER"] = "openai"
    app_ctx.config["OPENAI_API_KEY"] = "sk-test-fake"

    # Case 1: LLM mixes valid EV-1 with hallucinated EV-999 -> EV-999 stripped & counted
    def fake_mixed_call(*args, **kwargs):
        return _json.dumps({
            "summary": "Observed drop may indicate an incomplete batch (EV-1).",
            "cited_evidence_ids": ["EV-1", "EV-999"],
            "key_findings": [
                {"statement": "Volume dropped 80%.", "evidence_ids": ["EV-1", "EV-888"]},
            ],
            "recommended_next_checks": ["Inspect source extraction logs."],
            "uncertainty_note": "Cause is not confirmed until logs are verified.",
        })

    monkeypatch.setattr(ai_rca_service, "_call_openai", fake_mixed_call)
    res1 = client.post(f"/api/incidents/{inc_id}/ai-summary", json={"mode": "auto"})
    assert res1.status_code == 200
    s1 = res1.get_json()["ai_summary"]
    assert s1["generation_mode"] == "llm"
    assert s1["provider"] == "openai"
    assert s1["cited_evidence_ids"] == ["EV-1"]
    assert s1["invalid_citations_stripped"] == 2
    assert s1["key_findings"][0]["evidence_ids"] == ["EV-1"]

    # Case 2: LLM returns ONLY hallucinated citations -> rejected & falls back to deterministic
    def fake_ungrounded_call(*args, **kwargs):
        return _json.dumps({
            "summary": "Invented root cause claim.",
            "cited_evidence_ids": ["EV-999"],
            "key_findings": [],
        })

    monkeypatch.setattr(ai_rca_service, "_call_openai", fake_ungrounded_call)
    res2 = client.post(f"/api/incidents/{inc_id}/ai-summary", json={"mode": "auto"})
    assert res2.status_code == 200
    s2 = res2.get_json()["ai_summary"]
    assert s2["generation_mode"] == "deterministic_fallback"
    assert "citation grounding check" in (s2["fallback_reason"] or "").lower()


def test_scheduled_monitoring_rbac_and_cron(client):
    # Unauthenticated cron calls must fail
    assert client.post("/api/quality/cron/run").status_code == 401
    assert client.post("/api/quality/cron/run", headers={"X-Cron-Secret": "wrong"}).status_code == 401

    # Valid X-Cron-Secret executes scan across all 6 assets without session cookie
    cron_ok = client.post("/api/quality/cron/run", headers={"X-Cron-Secret": "test-cron-secret-value"})
    assert cron_ok.status_code == 200, cron_ok.get_json()
    cron_body = cron_ok.get_json()
    assert cron_body["status"] == "success"
    assert cron_body["run"]["trigger_type"] == "cron"
    assert cron_body["run"]["assets_checked"] == 6
    assert cron_body["schedule"]["total_runs"] == 1

    # Analyst can view schedule, cannot modify or manually trigger
    _login(client, "analyst", "test-analyst-pw-99")
    view = client.get("/api/quality/schedule")
    assert view.status_code == 200
    assert view.get_json()["schedule"]["total_runs"] == 1
    assert client.put("/api/quality/schedule", json={"is_enabled": True}).status_code == 403
    assert client.post("/api/quality/cron/run").status_code == 403
    client.post("/api/auth/logout")

    # Admin updates schedule & validates interval bounds
    _login(client, "admin", "test-admin-pw-99")
    bad = client.put("/api/quality/schedule", json={"interval_minutes": 0})
    assert bad.status_code == 400

    upd = client.put("/api/quality/schedule", json={
        "is_enabled": True,
        "interval_minutes": 30,
        "create_incidents": True,
    })
    assert upd.status_code == 200
    assert upd.get_json()["schedule"]["is_enabled"] is True
    assert upd.get_json()["schedule"]["interval_minutes"] == 30
    assert upd.get_json()["schedule"]["next_run_at"] is not None

    # enforce_due skips when next_run_at is in the future
    skipped = client.post("/api/quality/cron/run", json={"enforce_due": True})
    assert skipped.status_code == 200
    assert skipped.get_json()["status"] == "skipped"


def test_ai_copilot_grounded_fallback_and_user_isolation(client):
    # Auth required
    assert client.get("/api/chat/history").status_code == 401
    assert client.post("/api/chat", json={"message": "hi"}).status_code == 401

    _login(client, "admin", "test-admin-pw-99")
    assert client.post("/api/chat", json={"message": "   "}).status_code == 400
    assert client.post("/api/chat", json={"message": "a" * 1600}).status_code == 400

    # Downstream impact question grounded in lineage DAG
    r1 = client.post("/api/chat", json={
        "message": "If sales_orders_raw drops, what downstream reports are affected?",
        "page_context": "/dashboard",
    })
    assert r1.status_code == 200
    m1 = r1.get_json()["assistant_message"]
    assert m1["generation_mode"] == "deterministic_fallback"
    assert "revenue_report" in m1["content"]
    assert any(c["label"] == "revenue_report" and c["url"].startswith("/assets/") for c in m1["citations"])

    # Verify history stored for admin
    h_admin = client.get("/api/chat/history").get_json()["messages"]
    assert len(h_admin) == 2

    # Switch to analyst: must NOT see admin's chat history
    client.post("/api/auth/logout")
    _login(client, "analyst", "test-analyst-pw-99")
    assert client.get("/api/chat/history").get_json()["messages"] == []

    # Analyst clearing history doesn't erase admin's messages
    client.delete("/api/chat/history")
    client.post("/api/auth/logout")
    _login(client, "admin", "test-admin-pw-99")
    assert len(client.get("/api/chat/history").get_json()["messages"]) == 2
    client.delete("/api/chat/history")
    assert client.get("/api/chat/history").get_json()["messages"] == []


def test_ai_copilot_llm_citation_whitelist(app_ctx, client, monkeypatch):
    import json as _json
    from app.services import chat_service

    _login(client, "admin", "test-admin-pw-99")
    app_ctx.config["LLM_PROVIDER"] = "gemini"
    app_ctx.config["GEMINI_API_KEY"] = "test-fake-gemini"

    def fake_gemini(*args, **kwargs):
        return _json.dumps({
            "answer": "All 6 datasets are currently healthy.",
            "citation_codes": ["AST-003", "FAKE-999"],
            "follow_ups": ["Check scheduler status"],
        })

    monkeypatch.setattr(chat_service, "_call_gemini", fake_gemini)
    res = client.post("/api/chat", json={"message": "Summarize health", "page_context": "/dashboard"})
    assert res.status_code == 200
    msg = res.get_json()["assistant_message"]
    assert msg["generation_mode"] == "llm"
    assert msg["provider"] == "gemini"
    # FAKE-999 must be stripped; AST-003 gets real server-built URL
    assert len(msg["citations"]) == 1
    assert msg["citations"][0]["code"] == "AST-003"
    assert msg["citations"][0]["url"].startswith("/assets/")


def test_lineage_cycle_detection_and_diamond_highlight(client):
    _login(client, "admin", "test-admin-pw-99")
    assets = {a["name"]: a["id"] for a in client.get("/api/assets").get_json()["assets"]}

    # Non-integer IDs -> 400
    assert client.post("/api/lineage/relationships", json={
        "upstream_asset_id": "abc", "downstream_asset_id": assets["customers"]
    }).status_code == 400

    # Duplicate edge -> 409
    assert client.post("/api/lineage/relationships", json={
        "upstream_asset_id": assets["sales_orders_raw"],
        "downstream_asset_id": assets["orders_clean"],
    }).status_code == 409

    # Cycle (monthly_forecast -> sales_orders_raw) -> 400
    cyc = client.post("/api/lineage/relationships", json={
        "upstream_asset_id": assets["monthly_forecast"],
        "downstream_asset_id": assets["sales_orders_raw"],
    })
    assert cyc.status_code == 400
    assert "cycle" in cyc.get_json()["error"].lower()

    # Valid diamond shortcut (crm_export -> orders_clean) -> 201 and both paths highlighted
    add = client.post("/api/lineage/relationships", json={
        "upstream_asset_id": assets["crm_export"],
        "downstream_asset_id": assets["orders_clean"],
        "relationship_type": "direct_join",
    })
    assert add.status_code == 201

    graph = client.get(f"/api/lineage?focus_asset_id={assets['crm_export']}").get_json()
    hl_edges = {
        (e["data"]["source"], e["data"]["target"])
        for e in graph["elements"]
        if "source" in e["data"] and e["data"]["highlighted"]
    }
    assert (f"asset_{assets['crm_export']}", f"asset_{assets['customers']}") in hl_edges
    assert (f"asset_{assets['crm_export']}", f"asset_{assets['orders_clean']}") in hl_edges

    # List relationships
    new_edge_id = add.get_json()["relationship"]["id"]
    listing = client.get("/api/lineage/relationships")
    assert listing.status_code == 200
    assert listing.get_json()["total"] == 6

    # RBAC: analyst cannot add or delete relationships
    client.post("/api/auth/logout")
    _login(client, "analyst", "test-analyst-pw-99")
    assert client.post("/api/lineage/relationships", json={
        "upstream_asset_id": assets["crm_export"],
        "downstream_asset_id": assets["revenue_report"],
    }).status_code == 403
    assert client.delete(f"/api/lineage/relationships/{new_edge_id}").status_code == 403

    # Admin deletes relationship & missing edge returns 404
    client.post("/api/auth/logout")
    _login(client, "admin", "test-admin-pw-99")
    assert client.delete(f"/api/lineage/relationships/{new_edge_id}").status_code == 200
    assert client.delete(f"/api/lineage/relationships/{new_edge_id}").status_code == 404
    assert client.get("/api/lineage/relationships").get_json()["total"] == 5
