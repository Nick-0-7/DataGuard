import json
from app.models import db
from app.models.entities import (
    DataAsset,
    Incident,
    QualityCheck,
    QualityResult,
    utcnow,
)
from app.services.activity_service import log_activity
from app.services.dataset_service import (
    apply_profile_to_asset,
    ensure_default_quality_checks,
    load_asset_dataframe,
)
from app.services.governance_service import create_governance_finding
from app.services.rca_service import run_root_cause_analysis
from app.services.trust_service import recalculate_all_trust_scores


def _generate_incident_code() -> str:
    last = Incident.query.order_by(Incident.id.desc()).first()
    seq = (last.id + 1) if last else 1
    year = utcnow().year
    return f"INC-{year}-{seq:03d}"


def run_quality_checks_for_asset(
    asset: DataAsset,
    create_incidents: bool = True,
    actor_name: str = "Quality Monitor",
    user=None,
    recalculate_trust: bool = True,
    commit: bool = True,
) -> dict:
    """Execute all 4 Pandas-based quality checks for a dataset and persist results."""
    ensure_default_quality_checks(asset)
    checks = {c.check_type: c for c in asset.quality_checks.filter_by(is_active=True).all()}

    df = None
    profile = None
    file_error = None
    try:
        df = load_asset_dataframe(asset)
        profile = apply_profile_to_asset(asset, df, set_as_baseline=False, update_timestamp=False)
    except FileNotFoundError as exc:
        file_error = str(exc)

    now = utcnow()
    new_results: list[QualityResult] = []
    created_incidents: list[Incident] = []

    # --- A. Freshness Check ---
    fresh_chk = checks.get("freshness")
    if fresh_chk:
        hours_age = max(0.0, (now - asset.last_updated_at).total_seconds() / 3600.0)
        sla = max(float(asset.expected_freshness_hours or 24), 1.0)
        warn_h = float(fresh_chk.threshold_warning or sla)
        crit_h = float(fresh_chk.threshold_critical or sla * 2)
        if hours_age <= warn_h:
            status, score = "pass", max(92.0, 100.0 - (hours_age / warn_h) * 8.0)
        elif hours_age <= crit_h:
            ratio = (hours_age - warn_h) / max(crit_h - warn_h, 1.0)
            status, score = "warning", max(55.0, 82.0 - ratio * 27.0)
        else:
            over = (hours_age - crit_h) / max(sla, 1.0)
            status, score = "fail", max(10.0, 48.0 - min(38.0, over * 10.0))

        dev_pct = ((hours_age - sla) / sla) * 100.0 if hours_age > sla else 0.0
        res = QualityResult(
            check_id=fresh_chk.id,
            asset_id=asset.id,
            check_type="freshness",
            status=status,
            score=round(score, 1),
            expected_value=f"<= {sla:.0f}h",
            observed_value=f"{hours_age:.1f}h ago",
            deviation_pct=round(dev_pct, 2),
            details_json=json.dumps({
                "hours_since_update": round(hours_age, 2),
                "expected_sla_hours": sla,
                "last_updated_at": asset.last_updated_at.isoformat() + "Z",
            }),
            executed_at=now,
        )
        db.session.add(res)
        new_results.append(res)

    # --- B. Volume Check ---
    vol_chk = checks.get("volume")
    if vol_chk:
        baseline = int(asset.baseline_record_count or 0)
        observed = int(profile["row_count"]) if profile else int(asset.current_record_count or 0)
        asset.current_record_count = observed
        if baseline > 0:
            pct_change = ((observed - baseline) / baseline) * 100.0
            abs_change = abs(pct_change)
        else:
            pct_change = 0.0
            abs_change = 0.0

        warn_t = float(vol_chk.threshold_warning or 20.0)
        crit_t = float(vol_chk.threshold_critical or 40.0)
        if abs_change < warn_t:
            status, score = "pass", max(90.0, 100.0 - abs_change * 0.4)
        elif abs_change < crit_t:
            status, score = "warning", max(55.0, 80.0 - (abs_change - warn_t))
        else:
            status, score = "fail", max(8.0, 50.0 - min(42.0, (abs_change - crit_t) * 0.9))

        res = QualityResult(
            check_id=vol_chk.id,
            asset_id=asset.id,
            check_type="volume",
            status=status,
            score=round(score, 1),
            expected_value=f"{baseline:,} records",
            observed_value=f"{observed:,} records",
            deviation_pct=round(pct_change, 2),
            details_json=json.dumps({
                "baseline_records": baseline,
                "observed_records": observed,
                "difference": observed - baseline,
                "percent_change": round(pct_change, 2),
            }),
            executed_at=now,
        )
        db.session.add(res)
        new_results.append(res)

    # --- C. Schema Check ---
    sch_chk = checks.get("schema")
    if sch_chk:
        expected_schema = json.loads(asset.expected_schema_json or "{}")
        observed_schema = profile["schema_map"] if profile else {}
        if expected_schema and observed_schema:
            missing_cols = sorted(set(expected_schema.keys()) - set(observed_schema.keys()))
            added_cols = sorted(set(observed_schema.keys()) - set(expected_schema.keys()))
            type_changes = [
                {"column": c, "expected": expected_schema[c], "observed": observed_schema[c]}
                for c in sorted(set(expected_schema.keys()) & set(observed_schema.keys()))
                if expected_schema[c] != observed_schema[c]
            ]
            issue_count = len(missing_cols) + len(type_changes)
            if issue_count == 0 and not added_cols:
                status, score = "pass", 100.0
            elif issue_count == 0 and added_cols:
                status, score = "warning", 82.0
            else:
                status, score = "fail", max(10.0, 70.0 - issue_count * 25.0)
            dev_pct = (issue_count / max(len(expected_schema), 1)) * 100.0
            details = {
                "missing_columns": missing_cols,
                "added_columns": added_cols,
                "type_changes": type_changes,
                "expected_column_count": len(expected_schema),
                "observed_column_count": len(observed_schema),
            }
            obs_text = f"{len(observed_schema)} cols"
            if missing_cols:
                obs_text += f" ({len(missing_cols)} missing)"
            elif type_changes:
                obs_text += f" ({len(type_changes)} type drift)"
            elif added_cols:
                obs_text += f" ({len(added_cols)} added)"
        else:
            status, score, dev_pct = ("warning" if file_error else "pass"), (70.0 if file_error else 100.0), 0.0
            details = {"note": file_error or "Baseline schema pending profiling."}
            obs_text = "Unavailable" if file_error else f"{len(expected_schema)} cols"

        res = QualityResult(
            check_id=sch_chk.id,
            asset_id=asset.id,
            check_type="schema",
            status=status,
            score=round(score, 1),
            expected_value=f"{len(expected_schema)} columns",
            observed_value=obs_text,
            deviation_pct=round(dev_pct, 2),
            details_json=json.dumps(details),
            executed_at=now,
        )
        db.session.add(res)
        new_results.append(res)

    # --- D. Missing Value Check ---
    null_chk = checks.get("missing_values")
    if null_chk:
        baseline_null = float(asset.baseline_null_rate or 0.0)
        if profile:
            observed_null = float(profile["overall_null_rate"])
            null_increase = observed_null - baseline_null
            top_null_cols = sorted(
                [c for c in profile["columns"] if c["null_percentage"] > 0],
                key=lambda x: x["null_percentage"],
                reverse=True,
            )[:5]
            warn_t = float(null_chk.threshold_warning or 5.0)
            crit_t = float(null_chk.threshold_critical or 15.0)
            if null_increase < warn_t:
                status, score = "pass", max(90.0, 100.0 - max(0.0, null_increase) * 1.5)
            elif null_increase < crit_t:
                status, score = "warning", max(55.0, 82.0 - (null_increase - warn_t) * 2.2)
            else:
                status, score = "fail", max(10.0, 50.0 - min(40.0, (null_increase - crit_t) * 1.5))
            details = {
                "baseline_null_rate": round(baseline_null, 2),
                "observed_null_rate": round(observed_null, 2),
                "increase_pct_points": round(null_increase, 2),
                "top_null_columns": [
                    {"column": c["column_name"], "null_percentage": c["null_percentage"], "null_count": c["null_count"]}
                    for c in top_null_cols
                ],
            }
            obs_text = f"{observed_null:.1f}% nulls"
        else:
            status, score, null_increase = "warning", 70.0, 0.0
            details = {"note": file_error or "No CSV available for null scan."}
            obs_text = "Unavailable"

        res = QualityResult(
            check_id=null_chk.id,
            asset_id=asset.id,
            check_type="missing_values",
            status=status,
            score=round(score, 1),
            expected_value=f"<= {baseline_null + 5.0:.1f}% nulls",
            observed_value=obs_text,
            deviation_pct=round(null_increase, 2),
            details_json=json.dumps(details),
            executed_at=now,
        )
        db.session.add(res)
        new_results.append(res)

    db.session.flush()

    # Determine dataset health status from the 4 checks
    statuses = [r.status for r in new_results]
    if "fail" in statuses:
        asset.health_status = "critical"
    elif "warning" in statuses:
        asset.health_status = "warning"
    else:
        asset.health_status = "healthy"

    # Weighted quality score (Volume 35%, Schema 25%, Missing Values 25%, Freshness 15%)
    weights = {"volume": 0.35, "schema": 0.25, "missing_values": 0.25, "freshness": 0.15}
    w_sum = sum(weights.get(r.check_type, 0.25) for r in new_results)
    if w_sum > 0:
        asset.quality_score = round(sum(r.score * weights.get(r.check_type, 0.25) for r in new_results) / w_sum, 1)

    # Create incidents for failed checks (and severe warnings if desired)
    if create_incidents:
        for res in new_results:
            if res.status == "fail":
                inc = _ensure_incident_for_result(asset, res)
                if inc:
                    created_incidents.append(inc)

    # Propagate health downgrade notification visually? Keep explicit distinction:
    # We keep direct asset health from its own checks, while Lineage/Trust scores
    # explicitly penalize downstream assets whose upstream is critical/warning.
    if recalculate_trust:
        recalculate_all_trust_scores(persist=True)

    log_activity(
        action_type="quality_scan",
        entity_type="data_asset",
        entity_id=asset.asset_code,
        user=user,
        actor_name=actor_name,
        description=(
            f"Executed {len(new_results)} quality checks on '{asset.name}'. "
            f"Health: {asset.health_status.upper()}, Quality Score: {asset.quality_score:.1f}."
        ),
        metadata={
            "health_status": asset.health_status,
            "quality_score": asset.quality_score,
            "incidents_created": [i.incident_code for i in created_incidents],
        },
    )
    if commit:
        db.session.commit()

    return {
        "asset": asset.to_dict(),
        "results": [r.to_dict() for r in new_results],
        "incidents_created": [i.to_dict() for i in created_incidents],
    }


def _ensure_incident_for_result(asset: DataAsset, res: QualityResult) -> Incident | None:
    issue_type_map = {
        "freshness": ("stale_data", f"Stale Dataset Detected on {asset.name}"),
        "volume": (
            "volume_drop" if res.deviation_pct < 0 else "volume_spike",
            f"Unexpected Volume {'Drop' if res.deviation_pct < 0 else 'Spike'} on {asset.name}",
        ),
        "schema": ("schema_drift", f"Schema Drift Detected on {asset.name}"),
        "missing_values": ("missing_values", f"Elevated Missing Values in {asset.name}"),
    }
    issue_type, title = issue_type_map.get(res.check_type, ("quality_failure", f"Quality Failure on {asset.name}"))

    # Avoid duplicating identical open incident
    existing = Incident.query.filter_by(asset_id=asset.id, issue_type=issue_type).filter(
        Incident.status.in_(["open", "investigating"])
    ).first()
    if existing:
        existing.description = _build_incident_description(asset, res)
        run_root_cause_analysis(existing, trigger_result=res)
        create_governance_finding(existing)
        return None

    severity = "critical" if res.score < 40 else ("high" if res.score < 55 else "medium")
    if res.check_type == "volume" and abs(res.deviation_pct) >= 50:
        severity = "critical"
    if res.check_type == "schema":
        details = json.loads(res.details_json or "{}")
        if details.get("missing_columns"):
            severity = "critical"

    incident = Incident(
        incident_code=_generate_incident_code(),
        asset_id=asset.id,
        title=title,
        issue_type=issue_type,
        severity=severity,
        status="open",
        description=_build_incident_description(asset, res),
        detected_at=utcnow(),
    )
    db.session.add(incident)
    db.session.flush()

    run_root_cause_analysis(incident, trigger_result=res)
    create_governance_finding(incident)
    return incident


def _build_incident_description(asset: DataAsset, res: QualityResult) -> str:
    details = json.loads(res.details_json or "{}")
    if res.check_type == "volume":
        direction = "decreased" if res.deviation_pct < 0 else "increased"
        return (
            f"Record count for '{asset.name}' {direction} by {abs(res.deviation_pct):.1f}%. "
            f"Expected {res.expected_value}; observed {res.observed_value}."
        )
    if res.check_type == "freshness":
        return (
            f"Dataset '{asset.name}' has not been updated within its expected SLA of "
            f"{details.get('expected_sla_hours', asset.expected_freshness_hours)} hours "
            f"(last updated {res.observed_value})."
        )
    if res.check_type == "schema":
        missing = details.get("missing_columns", [])
        changes = details.get("type_changes", [])
        parts = []
        if missing:
            parts.append(f"missing column(s): {', '.join(missing)}")
        if changes:
            parts.append(f"type change(s): {', '.join(c['column'] for c in changes)}")
        return f"Schema mismatch detected on '{asset.name}': " + ("; ".join(parts) or "unexpected column layout.")
    if res.check_type == "missing_values":
        top = details.get("top_null_columns", [])
        top_str = ", ".join(f"{c['column']} ({c['null_percentage']}%)" for c in top[:3])
        return (
            f"Missing value rate on '{asset.name}' jumped to {details.get('observed_null_rate', 0):.1f}% "
            f"(baseline {details.get('baseline_null_rate', 0):.1f}%)."
            + (f" Top affected columns: {top_str}." if top_str else "")
        )
    return f"Quality check '{res.check_type}' failed on '{asset.name}': observed {res.observed_value}."


def run_quality_checks_all(
    actor_name: str = "Quality Monitor",
    user=None,
    create_incidents: bool = True,
) -> list[dict]:
    assets = DataAsset.query.order_by(DataAsset.id.asc()).all()
    outputs = []
    for asset in assets:
        outputs.append(
            run_quality_checks_for_asset(
                asset,
                create_incidents=create_incidents,
                actor_name=actor_name,
                user=user,
                recalculate_trust=False,
                commit=False,
            )
        )
    if assets:
        recalculate_all_trust_scores(persist=True)
    db.session.commit()
    return outputs
