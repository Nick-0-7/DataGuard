from pathlib import Path
from flask import Blueprint, current_app, jsonify, request
from app.services.simulation_service import inject_anomaly, reset_demo_state
from app.utils.decorators import admin_required_api, get_current_user, login_required_api

simulation_bp = Blueprint("simulation", __name__, url_prefix="/api/simulation")


@simulation_bp.post("/inject")
@login_required_api
def trigger_simulation():
    data = request.get_json(silent=True) or {}
    asset_name = (data.get("asset_name") or "sales_orders_raw").strip()
    anomaly_type = (data.get("anomaly_type") or "volume_drop").strip()
    params = data.get("params") or {}

    try:
        result = inject_anomaly(
            asset_name=asset_name,
            anomaly_type=anomaly_type,
            user=get_current_user(),
            params=params,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except FileNotFoundError as exc:
        return jsonify({"error": str(exc)}), 404

    return jsonify(result), 201


@simulation_bp.post("/reset")
@admin_required_api
def reset_demo():
    sample_dir = Path(current_app.config["SAMPLE_DATA_FOLDER"])
    result = reset_demo_state(sample_dir=sample_dir, user=get_current_user())
    return jsonify({
        "message": "Demo environment reset to clean baseline state (sales_orders_raw = 10,000 records).",
        "result": {k: v for k, v in result.items() if k != "generated_credentials"},
    })
