from pathlib import Path
import pandas as pd
from flask import Blueprint, current_app, jsonify, request
from sqlalchemy import asc, desc
from app.models import db
from app.models.entities import DataAsset, LineageRelationship, QualityResult, TrustScore, utcnow
from app.services.activity_service import log_activity
from app.services.dataset_service import (
    apply_profile_to_asset,
    ensure_default_quality_checks,
    generate_asset_code,
    load_asset_dataframe,
)
from app.services.lineage_service import get_downstream_impact, get_upstream_dependencies
from app.services.quality_service import run_quality_checks_for_asset
from app.services.trust_service import calculate_trust_score
from app.utils.decorators import admin_required_api, get_current_user, login_required_api
from app.utils.validators import (
    normalize_asset_name,
    sanitize_csv_filename,
    validate_email,
    validate_positive_int,
)

assets_bp = Blueprint("assets", __name__, url_prefix="/api/assets")


@assets_bp.get("")
@login_required_api
def list_assets():
    q = (request.args.get("q") or "").strip().lower()
    domain = (request.args.get("domain") or "").strip()
    health = (request.args.get("health") or "").strip().lower()
    sort_by = (request.args.get("sort_by") or "id").strip()
    order = (request.args.get("order") or "asc").strip().lower()

    query = DataAsset.query
    if domain:
        query = query.filter(DataAsset.business_domain == domain)
    if health in ("healthy", "warning", "critical"):
        query = query.filter(DataAsset.health_status == health)

    sort_map = {
        "id": DataAsset.id,
        "name": DataAsset.name,
        "domain": DataAsset.business_domain,
        "records": DataAsset.current_record_count,
        "quality": DataAsset.quality_score,
        "trust": DataAsset.trust_score,
        "health": DataAsset.health_status,
        "updated": DataAsset.last_updated_at,
    }
    col = sort_map.get(sort_by, DataAsset.id)
    query = query.order_by(desc(col) if order == "desc" else asc(col))
    assets = query.all()

    if q:
        assets = [
            a for a in assets
            if q in a.name.lower()
            or q in a.display_name.lower()
            or q in (a.description or "").lower()
            or q in a.business_domain.lower()
            or q in a.owner_name.lower()
            or q in a.asset_code.lower()
        ]

    domains = sorted({a.business_domain for a in DataAsset.query.all()})
    return jsonify({
        "assets": [a.to_dict() for a in assets],
        "domains": domains,
        "total": len(assets),
    })


@assets_bp.get("/<int:asset_id>")
@login_required_api
def get_asset(asset_id: int):
    asset = db.session.get(DataAsset, asset_id)
    if not asset:
        return jsonify({"error": "Dataset not found."}), 404

    recent_results = (
        QualityResult.query.filter_by(asset_id=asset.id)
        .order_by(QualityResult.executed_at.desc(), QualityResult.id.desc())
        .limit(20)
        .all()
    )
    latest_trust = (
        TrustScore.query.filter_by(asset_id=asset.id)
        .order_by(TrustScore.calculated_at.desc(), TrustScore.id.desc())
        .first()
    )
    preview_rows = []
    if asset.file_path and Path(asset.file_path).exists():
        try:
            df = load_asset_dataframe(asset)
            preview_rows = df.head(10).fillna("").to_dict(orient="records")
        except Exception:
            preview_rows = []

    return jsonify({
        "asset": asset.to_dict(include_columns=True),
        "upstream": get_upstream_dependencies(asset.id),
        "downstream": get_downstream_impact(asset.id),
        "quality_results": [r.to_dict() for r in recent_results],
        "trust": latest_trust.to_dict() if latest_trust else calculate_trust_score(asset, persist=False),
        "preview_rows": preview_rows,
    })


@assets_bp.post("")
@login_required_api
def register_asset():
    data = request.get_json(silent=True) or {}
    try:
        name = normalize_asset_name(data.get("name", ""))
        display_name = (data.get("display_name") or name.replace("_", " ").title()).strip()
        owner_name = (data.get("owner_name") or "").strip()
        owner_email = (data.get("owner_email") or "").strip()
        business_domain = (data.get("business_domain") or "").strip()
        source_type = (data.get("source_type") or "Database Table").strip()
        storage_location = (data.get("storage_location") or "").strip()
        freshness_hours = validate_positive_int(data.get("expected_freshness_hours", 24), "Expected freshness hours", 1)
        baseline_records = validate_positive_int(data.get("baseline_record_count", 0), "Baseline record count", 0)
        if not owner_name or not business_domain or not storage_location:
            raise ValueError("Owner name, business domain, and storage location are required.")
        if owner_email and not validate_email(owner_email):
            raise ValueError("Please provide a valid owner email address.")
        if not owner_email:
            owner_email = f"{normalize_asset_name(owner_name)}@dataguard.local"
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    if DataAsset.query.filter_by(name=name).first():
        return jsonify({"error": f"Dataset '{name}' already exists."}), 409

    asset = DataAsset(
        asset_code=generate_asset_code(),
        name=name,
        display_name=display_name,
        description=(data.get("description") or "").strip(),
        business_domain=business_domain,
        owner_name=owner_name,
        owner_email=owner_email,
        source_type=source_type,
        storage_location=storage_location,
        expected_freshness_hours=freshness_hours,
        baseline_record_count=baseline_records,
        current_record_count=baseline_records,
        is_report=bool(data.get("is_report", False)),
        purpose_criticality=(data.get("purpose_criticality") or "operational_etl").strip(),
        health_status="healthy",
        quality_score=100.0,
        trust_score=95.0,
        last_updated_at=utcnow(),
    )
    db.session.add(asset)
    db.session.flush()
    ensure_default_quality_checks(asset)

    # Optional lineage upstream link
    upstream_id = data.get("upstream_asset_id")
    if upstream_id:
        up = db.session.get(DataAsset, int(upstream_id))
        if up and up.id != asset.id:
            db.session.add(
                LineageRelationship(
                    upstream_asset_id=up.id,
                    downstream_asset_id=asset.id,
                    relationship_type=(data.get("relationship_type") or "etl_transform").strip(),
                    transformation_notes=f"Registered upstream link from {up.name} to {asset.name}.",
                )
            )

    calculate_trust_score(asset, persist=True)
    user = get_current_user()
    log_activity(
        action_type="asset_registered",
        entity_type="data_asset",
        entity_id=asset.asset_code,
        user=user,
        description=f"Registered new dataset '{asset.name}' ({asset.business_domain}).",
        commit=True,
    )
    return jsonify({"asset": asset.to_dict(include_columns=True)}), 201


@assets_bp.put("/<int:asset_id>")
@login_required_api
def update_asset(asset_id: int):
    asset = db.session.get(DataAsset, asset_id)
    if not asset:
        return jsonify({"error": "Dataset not found."}), 404

    data = request.get_json(silent=True) or {}
    try:
        if "display_name" in data and data["display_name"]:
            asset.display_name = str(data["display_name"]).strip()[:160]
        if "description" in data:
            asset.description = str(data["description"]).strip()
        if "business_domain" in data and data["business_domain"]:
            asset.business_domain = str(data["business_domain"]).strip()[:80]
        if "owner_name" in data and data["owner_name"]:
            asset.owner_name = str(data["owner_name"]).strip()[:120]
        if "owner_email" in data and data["owner_email"]:
            if not validate_email(data["owner_email"]):
                raise ValueError("Invalid owner email format.")
            asset.owner_email = str(data["owner_email"]).strip()[:120]
        if "source_type" in data and data["source_type"]:
            asset.source_type = str(data["source_type"]).strip()[:64]
        if "storage_location" in data and data["storage_location"]:
            asset.storage_location = str(data["storage_location"]).strip()[:255]
        if "expected_freshness_hours" in data:
            asset.expected_freshness_hours = validate_positive_int(
                data["expected_freshness_hours"], "Expected freshness hours", 1
            )
        if "is_report" in data:
            asset.is_report = bool(data["is_report"])
        if "purpose_criticality" in data and data["purpose_criticality"]:
            asset.purpose_criticality = str(data["purpose_criticality"]).strip()[:48]
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    ensure_default_quality_checks(asset)
    calculate_trust_score(asset, persist=True)
    log_activity(
        action_type="asset_updated",
        entity_type="data_asset",
        entity_id=asset.asset_code,
        user=get_current_user(),
        description=f"Updated metadata for dataset '{asset.name}'.",
        commit=True,
    )
    return jsonify({"asset": asset.to_dict(include_columns=True)})


@assets_bp.delete("/<int:asset_id>")
@admin_required_api
def delete_asset(asset_id: int):
    asset = db.session.get(DataAsset, asset_id)
    if not asset:
        return jsonify({"error": "Dataset not found."}), 404
    code, name = asset.asset_code, asset.name
    db.session.delete(asset)
    log_activity(
        action_type="asset_deleted",
        entity_type="data_asset",
        entity_id=code,
        user=get_current_user(),
        description=f"Deleted dataset '{name}' ({code}) from catalog.",
        commit=True,
    )
    return jsonify({"message": f"Dataset '{name}' deleted."})


@assets_bp.post("/upload")
@login_required_api
def upload_and_profile_csv():
    if "file" not in request.files:
        return jsonify({"error": "No CSV file provided."}), 400
    f = request.files["file"]
    if not f.filename:
        return jsonify({"error": "Empty filename."}), 400
    try:
        safe_name = sanitize_csv_filename(f.filename)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    upload_dir = Path(current_app.config["UPLOAD_FOLDER"])
    upload_dir.mkdir(parents=True, exist_ok=True)
    target_path = upload_dir / safe_name
    f.save(str(target_path))

    try:
        df = pd.read_csv(target_path, low_memory=False)
    except Exception as exc:
        target_path.unlink(missing_ok=True)
        return jsonify({"error": f"Failed to parse CSV file: {exc}"}), 400

    if df.empty or len(df.columns) == 0:
        target_path.unlink(missing_ok=True)
        return jsonify({"error": "Uploaded CSV file contains no rows or columns."}), 400

    # Check if updating an existing dataset or registering a new one
    asset_id = request.form.get("asset_id")
    if asset_id:
        asset = db.session.get(DataAsset, int(asset_id))
        if not asset:
            return jsonify({"error": "Target dataset not found."}), 404
        asset.file_path = str(target_path.resolve())
        asset.storage_location = f"upload://{safe_name}"
        set_baseline = request.form.get("set_as_baseline", "false").lower() == "true"
        profile = apply_profile_to_asset(asset, df, set_as_baseline=set_baseline, update_timestamp=True)
        scan = run_quality_checks_for_asset(asset, create_incidents=True, user=get_current_user())
        return jsonify({"asset": asset.to_dict(include_columns=True), "profile": profile, "quality_scan": scan})

    # Register new dataset from CSV
    raw_name = request.form.get("name") or Path(safe_name).stem
    try:
        name = normalize_asset_name(raw_name)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    if DataAsset.query.filter_by(name=name).first():
        name = f"{name}_{int(utcnow().timestamp()) % 10000}"

    display_name = (request.form.get("display_name") or name.replace("_", " ").title()).strip()
    user = get_current_user()
    asset = DataAsset(
        asset_code=generate_asset_code(),
        name=name,
        display_name=display_name,
        description=(request.form.get("description") or f"Uploaded and profiled CSV dataset ({safe_name}).").strip(),
        business_domain=(request.form.get("business_domain") or "Analytics").strip(),
        owner_name=(request.form.get("owner_name") or (user.full_name if user else "Data Owner")).strip(),
        owner_email=(request.form.get("owner_email") or (user.email if user else "owner@dataguard.local")).strip(),
        source_type="CSV Upload",
        storage_location=f"upload://{safe_name}",
        file_path=str(target_path.resolve()),
        expected_freshness_hours=validate_positive_int(request.form.get("expected_freshness_hours", 24), "Freshness hours", 1),
        is_report=request.form.get("is_report", "false").lower() == "true",
        purpose_criticality=(request.form.get("purpose_criticality") or "exploratory").strip(),
        health_status="healthy",
        last_updated_at=utcnow(),
    )
    db.session.add(asset)
    db.session.flush()
    profile = apply_profile_to_asset(asset, df, set_as_baseline=True, update_timestamp=True)
    scan = run_quality_checks_for_asset(asset, create_incidents=False, user=user)

    log_activity(
        action_type="csv_uploaded",
        entity_type="data_asset",
        entity_id=asset.asset_code,
        user=user,
        description=f"Uploaded and profiled '{safe_name}' as dataset '{asset.name}' ({profile['row_count']:,} rows, {profile['column_count']} columns).",
        commit=True,
    )
    return jsonify({"asset": asset.to_dict(include_columns=True), "profile": profile, "quality_scan": scan}), 201
