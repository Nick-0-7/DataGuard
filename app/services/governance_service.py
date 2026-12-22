from app.models import db
from app.models.entities import GovernanceReview, Incident, User, utcnow
from app.services.activity_service import log_activity
from app.services.trust_service import recalculate_all_trust_scores

VALID_DECISIONS = {"approved", "rejected", "investigation_requested"}


def generate_finding_code() -> str:
    last = GovernanceReview.query.order_by(GovernanceReview.id.desc()).first()
    seq = (last.id + 1) if last else 1
    return f"FND-{seq:03d}"


def create_governance_finding(incident: Incident) -> GovernanceReview:
    existing = GovernanceReview.query.filter_by(incident_id=incident.id, decision="pending").first()
    if existing:
        existing.probable_cause = incident.probable_root_cause
        existing.confidence_level = incident.confidence_level
        existing.evidence_summary = _summarize_evidence(incident)
        db.session.flush()
        return existing

    action_map = {
        "volume_drop": "Approve incident escalation, place temporary advisory on downstream reports, and request source batch backfill.",
        "stale_data": "Approve pipeline SLA alert and request owner verification of scheduler status.",
        "schema_drift": "Approve schema quarantine review before allowing downstream ETL propagation.",
        "missing_values": "Approve data-quality remediation review and verify null handling in downstream reports.",
    }
    review = GovernanceReview(
        finding_code=generate_finding_code(),
        incident_id=incident.id,
        asset_id=incident.asset_id,
        issue_summary=f"[{incident.severity.upper()}] {incident.title}",
        evidence_summary=_summarize_evidence(incident),
        probable_cause=incident.probable_root_cause,
        confidence_level=incident.confidence_level,
        suggested_action=action_map.get(
            incident.issue_type,
            "Review supporting evidence and confirm remediation plan with dataset owner.",
        ),
        decision="pending",
        created_at=utcnow(),
    )
    db.session.add(review)
    db.session.flush()
    return review


def _summarize_evidence(incident: Incident) -> str:
    top_ev = incident.evidence[:4] if incident.evidence else []
    if not top_ev:
        return incident.description
    return " | ".join(f"{e.title}: {e.summary}" for e in top_ev)


def record_review_decision(
    review: GovernanceReview,
    decision: str,
    notes: str,
    reviewer: User,
) -> GovernanceReview:
    if decision not in VALID_DECISIONS:
        raise ValueError(f"Invalid decision '{decision}'. Allowed: {', '.join(sorted(VALID_DECISIONS))}.")

    review.decision = decision
    review.notes = (notes or "").strip()
    review.reviewer_id = reviewer.id
    review.reviewed_at = utcnow()

    incident = review.incident
    if incident:
        if decision == "approved":
            # Human approved the finding & remediation action; mark incident resolved only if
            # explicitly noted, otherwise keep investigating or move to resolved on approval
            incident.status = "investigating"
        elif decision == "rejected":
            incident.status = "dismissed"
            incident.resolved_at = utcnow()
        elif decision == "investigation_requested":
            incident.status = "investigating"

    log_activity(
        action_type="governance_review",
        entity_type="governance_review",
        entity_id=review.finding_code,
        user=reviewer,
        description=(
            f"{reviewer.full_name} marked finding {review.finding_code} as "
            f"'{decision.replace('_', ' ')}' for dataset '{review.asset.name if review.asset else review.asset_id}'."
        ),
        metadata={"decision": decision, "incident_code": incident.incident_code if incident else None, "notes": review.notes},
    )

    recalculate_all_trust_scores(persist=True)
    db.session.commit()
    return review
