import json
from app.models import db
from app.models.entities import ActivityLog, utcnow


def log_activity(
    action_type: str,
    entity_type: str,
    description: str,
    entity_id=None,
    user=None,
    actor_name: str = "DataGuard System",
    metadata: dict | None = None,
    commit: bool = False,
) -> ActivityLog:
    entry = ActivityLog(
        user_id=user.id if user else None,
        actor_name=user.full_name if user else actor_name,
        action_type=action_type,
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id is not None else None,
        description=description,
        metadata_json=json.dumps(metadata) if metadata else None,
        created_at=utcnow(),
    )
    db.session.add(entry)
    if commit:
        db.session.commit()
    return entry
