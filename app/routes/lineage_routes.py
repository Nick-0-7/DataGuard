from flask import Blueprint, jsonify, request
from app.models import db
from app.models.entities import DataAsset, LineageRelationship
from app.services.activity_service import log_activity
from app.services.lineage_service import (
    build_cytoscape_graph,
    get_downstream_impact,
    get_upstream_dependencies,
    would_create_cycle,
)
from app.services.trust_service import recalculate_all_trust_scores
from app.utils.decorators import admin_required_api, get_current_user, login_required_api

lineage_bp = Blueprint("lineage", __name__, url_prefix="/api/lineage")


@lineage_bp.get("")
@login_required_api
def get_lineage_graph():
    focus_id = request.args.get("focus_asset_id", type=int)
    incident_id = request.args.get("incident_id", type=int)
    graph = build_cytoscape_graph(focus_asset_id=focus_id, incident_id=incident_id)
    return jsonify(graph)


@lineage_bp.get("/<int:asset_id>/dependencies")
@login_required_api
def get_asset_dependencies(asset_id: int):
    asset = db.session.get(DataAsset, asset_id)
    if not asset:
        return jsonify({"error": "Dataset not found."}), 404
    return jsonify({
        "asset": asset.to_dict(),
        "upstream": get_upstream_dependencies(asset_id),
        "downstream": get_downstream_impact(asset_id),
    })


@lineage_bp.post("/relationships")
@admin_required_api
def add_relationship():
    data = request.get_json(silent=True) or {}
    try:
        up_id = int(data.get("upstream_asset_id"))
        down_id = int(data.get("downstream_asset_id"))
    except (TypeError, ValueError):
        return jsonify({"error": "Valid integer upstream and downstream asset IDs are required."}), 400
    if up_id == down_id:
        return jsonify({"error": "Valid distinct upstream and downstream asset IDs are required."}), 400

    up = db.session.get(DataAsset, up_id)
    down = db.session.get(DataAsset, down_id)
    if not up or not down:
        return jsonify({"error": "One or both specified datasets do not exist."}), 404

    exists = LineageRelationship.query.filter_by(upstream_asset_id=up.id, downstream_asset_id=down.id).first()
    if exists:
        return jsonify({"error": "Lineage relationship already exists."}), 409

    if would_create_cycle(up.id, down.id):
        return jsonify({"error": f"Cannot add '{up.name}' -> '{down.name}': this would create a cycle in the lineage graph."}), 400

    edge = LineageRelationship(
        upstream_asset_id=up.id,
        downstream_asset_id=down.id,
        relationship_type=(data.get("relationship_type") or "etl_transform").strip(),
        transformation_notes=(data.get("transformation_notes") or "").strip(),
    )
    db.session.add(edge)
    recalculate_all_trust_scores(persist=True)
    log_activity(
        action_type="lineage_added",
        entity_type="lineage",
        entity_id=f"{up.name}->{down.name}",
        user=get_current_user(),
        description=f"Added lineage edge '{up.name}' -> '{down.name}'.",
        commit=True,
    )
    return jsonify({"relationship": edge.to_dict()}), 201


@lineage_bp.get("/relationships")
@login_required_api
def list_relationships():
    edges = LineageRelationship.query.order_by(LineageRelationship.id.asc()).all()
    return jsonify({"relationships": [e.to_dict() for e in edges], "total": len(edges)})


@lineage_bp.delete("/relationships/<int:edge_id>")
@admin_required_api
def delete_relationship(edge_id: int):
    edge = db.session.get(LineageRelationship, edge_id)
    if not edge:
        return jsonify({"error": "Lineage relationship not found."}), 404

    up_name = edge.upstream_asset.name if edge.upstream_asset else str(edge.upstream_asset_id)
    down_name = edge.downstream_asset.name if edge.downstream_asset else str(edge.downstream_asset_id)
    db.session.delete(edge)
    db.session.flush()
    recalculate_all_trust_scores(persist=True)
    log_activity(
        action_type="lineage_deleted",
        entity_type="lineage",
        entity_id=f"{up_name}->{down_name}",
        user=get_current_user(),
        description=f"Removed lineage edge '{up_name}' -> '{down_name}'.",
        commit=True,
    )
    return jsonify({"message": f"Removed lineage edge '{up_name}' -> '{down_name}'."})
