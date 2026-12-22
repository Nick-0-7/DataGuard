from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()

from app.models.entities import (  # noqa: E402, F401
    User,
    DataAsset,
    AssetColumn,
    LineageRelationship,
    PipelineRun,
    QualityCheck,
    QualityResult,
    Incident,
    IncidentEvidence,
    TrustScore,
    GovernanceReview,
    ActivityLog,
)
