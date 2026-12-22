from collections import defaultdict
from flask import Blueprint, jsonify, request
from app.models import db
from app.models.entities import DataAsset, QualityCheck, QualityResult
from app.services.quality_service import run_quality_checks_all, run_quality_checks_for_asset
from app.utils.decorators import get_current_user, login_required_api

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
