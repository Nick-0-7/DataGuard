import json
from app.models import db
from app.models.entities import (
    DataAsset,
    GovernanceReview,
    Incident,
    LineageRelationship,
    QualityResult,
    TrustScore,
    utcnow,
)
from app.services.lineage_service import get_upstream_dependencies


def _tier_for_score(score: float) -> str:
    if score >= 80.0:
        return "high"
    if score >= 60.0:
        return "moderate"
    return "low"


def _latest_result_by_type(asset_id: int) -> dict[str, QualityResult]:
    results = (
        QualityResult.query.filter_by(asset_id=asset_id)
        .order_by(QualityResult.executed_at.desc(), QualityResult.id.desc())
        .all()
    )
    latest = {}
    for r in results:
        if r.check_type not in latest:
            latest[r.check_type] = r
    return latest


def calculate_trust_score(asset: DataAsset, persist: bool = True) -> dict:
    """Calculate explainable 4-dimension Data Trust Score (0-100).

    Formula:
      Trust Score = (Freshness * 0.25) + (Quality * 0.35)
                  + (Lineage * 0.20)   + (Governance * 0.20)
    """
    latest = _latest_result_by_type(asset.id)
    deductions = []

    # 1. Freshness Score (25%)
    fresh_res = latest.get("freshness")
    if fresh_res:
        freshness_score = float(fresh_res.score)
        if freshness_score < 95:
            deductions.append({
                "dimension": "Freshness",
                "weight": "25%",
                "points_lost": round((100.0 - freshness_score) * 0.25, 2),
                "reason": f"Freshness check reported {fresh_res.observed_value} (expected {fresh_res.expected_value}).",
            })
    else:
        hours_since = max(0.0, (utcnow() - asset.last_updated_at).total_seconds() / 3600.0)
        sla = max(float(asset.expected_freshness_hours or 24), 1.0)
        if hours_since <= sla:
            freshness_score = 100.0
        elif hours_since <= sla * 2:
            freshness_score = max(55.0, 100.0 - ((hours_since - sla) / sla) * 45.0)
        else:
            freshness_score = max(10.0, 55.0 - min(45.0, ((hours_since - 2 * sla) / sla) * 20.0))

    # 2. Quality Score (35%) - weighted blend of volume, schema, and missing_values
    vol_res = latest.get("volume")
    sch_res = latest.get("schema")
    null_res = latest.get("missing_values")
    q_parts = []
    if vol_res:
        q_parts.append(("Volume", float(vol_res.score), 0.40, vol_res))
    if sch_res:
        q_parts.append(("Schema", float(sch_res.score), 0.35, sch_res))
    if null_res:
        q_parts.append(("Missing Values", float(null_res.score), 0.25, null_res))

    if q_parts:
        total_w = sum(p[2] for p in q_parts)
        quality_score = sum(p[1] * p[2] for p in q_parts) / total_w
        for label, s, w, res in q_parts:
            if s < 95:
                deductions.append({
                    "dimension": f"Quality ({label})",
                    "weight": f"{round(0.35 * (w / total_w) * 100)}%",
                    "points_lost": round((100.0 - s) * 0.35 * (w / total_w), 2),
                    "reason": f"{label} check is {res.status.upper()}: observed {res.observed_value} vs expected {res.expected_value}.",
                })
    else:
        quality_score = float(asset.quality_score or 100.0)

    # 3. Lineage & Provenance Score (20%)
    upstream_deps = get_upstream_dependencies(asset.id)
    has_edges = (
        LineageRelationship.query.filter(
            (LineageRelationship.upstream_asset_id == asset.id)
            | (LineageRelationship.downstream_asset_id == asset.id)
        ).count()
        > 0
    )
    lineage_score = 100.0
    if not has_edges:
        lineage_score -= 15.0
        deductions.append({
            "dimension": "Lineage & Provenance",
            "weight": "20%",
            "points_lost": 3.0,
            "reason": "No documented upstream or downstream lineage edges recorded.",
        })
    critical_up = [u["asset"] for u in upstream_deps if u["asset"]["health_status"] == "critical"]
    warning_up = [u["asset"] for u in upstream_deps if u["asset"]["health_status"] == "warning"]
    if critical_up:
        penalty = min(60.0, 40.0 + 10.0 * (len(critical_up) - 1))
        lineage_score -= penalty
        names = ", ".join(a["name"] for a in critical_up[:3])
        deductions.append({
            "dimension": "Lineage & Provenance",
            "weight": "20%",
            "points_lost": round(penalty * 0.20, 2),
            "reason": f"Upstream dependency in CRITICAL state: {names}.",
        })
    elif warning_up:
        penalty = min(30.0, 18.0 + 6.0 * (len(warning_up) - 1))
        lineage_score -= penalty
        names = ", ".join(a["name"] for a in warning_up[:3])
        deductions.append({
            "dimension": "Lineage & Provenance",
            "weight": "20%",
            "points_lost": round(penalty * 0.20, 2),
            "reason": f"Upstream dependency in WARNING state: {names}.",
        })
    lineage_score = max(0.0, lineage_score)

    # 4. Governance Status Score (20%)
    governance_score = 100.0
    open_incidents = Incident.query.filter(
        Incident.asset_id == asset.id,
        Incident.status.in_(["open", "investigating"]),
    ).all()
    pending_reviews = GovernanceReview.query.filter(
        GovernanceReview.asset_id == asset.id,
        GovernanceReview.decision.in_(["pending", "investigation_requested"]),
    ).count()

    if open_incidents:
        sev_penalties = {"critical": 45.0, "high": 30.0, "medium": 18.0, "low": 8.0}
        inc_pen = min(70.0, sum(sev_penalties.get(i.severity, 15.0) for i in open_incidents))
        governance_score -= inc_pen
        deductions.append({
            "dimension": "Governance Status",
            "weight": "20%",
            "points_lost": round(inc_pen * 0.20, 2),
            "reason": f"{len(open_incidents)} active unresolved incident(s) on this asset.",
        })
    if pending_reviews > 0:
        rev_pen = min(25.0, pending_reviews * 12.0)
        governance_score -= rev_pen
        deductions.append({
            "dimension": "Governance Status",
            "weight": "20%",
            "points_lost": round(rev_pen * 0.20, 2),
            "reason": f"{pending_reviews} governance finding(s) awaiting human review.",
        })
    if not asset.owner_email or not asset.description:
        governance_score -= 10.0
        deductions.append({
            "dimension": "Governance Status",
            "weight": "20%",
            "points_lost": 2.0,
            "reason": "Incomplete ownership or description metadata.",
        })
    governance_score = max(0.0, governance_score)

    overall = round(
        (freshness_score * 0.25)
        + (quality_score * 0.35)
        + (lineage_score * 0.20)
        + (governance_score * 0.20),
        1,
    )
    overall = max(0.0, min(100.0, overall))
    tier = _tier_for_score(overall)

    purpose_assessments = build_purpose_assessments(
        overall=overall,
        freshness=freshness_score,
        quality=quality_score,
        lineage=lineage_score,
        governance=governance_score,
    )

    asset.trust_score = overall
    asset.quality_score = round(quality_score, 1)

    if persist:
        record = TrustScore(
            asset_id=asset.id,
            overall_score=overall,
            freshness_score=round(freshness_score, 1),
            quality_score=round(quality_score, 1),
            lineage_score=round(lineage_score, 1),
            governance_score=round(governance_score, 1),
            trust_tier=tier,
            purpose_assessments_json=json.dumps(purpose_assessments),
            deductions_json=json.dumps(deductions),
            calculated_at=utcnow(),
        )
        db.session.add(record)
        db.session.flush()
        return record.to_dict()

    return {
        "asset_id": asset.id,
        "asset_name": asset.name,
        "overall_score": overall,
        "freshness_score": round(freshness_score, 1),
        "quality_score": round(quality_score, 1),
        "lineage_score": round(lineage_score, 1),
        "governance_score": round(governance_score, 1),
        "contributions": {
            "freshness": round(freshness_score * 0.25, 2),
            "quality": round(quality_score * 0.35, 2),
            "lineage": round(lineage_score * 0.20, 2),
            "governance": round(governance_score * 0.20, 2),
        },
        "trust_tier": tier,
        "purpose_assessments": purpose_assessments,
        "deductions": deductions,
    }


def build_purpose_assessments(
    overall: float, freshness: float, quality: float, lineage: float, governance: float
) -> list[dict]:
    """Purpose-aware trust suitability evaluation (transparent threshold rules)."""
    rules = [
        {
            "purpose": "Financial Reporting",
            "requirement": "Trust >= 85, Quality >= 85, Lineage >= 80, Governance >= 80",
            "suitable": overall >= 85 and quality >= 85 and lineage >= 80 and governance >= 80,
            "caution": overall >= 72 and quality >= 70,
        },
        {
            "purpose": "Executive Forecasting",
            "requirement": "Trust >= 78, Freshness >= 75, Quality >= 75",
            "suitable": overall >= 78 and freshness >= 75 and quality >= 75,
            "caution": overall >= 62,
        },
        {
            "purpose": "Operational Pipelines",
            "requirement": "Trust >= 70, Freshness >= 70, Quality >= 65",
            "suitable": overall >= 70 and freshness >= 70 and quality >= 65,
            "caution": overall >= 55,
        },
        {
            "purpose": "Preliminary Analysis",
            "requirement": "Trust >= 50 (with documented caveats)",
            "suitable": overall >= 50,
            "caution": overall >= 35,
        },
    ]

    output = []
    for r in rules:
        if r["suitable"]:
            status = "suitable"
            note = "Meets current thresholds for this use case; still verify business context."
        elif r["caution"]:
            status = "caution"
            note = "Use with caution and disclose active caveats or pending governance reviews."
        else:
            status = "unsuitable"
            note = "Below recommended threshold for this purpose until active issues are resolved."
        output.append({
            "purpose": r["purpose"],
            "status": status,
            "requirement": r["requirement"],
            "note": note,
        })
    return output


def recalculate_all_trust_scores(persist: bool = True) -> list[dict]:
    """Recalculate trust scores respecting upstream-to-downstream ordering."""
    assets = DataAsset.query.order_by(DataAsset.id.asc()).all()
    # Two passes ensure downstream assets reflect updated upstream health/scores
    results = []
    for _ in range(2):
        results = []
        for asset in assets:
            results.append(calculate_trust_score(asset, persist=(_ == 1 and persist)))
    db.session.flush()
    return results
