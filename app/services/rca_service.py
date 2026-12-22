import json
from app.models import db
from app.models.entities import (
    DataAsset,
    Incident,
    IncidentEvidence,
    PipelineRun,
    QualityResult,
)
from app.services.lineage_service import get_downstream_impact, get_upstream_dependencies


def run_root_cause_analysis(incident: Incident, trigger_result: QualityResult | None = None) -> dict:
    """Transparent, rule-based Root Cause Analysis engine.

    Examines:
      1. Affected dataset's recent quality-check history
      2. Associated pipeline run events (failed/partial/warning batches)
      3. Upstream lineage dependencies and their current health
      4. Downstream impact scope (datasets & business reports)

    Ranks plausible originating causes with explicit evidence weights.
    Uses calibrated uncertainty language — never asserts confirmation
    without direct verification.
    """
    asset = incident.asset
    if not asset:
        return {}

    # Clear prior evidence if re-running RCA
    IncidentEvidence.query.filter_by(incident_id=incident.id).delete()

    evidence_items: list[dict] = []
    candidates: list[dict] = []

    # 1. Triggering / latest quality check evidence
    recent_checks = (
        QualityResult.query.filter_by(asset_id=asset.id)
        .order_by(QualityResult.executed_at.desc(), QualityResult.id.desc())
        .limit(8)
        .all()
    )
    failing_checks = [r for r in recent_checks if r.status in ("fail", "warning")]
    primary_res = trigger_result or (failing_checks[0] if failing_checks else None)

    if primary_res:
        dev_str = f" (deviation: {primary_res.deviation_pct:+.1f}%)" if primary_res.deviation_pct else ""
        evidence_items.append({
            "source_asset_id": asset.id,
            "evidence_type": "quality_check",
            "title": f"{primary_res.check_type.replace('_', ' ').title()} Check {primary_res.status.upper()}",
            "summary": (
                f"Expected {primary_res.expected_value}; observed {primary_res.observed_value}{dev_str}."
            ),
            "weight_score": 30.0 if primary_res.status == "fail" else 18.0,
            "details": {
                "check_type": primary_res.check_type,
                "expected": primary_res.expected_value,
                "observed": primary_res.observed_value,
                "deviation_pct": primary_res.deviation_pct,
                "score": primary_res.score,
            },
        })

    # 2. Historical check pattern on the affected dataset
    older_same_type = [
        r for r in QualityResult.query.filter_by(asset_id=asset.id, check_type=primary_res.check_type).order_by(QualityResult.executed_at.desc()).limit(6).all()
        if primary_res and r.id != primary_res.id
    ] if primary_res else []
    if older_same_type:
        prior_passes = sum(1 for r in older_same_type if r.status == "pass")
        if prior_passes >= max(1, len(older_same_type) // 2):
            evidence_items.append({
                "source_asset_id": asset.id,
                "evidence_type": "historical_trend",
                "title": "Sudden Deviation From Stable Baseline",
                "summary": (
                    f"{prior_passes} of the previous {len(older_same_type)} {primary_res.check_type.replace('_', ' ')} "
                    f"checks passed normally before this anomaly appeared."
                ),
                "weight_score": 16.0,
                "details": {"prior_checked": len(older_same_type), "prior_passes": prior_passes},
            })

    # 3. Pipeline runs for this dataset
    recent_runs = (
        PipelineRun.query.filter_by(asset_id=asset.id)
        .order_by(PipelineRun.started_at.desc(), PipelineRun.id.desc())
        .limit(5)
        .all()
    )
    abnormal_run = next((r for r in recent_runs if r.status in ("partial", "failed", "warning")), None)
    if abnormal_run:
        run_ratio = (
            f"{abnormal_run.records_processed:,} of {abnormal_run.records_expected:,} expected records"
            if abnormal_run.records_expected
            else f"{abnormal_run.records_processed:,} records"
        )
        err_note = f" Message: {abnormal_run.error_message}" if abnormal_run.error_message else ""
        evidence_items.append({
            "source_asset_id": asset.id,
            "evidence_type": "pipeline_event",
            "title": f"Pipeline Run {abnormal_run.run_code} Reported {abnormal_run.status.upper()}",
            "summary": (
                f"Pipeline '{abnormal_run.pipeline_name}' ({abnormal_run.source_system}) processed {run_ratio}.{err_note}"
            ),
            "weight_score": 32.0 if abnormal_run.status in ("failed", "partial") else 18.0,
            "details": abnormal_run.to_dict(),
        })
        candidates.append({
            "asset_id": asset.id,
            "score": 82.0 if abnormal_run.status in ("failed", "partial") else 64.0,
            "cause": (
                f"Upstream extraction pipeline '{abnormal_run.pipeline_name}' ({abnormal_run.source_system}) "
                f"may have failed or delivered an incomplete batch ({abnormal_run.status})."
            ),
        })

    # 4. Upstream dependencies
    upstream_deps = get_upstream_dependencies(asset.id)
    unhealthy_upstream = [u for u in upstream_deps if u["asset"]["health_status"] in ("critical", "warning")]
    for up in unhealthy_upstream[:3]:
        u_asset = up["asset"]
        w = 34.0 if u_asset["health_status"] == "critical" else 20.0
        evidence_items.append({
            "source_asset_id": u_asset["id"],
            "evidence_type": "upstream_lineage",
            "title": f"Upstream Asset '{u_asset['name']}' is {u_asset['health_status'].upper()}",
            "summary": (
                f"'{u_asset['name']}' feeds '{asset.name}' ({' -> '.join(up['path_names'])}) "
                f"and currently has trust score {u_asset['trust_score']}."
            ),
            "weight_score": w,
            "details": {"path": up["path_names"], "depth": up["depth"]},
        })
        candidates.append({
            "asset_id": u_asset["id"],
            "score": 78.0 + max(0.0, 12.0 - up["depth"] * 4.0) if u_asset["health_status"] == "critical" else 60.0,
            "cause": (
                f"Plausible upstream propagation from '{u_asset['name']}' "
                f"(status: {u_asset['health_status']}), which feeds '{asset.name}' via {' -> '.join(up['path_names'])}."
            ),
        })

    if not unhealthy_upstream and upstream_deps:
        nearest = upstream_deps[0]["asset"]
        evidence_items.append({
            "source_asset_id": nearest["id"],
            "evidence_type": "upstream_lineage",
            "title": f"Nearest Upstream Asset '{nearest['name']}' Appears Healthy",
            "summary": (
                f"Upstream dataset '{nearest['name']}' currently reports '{nearest['health_status']}' health, "
                f"suggesting the anomaly may originate inside ingestion or transformation logic for '{asset.name}'."
            ),
            "weight_score": 12.0,
            "details": {"upstream_checked": len(upstream_deps)},
        })

    # 5. Downstream impact evidence
    impact = get_downstream_impact(asset.id)
    if impact["total_affected"] > 0:
        down_names = ", ".join(a["name"] for a in impact["affected_assets"][:4])
        rep_note = (
            f" Including {impact['total_reports_affected']} business report(s)."
            if impact["total_reports_affected"] > 0
            else ""
        )
        evidence_items.append({
            "source_asset_id": asset.id,
            "evidence_type": "downstream_impact",
            "title": f"{impact['total_affected']} Downstream Asset(s) Potentially Exposed",
            "summary": f"Dependent datasets at risk: {down_names}.{rep_note}",
            "weight_score": min(20.0, 8.0 + impact["total_affected"] * 3.0),
            "details": {"impact_paths": impact["impact_paths"][:5]},
        })

    # 6. Fallback rule-based candidate by issue type if no pipeline/upstream root cause ranked yet
    issue_defaults = {
        "volume_drop": (
            f"Upstream extraction or ingestion job for '{asset.name}' may have returned an incomplete batch, "
            "applied an unintended filter, or terminated early."
        ),
        "volume_spike": (
            f"Duplicate ingestion or backfilled batch may have inflated record volume in '{asset.name}'."
        ),
        "stale_data": (
            f"Scheduled ingestion pipeline for '{asset.name}' may be delayed, paused, or blocked at the source system."
        ),
        "schema_drift": (
            f"Upstream source contract for '{asset.name}' may have changed without a coordinated schema migration."
        ),
        "missing_values": (
            f"Upstream source export or join transformation for '{asset.name}' may be emitting null keys or unmapped fields."
        ),
    }
    if not candidates:
        candidates.append({
            "asset_id": asset.id,
            "score": 62.0 if abnormal_run or failing_checks else 45.0,
            "cause": issue_defaults.get(
                incident.issue_type,
                f"Unclassified anomaly detected on '{asset.name}'. Manual pipeline and source inspection recommended.",
            ),
        })

    # Rank candidates and pick top probable cause
    candidates.sort(key=lambda c: c["score"], reverse=True)
    top = candidates[0]
    total_evidence_weight = sum(e["weight_score"] for e in evidence_items)
    confidence_score = min(92.0, max(35.0, round(top["score"] * 0.65 + min(total_evidence_weight, 100.0) * 0.30, 1)))
    if confidence_score >= 75:
        confidence_level = "high"
    elif confidence_score >= 55:
        confidence_level = "medium"
    else:
        confidence_level = "low"

    recommended_steps = _recommended_steps(incident.issue_type, asset.name, impact["affected_reports"])

    incident.probable_root_cause = top["cause"]
    incident.root_cause_asset_id = top["asset_id"]
    incident.confidence_score = confidence_score
    incident.confidence_level = confidence_level
    incident.recommended_steps_json = json.dumps(recommended_steps)

    # Sort & store ranked evidence rows
    evidence_items.sort(key=lambda e: e["weight_score"], reverse=True)
    for idx, item in enumerate(evidence_items, start=1):
        db.session.add(
            IncidentEvidence(
                incident_id=incident.id,
                source_asset_id=item["source_asset_id"],
                evidence_type=item["evidence_type"],
                title=item["title"],
                summary=item["summary"],
                weight_score=item["weight_score"],
                details_json=json.dumps(item.get("details", {})),
                rank_order=idx,
            )
        )

    db.session.flush()
    return {
        "incident_id": incident.id,
        "probable_root_cause": incident.probable_root_cause,
        "root_cause_asset_id": incident.root_cause_asset_id,
        "confidence_level": confidence_level,
        "confidence_score": confidence_score,
        "evidence_count": len(evidence_items),
        "recommended_steps": recommended_steps,
    }


def _recommended_steps(issue_type: str, asset_name: str, affected_reports: list[dict]) -> list[str]:
    report_names = ", ".join(r["name"] for r in affected_reports[:3])
    common_end = (
        f"Place temporary data-quality advisory on downstream report(s): {report_names}."
        if report_names
        else f"Confirm downstream consumers of '{asset_name}' are notified before scheduled refresh."
    )
    steps_map = {
        "volume_drop": [
            f"Inspect the latest extraction logs and source batch window for '{asset_name}'.",
            "Compare source system row count against staging/raw landing count to isolate truncation.",
            "Verify no filter predicate or partition cutoff changed in the recent pipeline release.",
            "Backfill missing batch records only after root cause is confirmed, then re-run quality checks.",
            common_end,
        ],
        "stale_data": [
            f"Check scheduler status and retry history for the '{asset_name}' ingestion job.",
            "Verify upstream source availability, credentials, and API/SFTP connectivity.",
            "Inspect upstream lock/queue delays before manually triggering a catch-up run.",
            common_end,
        ],
        "schema_drift": [
            f"Diff the latest '{asset_name}' payload schema against the registered contract.",
            "Coordinate with the source dataset owner to determine whether column changes were intentional.",
            "Pause strict downstream consumers or apply explicit mapping before promoting the schema.",
            common_end,
        ],
        "missing_values": [
            f"Identify specific columns driving the null-rate increase in '{asset_name}'.",
            "Check recent upstream form/API validations and ETL join keys for unmatched records.",
            "Assess whether affected rows can be quarantined or re-extracted from the source system.",
            common_end,
        ],
    }
    return steps_map.get(
        issue_type,
        [
            f"Review recent quality check outputs and pipeline runs for '{asset_name}'.",
            "Consult dataset owner to verify expected data behavior.",
            common_end,
        ],
    )
