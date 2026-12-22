from collections import defaultdict
from flask import Blueprint, jsonify, request
from app.models import db
from app.models.entities import DataAsset, TrustScore
from app.services.trust_service import calculate_trust_score, recalculate_all_trust_scores
from app.utils.decorators import login_required_api

trust_bp = Blueprint("trust", __name__, url_prefix="/api/trust")


@trust_bp.get("")
@login_required_api
def trust_overview():
    assets = DataAsset.query.order_by(DataAsset.id.asc()).all()
    snapshots = []
    for asset in assets:
        latest = (
            TrustScore.query.filter_by(asset_id=asset.id)
            .order_by(TrustScore.calculated_at.desc(), TrustScore.id.desc())
            .first()
        )
        snap = latest.to_dict() if latest else calculate_trust_score(asset, persist=False)
        snap["business_domain"] = asset.business_domain
        snap["owner_name"] = asset.owner_name
        snap["health_status"] = asset.health_status
        snap["is_report"] = bool(asset.is_report)
        snap["purpose_criticality"] = asset.purpose_criticality
        snapshots.append(snap)

    overall_avg = round(sum(s["overall_score"] for s in snapshots) / len(snapshots), 1) if snapshots else 0.0
    dim_avgs = {
        "freshness": round(sum(s["freshness_score"] for s in snapshots) / len(snapshots), 1) if snapshots else 0.0,
        "quality": round(sum(s["quality_score"] for s in snapshots) / len(snapshots), 1) if snapshots else 0.0,
        "lineage": round(sum(s["lineage_score"] for s in snapshots) / len(snapshots), 1) if snapshots else 0.0,
        "governance": round(sum(s["governance_score"] for s in snapshots) / len(snapshots), 1) if snapshots else 0.0,
    }

    # Historical trust trend
    asset_id = request.args.get("asset_id", type=int)
    hist_q = TrustScore.query
    if asset_id:
        hist_q = hist_q.filter_by(asset_id=asset_id)
    hist_rows = hist_q.order_by(TrustScore.calculated_at.asc()).all()
    day_map = defaultdict(list)
    for row in hist_rows:
        day_map[row.calculated_at.strftime("%Y-%m-%d %H:%M")].append(float(row.overall_score))
    history = [
        {"label": k, "score": round(sum(v) / len(v), 1)}
        for k, v in list(day_map.items())[-14:]
    ]

    return jsonify({
        "overall_trust_score": overall_avg,
        "overall_tier": "high" if overall_avg >= 80 else ("moderate" if overall_avg >= 60 else "low"),
        "dimension_averages": dim_avgs,
        "weights": {"freshness": 0.25, "quality": 0.35, "lineage": 0.20, "governance": 0.20},
        "disclaimer": (
            "DataGuard trust scores are transparent, rule-based indicators reflecting freshness, quality, "
            "lineage, and governance signals. They are decision aids, not guarantees of business correctness."
        ),
        "assets": snapshots,
        "history": history,
    })


@trust_bp.get("/<int:asset_id>")
@login_required_api
def trust_for_asset(asset_id: int):
    asset = db.session.get(DataAsset, asset_id)
    if not asset:
        return jsonify({"error": "Dataset not found."}), 404
    history = (
        TrustScore.query.filter_by(asset_id=asset_id)
        .order_by(TrustScore.calculated_at.asc())
        .all()
    )
    current = history[-1].to_dict() if history else calculate_trust_score(asset, persist=False)
    return jsonify({
        "asset": asset.to_dict(),
        "current": current,
        "history": [h.to_dict() for h in history[-20:]],
    })


@trust_bp.post("/recalculate")
@login_required_api
def recalculate():
    results = recalculate_all_trust_scores(persist=True)
    db.session.commit()
    return jsonify({"message": "Recalculated trust scores for all datasets.", "scores": results})
