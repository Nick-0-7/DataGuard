from flask import Blueprint, jsonify, request
from app.models import db
from app.models.entities import ActivityLog, GovernanceReview
from app.services.governance_service import record_review_decision
from app.utils.decorators import admin_required_api, get_current_user, login_required_api

governance_bp = Blueprint("governance", __name__, url_prefix="/api/governance")


@governance_bp.get("")
@login_required_api
def list_governance_reviews():
    decision = (request.args.get("decision") or "").strip().lower()
    query = GovernanceReview.query
    if decision in ("pending", "approved", "rejected", "investigation_requested"):
        query = query.filter_by(decision=decision)
    reviews = query.order_by(GovernanceReview.created_at.desc(), GovernanceReview.id.desc()).all()

    history = [r.to_dict() for r in reviews if r.decision != "pending"]
    counts = {
        "total": GovernanceReview.query.count(),
        "pending": GovernanceReview.query.filter_by(decision="pending").count(),
        "approved": GovernanceReview.query.filter_by(decision="approved").count(),
        "rejected": GovernanceReview.query.filter_by(decision="rejected").count(),
        "investigation_requested": GovernanceReview.query.filter_by(decision="investigation_requested").count(),
    }
    audit_logs = (
        ActivityLog.query.filter(ActivityLog.action_type.in_(["governance_review", "incident_status_updated", "simulation_injected", "demo_reset"]))
        .order_by(ActivityLog.created_at.desc())
        .limit(20)
        .all()
    )

    return jsonify({
        "reviews": [r.to_dict() for r in reviews],
        "history": history,
        "counts": counts,
        "audit_logs": [a.to_dict() for a in audit_logs],
    })


@governance_bp.post("/<int:review_id>/decision")
@admin_required_api
def submit_decision(review_id: int):
    review = db.session.get(GovernanceReview, review_id)
    if not review:
        return jsonify({"error": "Governance finding not found."}), 404

    data = request.get_json(silent=True) or {}
    decision = (data.get("decision") or "").strip().lower()
    notes = (data.get("notes") or "").strip()

    try:
        updated = record_review_decision(
            review=review,
            decision=decision,
            notes=notes,
            reviewer=get_current_user(),
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    return jsonify({
        "message": f"Finding {updated.finding_code} updated to '{updated.decision.replace('_', ' ')}'.",
        "review": updated.to_dict(),
    })
