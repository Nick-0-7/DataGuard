from flask import Blueprint, jsonify, request
from app.models import db
from app.models.entities import DataAsset, Incident, QualityResult, utcnow
from app.services.activity_service import log_activity
from app.services.ai_rca_service import (
    generate_incident_ai_summary,
    get_latest_ai_summary,
    get_llm_status,
)
from app.services.lineage_service import build_cytoscape_graph, get_downstream_impact, get_upstream_dependencies
from app.services.rca_service import run_root_cause_analysis
from app.services.trust_service import recalculate_all_trust_scores
from app.utils.decorators import admin_required_api, get_current_user, login_required_api

incidents_bp = Blueprint("incidents", __name__, url_prefix="/api")


@incidents_bp.get("/anomalies")
@login_required_api
def list_anomalies():
    asset_id = request.args.get("asset_id", type=int)
    q = QualityResult.query.filter(QualityResult.status.in_(["fail", "warning"]))
    if asset_id:
        q = q.filter_by(asset_id=asset_id)
    anomalies = q.order_by(QualityResult.executed_at.desc(), QualityResult.id.desc()).limit(50).all()
    return jsonify({"anomalies": [a.to_dict() for a in anomalies], "total": len(anomalies)})


@incidents_bp.get("/impact/<int:asset_id>")
@login_required_api
def get_impact(asset_id: int):
    asset = db.session.get(DataAsset, asset_id)
    if not asset:
        return jsonify({"error": "Dataset not found."}), 404
    return jsonify(get_downstream_impact(asset_id))


@incidents_bp.get("/incidents")
@login_required_api
def list_incidents():
    severity = (request.args.get("severity") or "").strip().lower()
    status = (request.args.get("status") or "").strip().lower()
    asset_id = request.args.get("asset_id", type=int)

    query = Incident.query
    if severity in ("low", "medium", "high", "critical"):
        query = query.filter_by(severity=severity)
    if status in ("open", "investigating", "resolved", "dismissed"):
        query = query.filter_by(status=status)
    if asset_id:
        query = query.filter_by(asset_id=asset_id)

    incidents = query.order_by(Incident.detected_at.desc(), Incident.id.desc()).all()
    counts = {
        "total": Incident.query.count(),
        "open": Incident.query.filter_by(status="open").count(),
        "investigating": Incident.query.filter_by(status="investigating").count(),
        "resolved": Incident.query.filter_by(status="resolved").count(),
        "dismissed": Incident.query.filter_by(status="dismissed").count(),
        "critical": Incident.query.filter_by(severity="critical").count(),
    }
    return jsonify({"incidents": [i.to_dict() for i in incidents], "counts": counts})


@incidents_bp.get("/incidents/<int:incident_id>")
@login_required_api
def get_incident(incident_id: int):
    incident = db.session.get(Incident, incident_id)
    if not incident:
        return jsonify({"error": "Incident not found."}), 404

    impact = get_downstream_impact(incident.asset_id)
    upstream = get_upstream_dependencies(incident.asset_id)
    lineage_graph = build_cytoscape_graph(incident_id=incident.id)
    return jsonify({
        "incident": incident.to_dict(include_details=True),
        "upstream": upstream,
        "downstream_impact": impact,
        "lineage_graph": lineage_graph,
        "ai_summary": get_latest_ai_summary(incident.id),
        "ai_status": get_llm_status(),
    })


@incidents_bp.post("/incidents/<int:incident_id>/ai-summary")
@login_required_api
def generate_ai_summary(incident_id: int):
    incident = db.session.get(Incident, incident_id)
    if not incident:
        return jsonify({"error": "Incident not found."}), 404
    data = request.get_json(silent=True) or {}
    mode = (data.get("mode") or "auto").strip().lower()
    force_deterministic = mode == "deterministic"
    summary = generate_incident_ai_summary(
        incident=incident,
        user=get_current_user(),
        force_deterministic=force_deterministic,
    )
    return jsonify({
        "ai_summary": summary,
        "ai_status": get_llm_status(),
    })


@incidents_bp.post("/incidents/<int:incident_id>/analyze")
@login_required_api
def reanalyze_incident(incident_id: int):
    incident = db.session.get(Incident, incident_id)
    if not incident:
        return jsonify({"error": "Incident not found."}), 404
    rca = run_root_cause_analysis(incident)
    db.session.commit()
    return jsonify({"rca": rca, "incident": incident.to_dict(include_details=True)})


@incidents_bp.patch("/incidents/<int:incident_id>/status")
@admin_required_api
def update_incident_status(incident_id: int):
    incident = db.session.get(Incident, incident_id)
    if not incident:
        return jsonify({"error": "Incident not found."}), 404
    data = request.get_json(silent=True) or {}
    new_status = (data.get("status") or "").strip().lower()
    if new_status not in ("open", "investigating", "resolved", "dismissed"):
        return jsonify({"error": "Invalid incident status."}), 400

    incident.status = new_status
    if new_status in ("resolved", "dismissed"):
        incident.resolved_at = utcnow()
    else:
        incident.resolved_at = None

    recalculate_all_trust_scores(persist=True)
    log_activity(
        action_type="incident_status_updated",
        entity_type="incident",
        entity_id=incident.incident_code,
        user=get_current_user(),
        description=f"Updated incident {incident.incident_code} status to '{new_status}'.",
        commit=True,
    )
    return jsonify({"incident": incident.to_dict(include_details=True)})
