import json
from datetime import datetime, timezone
from app.models import db


def utcnow() -> datetime:
    """Return naive UTC datetime compatible with both MySQL DATETIME and SQLite."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _iso(dt):
    return dt.isoformat() + "Z" if dt else None


def _loads(raw, default=None):
    if not raw:
        return default if default is not None else []
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        return default if default is not None else []


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(64), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    full_name = db.Column(db.String(120), nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(16), nullable=False, default="analyst", index=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    reviews = db.relationship("GovernanceReview", back_populates="reviewer", lazy="dynamic")

    def to_dict(self):
        return {
            "id": self.id,
            "username": self.username,
            "email": self.email,
            "full_name": self.full_name,
            "role": self.role,
            "is_active": self.is_active,
            "created_at": _iso(self.created_at),
        }


class DataAsset(db.Model):
    __tablename__ = "data_assets"

    id = db.Column(db.Integer, primary_key=True)
    asset_code = db.Column(db.String(32), unique=True, nullable=False)
    name = db.Column(db.String(120), unique=True, nullable=False)
    display_name = db.Column(db.String(160), nullable=False)
    description = db.Column(db.Text, nullable=True)
    business_domain = db.Column(db.String(80), nullable=False, index=True)
    owner_name = db.Column(db.String(120), nullable=False)
    owner_email = db.Column(db.String(120), nullable=False)
    source_type = db.Column(db.String(64), nullable=False)
    storage_location = db.Column(db.String(255), nullable=False)
    file_path = db.Column(db.String(255), nullable=True)
    expected_freshness_hours = db.Column(db.Integer, nullable=False, default=24)
    baseline_record_count = db.Column(db.Integer, nullable=False, default=0)
    current_record_count = db.Column(db.Integer, nullable=False, default=0)
    baseline_null_rate = db.Column(db.Float, nullable=False, default=0.0)
    expected_schema_json = db.Column(db.Text, nullable=True)
    is_report = db.Column(db.Boolean, nullable=False, default=False, index=True)
    purpose_criticality = db.Column(db.String(48), nullable=False, default="operational_etl")
    health_status = db.Column(db.String(16), nullable=False, default="healthy", index=True)
    quality_score = db.Column(db.Float, nullable=False, default=100.0)
    trust_score = db.Column(db.Float, nullable=False, default=100.0)
    last_updated_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    columns = db.relationship("AssetColumn", back_populates="asset", cascade="all, delete-orphan", lazy="dynamic")
    quality_checks = db.relationship("QualityCheck", back_populates="asset", cascade="all, delete-orphan", lazy="dynamic")
    quality_results = db.relationship("QualityResult", back_populates="asset", cascade="all, delete-orphan", lazy="dynamic")
    pipeline_runs = db.relationship("PipelineRun", back_populates="asset", cascade="all, delete-orphan", lazy="dynamic")
    incidents = db.relationship(
        "Incident",
        foreign_keys="Incident.asset_id",
        back_populates="asset",
        cascade="all, delete-orphan",
        lazy="dynamic",
    )
    trust_scores = db.relationship("TrustScore", back_populates="asset", cascade="all, delete-orphan", lazy="dynamic")
    upstream_edges = db.relationship(
        "LineageRelationship",
        foreign_keys="LineageRelationship.downstream_asset_id",
        back_populates="downstream_asset",
        cascade="all, delete-orphan",
    )
    downstream_edges = db.relationship(
        "LineageRelationship",
        foreign_keys="LineageRelationship.upstream_asset_id",
        back_populates="upstream_asset",
        cascade="all, delete-orphan",
    )

    def to_dict(self, include_columns: bool = False):
        expected_schema = _loads(self.expected_schema_json, default={})
        data = {
            "id": self.id,
            "asset_code": self.asset_code,
            "name": self.name,
            "display_name": self.display_name,
            "description": self.description or "",
            "business_domain": self.business_domain,
            "owner_name": self.owner_name,
            "owner_email": self.owner_email,
            "source_type": self.source_type,
            "storage_location": self.storage_location,
            "file_path": self.file_path,
            "expected_freshness_hours": self.expected_freshness_hours,
            "baseline_record_count": self.baseline_record_count,
            "current_record_count": self.current_record_count,
            "baseline_null_rate": round(self.baseline_null_rate or 0.0, 2),
            "expected_schema": expected_schema,
            "column_count": self.columns.count(),
            "is_report": bool(self.is_report),
            "purpose_criticality": self.purpose_criticality,
            "health_status": self.health_status,
            "quality_score": round(self.quality_score or 0.0, 1),
            "trust_score": round(self.trust_score or 0.0, 1),
            "last_updated_at": _iso(self.last_updated_at),
            "created_at": _iso(self.created_at),
            "updated_at": _iso(self.updated_at),
        }
        if include_columns:
            data["columns"] = [
                c.to_dict() for c in self.columns.order_by(AssetColumn.column_name.asc()).all()
            ]
        return data


class AssetColumn(db.Model):
    __tablename__ = "asset_columns"
    __table_args__ = (db.UniqueConstraint("asset_id", "column_name", name="uq_asset_col"),)

    id = db.Column(db.Integer, primary_key=True)
    asset_id = db.Column(db.Integer, db.ForeignKey("data_assets.id", ondelete="CASCADE"), nullable=False, index=True)
    column_name = db.Column(db.String(120), nullable=False)
    data_type = db.Column(db.String(64), nullable=False)
    is_nullable = db.Column(db.Boolean, nullable=False, default=True)
    null_count = db.Column(db.Integer, nullable=False, default=0)
    null_percentage = db.Column(db.Float, nullable=False, default=0.0)
    distinct_count = db.Column(db.Integer, nullable=False, default=0)
    sample_values_json = db.Column(db.Text, nullable=True)
    is_expected = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    asset = db.relationship("DataAsset", back_populates="columns")

    def to_dict(self):
        return {
            "id": self.id,
            "asset_id": self.asset_id,
            "column_name": self.column_name,
            "data_type": self.data_type,
            "is_nullable": bool(self.is_nullable),
            "null_count": self.null_count,
            "null_percentage": round(self.null_percentage or 0.0, 2),
            "distinct_count": self.distinct_count,
            "sample_values": _loads(self.sample_values_json, default=[]),
            "is_expected": bool(self.is_expected),
        }


class LineageRelationship(db.Model):
    __tablename__ = "lineage_relationships"
    __table_args__ = (
        db.UniqueConstraint("upstream_asset_id", "downstream_asset_id", name="uq_lineage_edge"),
    )

    id = db.Column(db.Integer, primary_key=True)
    upstream_asset_id = db.Column(
        db.Integer, db.ForeignKey("data_assets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    downstream_asset_id = db.Column(
        db.Integer, db.ForeignKey("data_assets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    relationship_type = db.Column(db.String(48), nullable=False, default="etl_transform")
    transformation_notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    upstream_asset = db.relationship("DataAsset", foreign_keys=[upstream_asset_id], back_populates="downstream_edges")
    downstream_asset = db.relationship("DataAsset", foreign_keys=[downstream_asset_id], back_populates="upstream_edges")

    def to_dict(self):
        return {
            "id": self.id,
            "upstream_asset_id": self.upstream_asset_id,
            "upstream_name": self.upstream_asset.name if self.upstream_asset else None,
            "downstream_asset_id": self.downstream_asset_id,
            "downstream_name": self.downstream_asset.name if self.downstream_asset else None,
            "relationship_type": self.relationship_type,
            "transformation_notes": self.transformation_notes or "",
            "created_at": _iso(self.created_at),
        }


class PipelineRun(db.Model):
    __tablename__ = "pipeline_runs"

    id = db.Column(db.Integer, primary_key=True)
    run_code = db.Column(db.String(48), unique=True, nullable=False)
    asset_id = db.Column(db.Integer, db.ForeignKey("data_assets.id", ondelete="CASCADE"), nullable=False, index=True)
    pipeline_name = db.Column(db.String(120), nullable=False)
    source_system = db.Column(db.String(80), nullable=False)
    status = db.Column(db.String(16), nullable=False, default="success", index=True)
    records_expected = db.Column(db.Integer, nullable=False, default=0)
    records_processed = db.Column(db.Integer, nullable=False, default=0)
    duration_seconds = db.Column(db.Float, nullable=False, default=0.0)
    error_message = db.Column(db.Text, nullable=True)
    started_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)
    finished_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    asset = db.relationship("DataAsset", back_populates="pipeline_runs")

    def to_dict(self):
        return {
            "id": self.id,
            "run_code": self.run_code,
            "asset_id": self.asset_id,
            "asset_name": self.asset.name if self.asset else None,
            "pipeline_name": self.pipeline_name,
            "source_system": self.source_system,
            "status": self.status,
            "records_expected": self.records_expected,
            "records_processed": self.records_processed,
            "duration_seconds": round(self.duration_seconds or 0.0, 2),
            "error_message": self.error_message,
            "started_at": _iso(self.started_at),
            "finished_at": _iso(self.finished_at),
        }


class QualityCheck(db.Model):
    __tablename__ = "quality_checks"

    id = db.Column(db.Integer, primary_key=True)
    asset_id = db.Column(db.Integer, db.ForeignKey("data_assets.id", ondelete="CASCADE"), nullable=False, index=True)
    check_type = db.Column(db.String(32), nullable=False, index=True)
    check_name = db.Column(db.String(140), nullable=False)
    description = db.Column(db.Text, nullable=True)
    threshold_warning = db.Column(db.Float, nullable=False, default=0.0)
    threshold_critical = db.Column(db.Float, nullable=False, default=0.0)
    expected_value = db.Column(db.String(160), nullable=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    asset = db.relationship("DataAsset", back_populates="quality_checks")
    results = db.relationship("QualityResult", back_populates="check", cascade="all, delete-orphan", lazy="dynamic")

    def to_dict(self):
        return {
            "id": self.id,
            "asset_id": self.asset_id,
            "asset_name": self.asset.name if self.asset else None,
            "check_type": self.check_type,
            "check_name": self.check_name,
            "description": self.description or "",
            "threshold_warning": self.threshold_warning,
            "threshold_critical": self.threshold_critical,
            "expected_value": self.expected_value,
            "is_active": bool(self.is_active),
        }


class QualityResult(db.Model):
    __tablename__ = "quality_results"

    id = db.Column(db.Integer, primary_key=True)
    check_id = db.Column(db.Integer, db.ForeignKey("quality_checks.id", ondelete="CASCADE"), nullable=False, index=True)
    asset_id = db.Column(db.Integer, db.ForeignKey("data_assets.id", ondelete="CASCADE"), nullable=False, index=True)
    check_type = db.Column(db.String(32), nullable=False)
    status = db.Column(db.String(16), nullable=False, default="pass")
    score = db.Column(db.Float, nullable=False, default=100.0)
    expected_value = db.Column(db.String(255), nullable=True)
    observed_value = db.Column(db.String(255), nullable=True)
    deviation_pct = db.Column(db.Float, nullable=False, default=0.0)
    details_json = db.Column(db.Text, nullable=True)
    executed_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)

    check = db.relationship("QualityCheck", back_populates="results")
    asset = db.relationship("DataAsset", back_populates="quality_results")

    def to_dict(self):
        return {
            "id": self.id,
            "check_id": self.check_id,
            "check_name": self.check.check_name if self.check else self.check_type,
            "asset_id": self.asset_id,
            "asset_name": self.asset.name if self.asset else None,
            "check_type": self.check_type,
            "status": self.status,
            "score": round(self.score or 0.0, 1),
            "expected_value": self.expected_value,
            "observed_value": self.observed_value,
            "deviation_pct": round(self.deviation_pct or 0.0, 2),
            "details": _loads(self.details_json, default={}),
            "executed_at": _iso(self.executed_at),
        }


class Incident(db.Model):
    __tablename__ = "incidents"

    id = db.Column(db.Integer, primary_key=True)
    incident_code = db.Column(db.String(48), unique=True, nullable=False)
    asset_id = db.Column(db.Integer, db.ForeignKey("data_assets.id", ondelete="CASCADE"), nullable=False, index=True)
    title = db.Column(db.String(200), nullable=False)
    issue_type = db.Column(db.String(64), nullable=False)
    severity = db.Column(db.String(16), nullable=False, default="medium", index=True)
    status = db.Column(db.String(24), nullable=False, default="open", index=True)
    description = db.Column(db.Text, nullable=False)
    probable_root_cause = db.Column(db.Text, nullable=True)
    root_cause_asset_id = db.Column(db.Integer, db.ForeignKey("data_assets.id", ondelete="SET NULL"), nullable=True)
    confidence_level = db.Column(db.String(16), nullable=False, default="medium")
    confidence_score = db.Column(db.Float, nullable=False, default=50.0)
    recommended_steps_json = db.Column(db.Text, nullable=True)
    detected_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)
    resolved_at = db.Column(db.DateTime, nullable=True)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    asset = db.relationship("DataAsset", foreign_keys=[asset_id], back_populates="incidents")
    root_cause_asset = db.relationship("DataAsset", foreign_keys=[root_cause_asset_id])
    evidence = db.relationship(
        "IncidentEvidence",
        back_populates="incident",
        cascade="all, delete-orphan",
        order_by="IncidentEvidence.rank_order.asc()",
    )
    governance_reviews = db.relationship("GovernanceReview", back_populates="incident", cascade="all, delete-orphan")

    def to_dict(self, include_details: bool = False):
        latest_review = self.governance_reviews[-1] if self.governance_reviews else None
        data = {
            "id": self.id,
            "incident_code": self.incident_code,
            "asset_id": self.asset_id,
            "asset_name": self.asset.name if self.asset else None,
            "asset_display_name": self.asset.display_name if self.asset else None,
            "title": self.title,
            "issue_type": self.issue_type,
            "severity": self.severity,
            "status": self.status,
            "description": self.description,
            "probable_root_cause": self.probable_root_cause or "",
            "root_cause_asset_id": self.root_cause_asset_id,
            "root_cause_asset_name": self.root_cause_asset.name if self.root_cause_asset else None,
            "confidence_level": self.confidence_level,
            "confidence_score": round(self.confidence_score or 0.0, 1),
            "recommended_steps": _loads(self.recommended_steps_json, default=[]),
            "governance_decision": latest_review.decision if latest_review else "pending",
            "finding_code": latest_review.finding_code if latest_review else None,
            "detected_at": _iso(self.detected_at),
            "resolved_at": _iso(self.resolved_at),
            "updated_at": _iso(self.updated_at),
        }
        if include_details:
            data["evidence"] = [e.to_dict() for e in self.evidence]
            data["governance_reviews"] = [r.to_dict() for r in self.governance_reviews]
        return data


class IncidentEvidence(db.Model):
    __tablename__ = "incident_evidence"

    id = db.Column(db.Integer, primary_key=True)
    incident_id = db.Column(db.Integer, db.ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False, index=True)
    source_asset_id = db.Column(db.Integer, db.ForeignKey("data_assets.id", ondelete="SET NULL"), nullable=True)
    evidence_type = db.Column(db.String(48), nullable=False)
    title = db.Column(db.String(160), nullable=False)
    summary = db.Column(db.Text, nullable=False)
    weight_score = db.Column(db.Float, nullable=False, default=0.0)
    details_json = db.Column(db.Text, nullable=True)
    rank_order = db.Column(db.Integer, nullable=False, default=1)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    incident = db.relationship("Incident", back_populates="evidence")
    source_asset = db.relationship("DataAsset")

    def to_dict(self):
        return {
            "id": self.id,
            "incident_id": self.incident_id,
            "source_asset_id": self.source_asset_id,
            "source_asset_name": self.source_asset.name if self.source_asset else None,
            "evidence_type": self.evidence_type,
            "title": self.title,
            "summary": self.summary,
            "weight_score": round(self.weight_score or 0.0, 1),
            "details": _loads(self.details_json, default={}),
            "rank_order": self.rank_order,
            "citation_id": f"EV-{self.rank_order}",
            "created_at": _iso(self.created_at),
        }


class TrustScore(db.Model):
    __tablename__ = "trust_scores"

    id = db.Column(db.Integer, primary_key=True)
    asset_id = db.Column(db.Integer, db.ForeignKey("data_assets.id", ondelete="CASCADE"), nullable=False, index=True)
    overall_score = db.Column(db.Float, nullable=False)
    freshness_score = db.Column(db.Float, nullable=False)
    quality_score = db.Column(db.Float, nullable=False)
    lineage_score = db.Column(db.Float, nullable=False)
    governance_score = db.Column(db.Float, nullable=False)
    trust_tier = db.Column(db.String(16), nullable=False)
    purpose_assessments_json = db.Column(db.Text, nullable=True)
    deductions_json = db.Column(db.Text, nullable=True)
    calculated_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)

    asset = db.relationship("DataAsset", back_populates="trust_scores")

    def to_dict(self):
        return {
            "id": self.id,
            "asset_id": self.asset_id,
            "asset_name": self.asset.name if self.asset else None,
            "asset_display_name": self.asset.display_name if self.asset else None,
            "overall_score": round(self.overall_score or 0.0, 1),
            "freshness_score": round(self.freshness_score or 0.0, 1),
            "quality_score": round(self.quality_score or 0.0, 1),
            "lineage_score": round(self.lineage_score or 0.0, 1),
            "governance_score": round(self.governance_score or 0.0, 1),
            "contributions": {
                "freshness": round((self.freshness_score or 0.0) * 0.25, 2),
                "quality": round((self.quality_score or 0.0) * 0.35, 2),
                "lineage": round((self.lineage_score or 0.0) * 0.20, 2),
                "governance": round((self.governance_score or 0.0) * 0.20, 2),
            },
            "trust_tier": self.trust_tier,
            "purpose_assessments": _loads(self.purpose_assessments_json, default=[]),
            "deductions": _loads(self.deductions_json, default=[]),
            "calculated_at": _iso(self.calculated_at),
        }


class GovernanceReview(db.Model):
    __tablename__ = "governance_reviews"

    id = db.Column(db.Integer, primary_key=True)
    finding_code = db.Column(db.String(48), unique=True, nullable=False)
    incident_id = db.Column(db.Integer, db.ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False, index=True)
    asset_id = db.Column(db.Integer, db.ForeignKey("data_assets.id", ondelete="CASCADE"), nullable=False)
    reviewer_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    issue_summary = db.Column(db.String(255), nullable=False)
    evidence_summary = db.Column(db.Text, nullable=True)
    probable_cause = db.Column(db.Text, nullable=True)
    confidence_level = db.Column(db.String(16), nullable=False, default="medium")
    suggested_action = db.Column(db.Text, nullable=False)
    decision = db.Column(db.String(32), nullable=False, default="pending", index=True)
    notes = db.Column(db.Text, nullable=True)
    reviewed_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    incident = db.relationship("Incident", back_populates="governance_reviews")
    asset = db.relationship("DataAsset")
    reviewer = db.relationship("User", back_populates="reviews")

    def to_dict(self):
        return {
            "id": self.id,
            "finding_code": self.finding_code,
            "incident_id": self.incident_id,
            "incident_code": self.incident.incident_code if self.incident else None,
            "incident_severity": self.incident.severity if self.incident else None,
            "incident_status": self.incident.status if self.incident else None,
            "asset_id": self.asset_id,
            "asset_name": self.asset.name if self.asset else None,
            "reviewer_id": self.reviewer_id,
            "reviewer_name": self.reviewer.full_name if self.reviewer else None,
            "issue_summary": self.issue_summary,
            "evidence_summary": self.evidence_summary or "",
            "probable_cause": self.probable_cause or "",
            "confidence_level": self.confidence_level,
            "suggested_action": self.suggested_action,
            "decision": self.decision,
            "notes": self.notes or "",
            "reviewed_at": _iso(self.reviewed_at),
            "created_at": _iso(self.created_at),
            "updated_at": _iso(self.updated_at),
        }


class ActivityLog(db.Model):
    __tablename__ = "activity_logs"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    actor_name = db.Column(db.String(120), nullable=False)
    action_type = db.Column(db.String(64), nullable=False, index=True)
    entity_type = db.Column(db.String(64), nullable=False)
    entity_id = db.Column(db.String(64), nullable=True)
    description = db.Column(db.Text, nullable=False)
    metadata_json = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)

    def to_dict(self):
        return {
            "id": self.id,
            "user_id": self.user_id,
            "actor_name": self.actor_name,
            "action_type": self.action_type,
            "entity_type": self.entity_type,
            "entity_id": self.entity_id,
            "description": self.description,
            "metadata": _loads(self.metadata_json, default={}),
            "created_at": _iso(self.created_at),
        }


class IncidentAISummary(db.Model):
    __tablename__ = "incident_ai_summaries"

    id = db.Column(db.Integer, primary_key=True)
    incident_id = db.Column(
        db.Integer, db.ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    generation_mode = db.Column(db.String(32), nullable=False, default="deterministic_fallback")
    provider = db.Column(db.String(32), nullable=False, default="rule_engine")
    model_name = db.Column(db.String(80), nullable=True)
    summary_text = db.Column(db.Text, nullable=False)
    key_findings_json = db.Column(db.Text, nullable=True)
    recommended_checks_json = db.Column(db.Text, nullable=True)
    cited_evidence_ids_json = db.Column(db.Text, nullable=True)
    invalid_citations_stripped = db.Column(db.Integer, nullable=False, default=0)
    uncertainty_note = db.Column(db.Text, nullable=False)
    disclaimer = db.Column(db.Text, nullable=False)
    fallback_reason = db.Column(db.Text, nullable=True)
    generated_by_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    generated_by_name = db.Column(db.String(120), nullable=False, default="DataGuard System")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)

    incident = db.relationship("Incident")

    def to_dict(self):
        return {
            "id": self.id,
            "incident_id": self.incident_id,
            "generation_mode": self.generation_mode,
            "provider": self.provider,
            "model_name": self.model_name,
            "summary": self.summary_text,
            "key_findings": _loads(self.key_findings_json, default=[]),
            "recommended_next_checks": _loads(self.recommended_checks_json, default=[]),
            "cited_evidence_ids": _loads(self.cited_evidence_ids_json, default=[]),
            "invalid_citations_stripped": self.invalid_citations_stripped,
            "uncertainty_note": self.uncertainty_note,
            "disclaimer": self.disclaimer,
            "fallback_reason": self.fallback_reason,
            "generated_by_name": self.generated_by_name,
            "created_at": _iso(self.created_at),
        }


class MonitoringSchedule(db.Model):
    __tablename__ = "monitoring_schedules"

    id = db.Column(db.Integer, primary_key=True)
    schedule_key = db.Column(db.String(48), unique=True, nullable=False)
    is_enabled = db.Column(db.Boolean, nullable=False, default=False)
    interval_minutes = db.Column(db.Integer, nullable=False, default=60)
    create_incidents = db.Column(db.Boolean, nullable=False, default=True)
    running_since = db.Column(db.DateTime, nullable=True)
    last_run_at = db.Column(db.DateTime, nullable=True)
    next_run_at = db.Column(db.DateTime, nullable=True)
    last_run_status = db.Column(db.String(24), nullable=True)
    last_run_trigger = db.Column(db.String(24), nullable=True)
    last_run_summary = db.Column(db.Text, nullable=True)
    last_duration_seconds = db.Column(db.Float, nullable=True)
    total_runs = db.Column(db.Integer, nullable=False, default=0)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    def to_dict(self):
        return {
            "id": self.id,
            "schedule_key": self.schedule_key,
            "is_enabled": bool(self.is_enabled),
            "interval_minutes": self.interval_minutes,
            "create_incidents": bool(self.create_incidents),
            "is_running": self.running_since is not None,
            "running_since": _iso(self.running_since),
            "last_run_at": _iso(self.last_run_at),
            "next_run_at": _iso(self.next_run_at),
            "last_run_status": self.last_run_status,
            "last_run_trigger": self.last_run_trigger,
            "last_run_summary": self.last_run_summary or "",
            "last_duration_seconds": round(self.last_duration_seconds, 2) if self.last_duration_seconds is not None else None,
            "total_runs": self.total_runs or 0,
            "updated_at": _iso(self.updated_at),
        }


class MonitoringRun(db.Model):
    __tablename__ = "monitoring_runs"

    id = db.Column(db.Integer, primary_key=True)
    run_code = db.Column(db.String(48), unique=True, nullable=False)
    trigger_type = db.Column(db.String(24), nullable=False, default="manual", index=True)
    actor_name = db.Column(db.String(120), nullable=False, default="Scheduler")
    status = db.Column(db.String(24), nullable=False, default="success")
    assets_checked = db.Column(db.Integer, nullable=False, default=0)
    checks_failed = db.Column(db.Integer, nullable=False, default=0)
    checks_warning = db.Column(db.Integer, nullable=False, default=0)
    incidents_created = db.Column(db.Integer, nullable=False, default=0)
    duration_seconds = db.Column(db.Float, nullable=False, default=0.0)
    summary = db.Column(db.Text, nullable=True)
    error_message = db.Column(db.Text, nullable=True)
    started_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)
    finished_at = db.Column(db.DateTime, nullable=True)

    def to_dict(self):
        return {
            "id": self.id,
            "run_code": self.run_code,
            "trigger_type": self.trigger_type,
            "actor_name": self.actor_name,
            "status": self.status,
            "assets_checked": self.assets_checked,
            "checks_failed": self.checks_failed,
            "checks_warning": self.checks_warning,
            "incidents_created": self.incidents_created,
            "duration_seconds": round(self.duration_seconds or 0.0, 2),
            "summary": self.summary or "",
            "error_message": self.error_message,
            "started_at": _iso(self.started_at),
            "finished_at": _iso(self.finished_at),
        }


class ChatMessage(db.Model):
    __tablename__ = "chat_messages"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role = db.Column(db.String(16), nullable=False)  # 'user' | 'assistant'
    content = db.Column(db.Text, nullable=False)
    generation_mode = db.Column(db.String(32), nullable=True)  # 'llm' | 'deterministic_fallback'
    provider = db.Column(db.String(32), nullable=True)
    model_name = db.Column(db.String(80), nullable=True)
    citations_json = db.Column(db.Text, nullable=True)
    follow_ups_json = db.Column(db.Text, nullable=True)
    page_context = db.Column(db.String(160), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)

    user = db.relationship("User")

    def to_dict(self):
        return {
            "id": self.id,
            "role": self.role,
            "content": self.content,
            "generation_mode": self.generation_mode,
            "provider": self.provider,
            "model_name": self.model_name,
            "citations": _loads(self.citations_json, default=[]),
            "follow_ups": _loads(self.follow_ups_json, default=[]),
            "page_context": self.page_context,
            "created_at": _iso(self.created_at),
        }
