"""Scheduled Automated Monitoring service for DataGuard.

Provides two safe, zero-extra-dependency execution modes:
  1. Cron-triggered webhook endpoint (`POST /api/quality/cron/run`), secured by
     `CRON_SECRET` (or admin session). Ideal for Railway Cron, GitHub Actions, or system cron.
  2. Optional in-process background daemon thread (`SCHEDULER_ENABLED=1`) with a
     database-backed schedule & lease lock so multi-worker deployments (e.g. Gunicorn
     with `--workers 2`) do not run duplicate scans for the same interval.
"""
import atexit
import threading
import time
import uuid
from datetime import timedelta
from flask import current_app
from app.models import db
from app.models.entities import MonitoringRun, MonitoringSchedule, utcnow
from app.services.activity_service import log_activity

DEFAULT_SCHEDULE_KEY = "default_quality_monitor"
LEASE_TIMEOUT_MINUTES = 10

_scheduler_lock = threading.Lock()
_scheduler_thread: threading.Thread | None = None
_stop_event = threading.Event()


def get_or_create_schedule() -> MonitoringSchedule:
    sched = MonitoringSchedule.query.filter_by(schedule_key=DEFAULT_SCHEDULE_KEY).first()
    if sched:
        return sched

    default_enabled = bool(current_app.config.get("SCHEDULER_ENABLED", False))
    default_interval = max(1, int(current_app.config.get("SCHEDULER_DEFAULT_INTERVAL_MINUTES", 60)))
    now = utcnow()
    sched = MonitoringSchedule(
        schedule_key=DEFAULT_SCHEDULE_KEY,
        is_enabled=default_enabled,
        interval_minutes=default_interval,
        create_incidents=True,
        next_run_at=(now + timedelta(minutes=default_interval)) if default_enabled else None,
        total_runs=0,
    )
    db.session.add(sched)
    db.session.commit()
    return sched


def update_schedule(
    is_enabled: bool | None = None,
    interval_minutes: int | None = None,
    create_incidents: bool | None = None,
    user=None,
) -> MonitoringSchedule:
    sched = get_or_create_schedule()
    if interval_minutes is not None:
        if interval_minutes < 1 or interval_minutes > 1440:
            raise ValueError("Interval must be between 1 and 1440 minutes (24 hours).")
        sched.interval_minutes = int(interval_minutes)
    if create_incidents is not None:
        sched.create_incidents = bool(create_incidents)
    if is_enabled is not None:
        sched.is_enabled = bool(is_enabled)

    if sched.is_enabled:
        base = sched.last_run_at or utcnow()
        candidate = base + timedelta(minutes=sched.interval_minutes)
        sched.next_run_at = candidate if candidate > utcnow() else utcnow() + timedelta(minutes=sched.interval_minutes)
    else:
        sched.next_run_at = None

    log_activity(
        action_type="schedule_updated",
        entity_type="monitoring_schedule",
        entity_id=sched.schedule_key,
        user=user,
        actor_name=user.full_name if user else "Administrator",
        description=(
            f"Updated automated monitoring schedule: "
            f"{'ENABLED' if sched.is_enabled else 'PAUSED'}, every {sched.interval_minutes} min "
            f"(auto-incidents: {'ON' if sched.create_incidents else 'OFF'})."
        ),
        metadata={
            "is_enabled": sched.is_enabled,
            "interval_minutes": sched.interval_minutes,
            "create_incidents": sched.create_incidents,
        },
    )
    db.session.commit()
    return sched


def _try_acquire_lease(sched: MonitoringSchedule, now) -> bool:
    """Acquire DB-backed lease to prevent overlapping scans across workers."""
    if sched.running_since is not None:
        stale_cutoff = now - timedelta(minutes=LEASE_TIMEOUT_MINUTES)
        if sched.running_since > stale_cutoff:
            return False
    # Conditional update avoids two workers grabbing the same lease
    updated = (
        MonitoringSchedule.query.filter(
            MonitoringSchedule.id == sched.id,
            (MonitoringSchedule.running_since.is_(None))
            | (MonitoringSchedule.running_since <= now - timedelta(minutes=LEASE_TIMEOUT_MINUTES)),
        ).update({"running_since": now}, synchronize_session=False)
    )
    db.session.commit()
    db.session.refresh(sched)
    return updated == 1


def execute_scheduled_scan(
    trigger_type: str = "manual",
    actor_name: str = "Automated Scheduler",
    user=None,
    create_incidents: bool | None = None,
    enforce_due: bool = False,
) -> dict:
    """Run a full automated quality scan across all datasets and record run history."""
    from app.services.quality_service import run_quality_checks_all

    sched = get_or_create_schedule()
    now = utcnow()

    if enforce_due:
        if not sched.is_enabled:
            return {"status": "skipped", "reason": "Schedule is paused."}
        if sched.next_run_at and sched.next_run_at > now:
            return {"status": "skipped", "reason": "Next scheduled run is not due yet."}

    if not _try_acquire_lease(sched, now):
        return {"status": "skipped", "reason": "A monitoring scan is already running."}

    should_create_incidents = sched.create_incidents if create_incidents is None else bool(create_incidents)
    run_code = f"MON-{now.strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:6].upper()}"
    start_mono = time.monotonic()

    run_rec = MonitoringRun(
        run_code=run_code,
        trigger_type=trigger_type,
        actor_name=actor_name,
        status="running",
        started_at=now,
    )
    db.session.add(run_rec)
    db.session.commit()

    try:
        scans = run_quality_checks_all(
            actor_name=actor_name,
            user=user,
            create_incidents=should_create_incidents,
        )
        duration = round(time.monotonic() - start_mono, 2)
        assets_checked = len(scans)
        checks_failed = sum(1 for s in scans for r in s["results"] if r["status"] == "fail")
        checks_warning = sum(1 for s in scans for r in s["results"] if r["status"] == "warning")
        incidents_created = sum(len(s.get("incidents_created", [])) for s in scans)
        finished = utcnow()

        run_status = "success" if checks_failed == 0 else "issues_detected"
        summary = (
            f"Scanned {assets_checked} dataset(s) via {trigger_type}: "
            f"{checks_failed} failed check(s), {checks_warning} warning(s), "
            f"{incidents_created} new incident(s) ({duration:.2f}s)."
        )

        run_rec.status = run_status
        run_rec.assets_checked = assets_checked
        run_rec.checks_failed = checks_failed
        run_rec.checks_warning = checks_warning
        run_rec.incidents_created = incidents_created
        run_rec.duration_seconds = duration
        run_rec.summary = summary
        run_rec.finished_at = finished

        sched.running_since = None
        sched.last_run_at = finished
        sched.last_run_status = run_status
        sched.last_run_trigger = trigger_type
        sched.last_run_summary = summary
        sched.last_duration_seconds = duration
        sched.total_runs = (sched.total_runs or 0) + 1
        sched.next_run_at = (
            finished + timedelta(minutes=sched.interval_minutes) if sched.is_enabled else None
        )

        log_activity(
            action_type="scheduled_scan",
            entity_type="monitoring_run",
            entity_id=run_code,
            user=user,
            actor_name=actor_name,
            description=summary,
            metadata={
                "trigger_type": trigger_type,
                "assets_checked": assets_checked,
                "checks_failed": checks_failed,
                "checks_warning": checks_warning,
                "incidents_created": incidents_created,
                "duration_seconds": duration,
            },
        )
        db.session.commit()
        return {
            "status": run_status,
            "run": run_rec.to_dict(),
            "schedule": sched.to_dict(),
        }
    except Exception as exc:
        db.session.rollback()
        duration = round(time.monotonic() - start_mono, 2)
        finished = utcnow()
        err_text = f"{type(exc).__name__}: {str(exc)[:300]}"
        sched = get_or_create_schedule()
        sched.running_since = None
        sched.last_run_at = finished
        sched.last_run_status = "error"
        sched.last_run_trigger = trigger_type
        sched.last_run_summary = f"Scan failed: {err_text}"
        sched.last_duration_seconds = duration
        sched.next_run_at = (
            finished + timedelta(minutes=sched.interval_minutes) if sched.is_enabled else None
        )
        rec = MonitoringRun.query.filter_by(run_code=run_code).first()
        if rec:
            rec.status = "error"
            rec.error_message = err_text
            rec.summary = f"Scan failed: {err_text}"
            rec.duration_seconds = duration
            rec.finished_at = finished
        db.session.commit()
        return {
            "status": "error",
            "error": err_text,
            "run": rec.to_dict() if rec else None,
            "schedule": sched.to_dict(),
        }


def get_scheduler_overview(history_limit: int = 15) -> dict:
    sched = get_or_create_schedule()
    runs = (
        MonitoringRun.query.order_by(MonitoringRun.started_at.desc(), MonitoringRun.id.desc())
        .limit(history_limit)
        .all()
    )
    thread_alive = _scheduler_thread is not None and _scheduler_thread.is_alive()
    return {
        "schedule": sched.to_dict(),
        "thread_active": thread_alive,
        "thread_configured": bool(current_app.config.get("SCHEDULER_ENABLED", False)),
        "cron_secret_configured": bool(current_app.config.get("CRON_SECRET")),
        "cron_endpoint": "/api/quality/cron/run",
        "recent_runs": [r.to_dict() for r in runs],
    }


def _scheduler_loop(app):
    poll_seconds = max(5, int(app.config.get("SCHEDULER_POLL_SECONDS", 30)))
    while not _stop_event.wait(poll_seconds):
        try:
            with app.app_context():
                execute_scheduled_scan(
                    trigger_type="scheduler",
                    actor_name="DataGuard Background Scheduler",
                    enforce_due=True,
                )
        except Exception:
            # Never let a transient error kill the background monitoring loop
            continue


def start_background_scheduler(app) -> bool:
    """Start the lightweight in-process monitoring daemon thread once per process."""
    global _scheduler_thread
    if app.config.get("TESTING"):
        return False
    if not app.config.get("SCHEDULER_ENABLED", False):
        return False

    with _scheduler_lock:
        if _scheduler_thread is not None and _scheduler_thread.is_alive():
            return True
        _stop_event.clear()
        _scheduler_thread = threading.Thread(
            target=_scheduler_loop,
            args=(app,),
            name="dataguard-monitor-scheduler",
            daemon=True,
        )
        _scheduler_thread.start()
        atexit.register(stop_background_scheduler)
        return True


def stop_background_scheduler():
    _stop_event.set()
