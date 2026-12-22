from collections import defaultdict
from flask import Blueprint, current_app, jsonify
from app.models.entities import (
    ActivityLog,
    DataAsset,
    GovernanceReview,
    Incident,
    PipelineRun,
    QualityResult,
    TrustScore,
)
from app.utils.decorators import login_required_api

dashboard_bp = Blueprint("dashboard", __name__, url_prefix="/api/dashboard")


@dashboard_bp.get("")
@login_required_api
def get_dashboard():
    assets = DataAsset.query.all()
    total = len(assets)
    healthy = sum(1 for a in assets if a.health_status == "healthy")
    warning = sum(1 for a in assets if a.health_status == "warning")
    critical = sum(1 for a in assets if a.health_status == "critical")
    overall_trust = round(sum((a.trust_score or 0.0) for a in assets) / total, 1) if total else 0.0
    avg_quality = round(sum((a.quality_score or 0.0) for a in assets) / total, 1) if total else 0.0

    active_incidents = Incident.query.filter(Incident.status.in_(["open", "investigating"])).count()
    pending_findings = GovernanceReview.query.filter(GovernanceReview.decision == "pending").count()

    recent_incidents = (
        Incident.query.order_by(Incident.detected_at.desc(), Incident.id.desc()).limit(8).all()
    )
    recent_runs = (
        PipelineRun.query.order_by(PipelineRun.started_at.desc(), PipelineRun.id.desc()).limit(8).all()
    )
    recent_activity = (
        ActivityLog.query.order_by(ActivityLog.created_at.desc(), ActivityLog.id.desc()).limit(10).all()
    )

    # Quality trend aggregated by day from actual QualityResult rows
    q_results = QualityResult.query.order_by(QualityResult.executed_at.asc()).all()
    day_scores = defaultdict(list)
    for r in q_results:
        day_key = r.executed_at.strftime("%Y-%m-%d")
        day_scores[day_key].append(float(r.score))
    quality_trend = [
        {"date": d, "avg_score": round(sum(vals) / len(vals), 1)}
        for d, vals in sorted(day_scores.items())[-10:]
    ]

    # Trust trend aggregated by day from actual TrustScore rows
    t_rows = TrustScore.query.order_by(TrustScore.calculated_at.asc()).all()
    t_day = defaultdict(list)
    for t in t_rows:
        t_day[t.calculated_at.strftime("%Y-%m-%d")].append(float(t.overall_score))
    trust_trend = [
        {"date": d, "avg_trust": round(sum(vals) / len(vals), 1)}
        for d, vals in sorted(t_day.items())[-10:]
    ]

    # Recent anomaly alerts (latest failing/warning quality results)
    alerts = (
        QualityResult.query.filter(QualityResult.status.in_(["fail", "warning"]))
        .order_by(QualityResult.executed_at.desc())
        .limit(6)
        .all()
    )

    # Record count comparison (baseline vs current)
    volume_comparison = [
        {
            "name": a.name,
            "baseline": a.baseline_record_count,
            "current": a.current_record_count,
            "health_status": a.health_status,
        }
        for a in sorted(assets, key=lambda x: x.baseline_record_count, reverse=True)
    ]

    # Incident severity breakdown
    all_inc = Incident.query.all()
    severity_counts = {"critical": 0, "high": 0, "medium": 0, "low": 0}
    for inc in all_inc:
        if inc.severity in severity_counts:
            severity_counts[inc.severity] += 1

    return jsonify({
        "summary": {
            "total_datasets": total,
            "healthy_datasets": healthy,
            "warning_datasets": warning,
            "critical_datasets": critical,
            "active_incidents": active_incidents,
            "pending_findings": pending_findings,
            "overall_trust_score": overall_trust,
            "avg_quality_score": avg_quality,
            "db_backend": current_app.config.get("DB_BACKEND", "mysql"),
        },
        "health_distribution": {
            "healthy": healthy,
            "warning": warning,
            "critical": critical,
        },
        "severity_distribution": severity_counts,
        "quality_trend": quality_trend,
        "trust_trend": trust_trend,
        "volume_comparison": volume_comparison,
        "recent_incidents": [i.to_dict() for i in recent_incidents],
        "recent_alerts": [r.to_dict() for r in alerts],
        "recent_pipelines": [p.to_dict() for p in recent_runs],
        "recent_activity": [a.to_dict() for a in recent_activity],
    })
