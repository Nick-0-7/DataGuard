from collections import defaultdict
import hmac
from flask import Blueprint, current_app, jsonify, request
from app.models import db
from app.models.entities import DataAsset, QualityCheck, QualityResult
from app.services.quality_service import run_quality_checks_all, run_quality_checks_for_asset
from app.services.scheduler_service import (
    execute_scheduled_scan,
    get_scheduler_overview,
    update_schedule,
)
from app.utils.decorators import admin_required_api, get_current_user, login_required_api

quality_bp = Blueprint("quality", __name__, url_prefix="/api/quality")


@quality_bp.get("/overview")
@login_required_api
def quality_overview():
    asset_id = request.args.get("asset_id", type=int)
    assets = DataAsset.query.order_by(DataAsset.id.asc()).all()

    results_q = QualityResult.query
    if asset_id:
        results_q = results_q.filter_by(asset_id=asset_id)
    results = results_q.order_by(QualityResult.executed_at.desc(), QualityResult.id.desc()).limit(120).all()

    # Latest result per (asset, check_type)
    latest_by_asset = defaultdict(dict)
    for r in results:
        if r.check_type not in latest_by_asset[r.asset_id]:
            latest_by_asset[r.asset_id][r.check_type] = r.to_dict()

    asset_summaries = []
    for a in assets:
        if asset_id and a.id != asset_id:
            continue
        asset_summaries.append({
            "asset": a.to_dict(),
            "checks": latest_by_asset.get(a.id, {}),
        })

    # Trend series grouped by date
    trend_map = defaultdict(list)
    for r in sorted(results, key=lambda x: x.executed_at):
        trend_map[r.executed_at.strftime("%Y-%m-%d %H:%M")].append(float(r.score))
    trend = [
        {"label": label, "avg_score": round(sum(vals) / len(vals), 1)}
        for label, vals in list(trend_map.items())[-15:]
    ]

    # Breakdown by check type (latest pass/warn/fail counts)
    type_counts = {t: {"pass": 0, "warning": 0, "fail": 0} for t in ("freshness", "volume", "schema", "missing_values")}
    for a_id, checks in latest_by_asset.items():
        for ctype, cdict in checks.items():
            if ctype in type_counts and cdict["status"] in type_counts[ctype]:
                type_counts[ctype][cdict["status"]] += 1

    # Freshness monitoring snapshot
    freshness_rows = []
    for a in assets:
        f_chk = latest_by_asset.get(a.id, {}).get("freshness")
        hours_since = f_chk["details"].get("hours_since_update", 0) if f_chk and f_chk.get("details") else 0
        freshness_rows.append({
            "name": a.name,
            "hours_since_update": hours_since,
            "expected_sla_hours": a.expected_freshness_hours,
            "status": f_chk["status"] if f_chk else "pass",
        })

    return jsonify({
        "summaries": asset_summaries,
        "recent_results": [r.to_dict() for r in results[:40]],
        "trend": trend,
        "type_counts": type_counts,
        "freshness_snapshot": freshness_rows,
        "checks_configured": QualityCheck.query.count(),
    })


@quality_bp.post("/run")
@login_required_api
def run_all_checks():
    user = get_current_user()
    outputs = run_quality_checks_all(actor_name=user.full_name if user else "Quality Monitor", user=user)
    return jsonify({
        "message": f"Executed quality checks across {len(outputs)} datasets.",
        "scans": outputs,
    })


@quality_bp.post("/run/<int:asset_id>")
@login_required_api
def run_asset_checks(asset_id: int):
    asset = db.session.get(DataAsset, asset_id)
    if not asset:
        return jsonify({"error": "Dataset not found."}), 404
    user = get_current_user()
    scan = run_quality_checks_for_asset(
        asset,
        create_incidents=True,
        actor_name=user.full_name if user else "Quality Monitor",
        user=user,
    )
    return jsonify(scan)


@quality_bp.get("/schedule")
@login_required_api
def get_schedule():
    return jsonify(get_scheduler_overview())


@quality_bp.put("/schedule")
@admin_required_api
def save_schedule():
    data = request.get_json(silent=True) or {}
    interval = data.get("interval_minutes")
    if interval is not None:
        try:
            interval = int(interval)
        except (TypeError, ValueError):
            return jsonify({"error": "interval_minutes must be a valid integer."}), 400
    is_enabled = data.get("is_enabled")
    if is_enabled is not None:
        is_enabled = bool(is_enabled)
    create_incidents = data.get("create_incidents")
    if create_incidents is not None:
        create_incidents = bool(create_incidents)

    try:
        update_schedule(
            is_enabled=is_enabled,
            interval_minutes=interval,
            create_incidents=create_incidents,
            user=get_current_user(),
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    return jsonify({
        "message": "Automated monitoring schedule updated.",
        **get_scheduler_overview(),
    })


def _has_valid_cron_secret() -> bool:
    configured = (current_app.config.get("CRON_SECRET") or "").strip()
    if not configured:
        return False
    header_token = (request.headers.get("X-Cron-Secret") or "").strip()
    auth_header = (request.headers.get("Authorization") or "").strip()
    if auth_header.lower().startswith("bearer "):
        bearer_token = auth_header[7:].strip()
    else:
        bearer_token = ""
    candidate = header_token or bearer_token
    if not candidate:
        return False
    return hmac.compare_digest(candidate, configured)


@quality_bp.post("/cron/run")
def cron_run_quality_checks():
    """Cron-triggered or admin-triggered automated quality scan endpoint.

    Authenticate using either:
      - `X-Cron-Secret: <CRON_SECRET>` header (or `Authorization: Bearer <CRON_SECRET>`)
      - An authenticated administrator session
    """
    user = get_current_user()
    via_secret = _has_valid_cron_secret()
    via_admin = bool(user and user.is_active and user.role == "admin")

    if not via_secret and not via_admin:
        if user and user.is_active:
            return jsonify({"error": "Administrator privileges or valid cron secret required."}), 403
        return jsonify({"error": "Valid X-Cron-Secret header or administrator session required."}), 401

    data = request.get_json(silent=True) or {}
    enforce_due = bool(data.get("enforce_due", False))
    create_incidents = data.get("create_incidents")
    if create_incidents is not None:
        create_incidents = bool(create_incidents)

    trigger_type = "cron" if via_secret else "manual"
    actor_name = "External Cron Trigger" if via_secret else (user.full_name if user else "Administrator")

    result = execute_scheduled_scan(
        trigger_type=trigger_type,
        actor_name=actor_name,
        user=user if via_admin and not via_secret else None,
        create_incidents=create_incidents,
        enforce_due=enforce_due,
    )
    code = 200 if result.get("status") != "error" else 500
    return jsonify(result), code
