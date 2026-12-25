from collections import deque
from app.models import db
from app.models.entities import DataAsset, Incident, LineageRelationship


def _build_adjacency():
    edges = LineageRelationship.query.all()
    upstream_map: dict[int, list[LineageRelationship]] = {}
    downstream_map: dict[int, list[LineageRelationship]] = {}
    for edge in edges:
        downstream_map.setdefault(edge.upstream_asset_id, []).append(edge)
        upstream_map.setdefault(edge.downstream_asset_id, []).append(edge)
    return upstream_map, downstream_map, edges


def get_upstream_dependencies(asset_id: int) -> list[dict]:
    upstream_map, _, _ = _build_adjacency()
    visited = set()
    queue = deque([(asset_id, [asset_id], 0)])
    results = []

    while queue:
        curr_id, path, depth = queue.popleft()
        for edge in upstream_map.get(curr_id, []):
            up = edge.upstream_asset
            if not up or up.id in visited:
                continue
            visited.add(up.id)
            new_path = [up.id] + path
            results.append({
                "asset": up.to_dict(),
                "depth": depth + 1,
                "relationship_type": edge.relationship_type,
                "transformation_notes": edge.transformation_notes or "",
                "path_ids": new_path,
            })
            queue.append((up.id, new_path, depth + 1))

    # Attach human-readable path names
    all_assets = {a.id: a.name for a in DataAsset.query.all()}
    for item in results:
        item["path_names"] = [all_assets.get(pid, str(pid)) for pid in item["path_ids"]]
    results.sort(key=lambda x: (x["depth"], x["asset"]["name"]))
    return results


def get_downstream_impact(asset_id: int) -> dict:
    source_asset = db.session.get(DataAsset, asset_id)
    if not source_asset:
        return {"source_asset": None, "affected_assets": [], "affected_reports": [], "impact_paths": []}

    _, downstream_map, _ = _build_adjacency()
    all_assets = {a.id: a for a in DataAsset.query.all()}

    visited = set()
    queue = deque([(asset_id, [asset_id], 0)])
    affected = []
    impact_paths = []

    while queue:
        curr_id, path, depth = queue.popleft()
        for edge in downstream_map.get(curr_id, []):
            down = all_assets.get(edge.downstream_asset_id)
            if not down or down.id in visited:
                continue
            visited.add(down.id)
            new_path = path + [down.id]
            path_names = [all_assets[pid].name for pid in new_path if pid in all_assets]
            severity_hint = _estimate_business_impact(down, depth + 1)

            entry = {
                "asset_id": down.id,
                "asset_code": down.asset_code,
                "name": down.name,
                "display_name": down.display_name,
                "business_domain": down.business_domain,
                "owner_name": down.owner_name,
                "owner_email": down.owner_email,
                "is_report": bool(down.is_report),
                "purpose_criticality": down.purpose_criticality,
                "health_status": down.health_status,
                "trust_score": round(down.trust_score or 0.0, 1),
                "depth": depth + 1,
                "relationship_type": edge.relationship_type,
                "transformation_notes": edge.transformation_notes or "",
                "path_ids": new_path,
                "path_names": path_names,
                "path_display": " -> ".join(path_names),
                "business_impact": severity_hint["label"],
                "impact_level": severity_hint["level"],
            }
            affected.append(entry)
            impact_paths.append(entry["path_display"])
            queue.append((down.id, new_path, depth + 1))

    affected.sort(key=lambda x: (x["depth"], not x["is_report"], x["name"]))
    affected_reports = [a for a in affected if a["is_report"]]

    return {
        "source_asset": source_asset.to_dict(),
        "total_affected": len(affected),
        "total_reports_affected": len(affected_reports),
        "affected_assets": affected,
        "affected_reports": affected_reports,
        "impact_paths": impact_paths,
        "affected_node_ids": [source_asset.id] + [a["asset_id"] for a in affected],
    }


def _estimate_business_impact(asset: DataAsset, depth: int) -> dict:
    if asset.purpose_criticality == "financial_reporting":
        return {
            "level": "critical",
            "label": "High — Direct impact on financial reporting figures and executive close decisions.",
        }
    if asset.purpose_criticality == "executive_analytics":
        return {
            "level": "high",
            "label": "Elevated — May distort planning models, KPI trends, or forward-looking forecasts.",
        }
    if asset.is_report:
        return {
            "level": "high",
            "label": "Elevated — Downstream business report relies on this data feed.",
        }
    if depth == 1:
        return {
            "level": "medium",
            "label": "Moderate — Immediate downstream ETL asset may ingest incomplete or corrupted records.",
        }
    return {
        "level": "low",
        "label": "Indirect — Propagated dependency several hops downstream.",
    }


def would_create_cycle(upstream_asset_id: int, downstream_asset_id: int) -> bool:
    """Return True if adding upstream -> downstream would introduce a cycle in the DAG."""
    if upstream_asset_id == downstream_asset_id:
        return True
    _, downstream_map, _ = _build_adjacency()
    visited = set()
    queue = deque([downstream_asset_id])
    while queue:
        curr = queue.popleft()
        if curr == upstream_asset_id:
            return True
        if curr in visited:
            continue
        visited.add(curr)
        for edge in downstream_map.get(curr, []):
            if edge.downstream_asset_id not in visited:
                queue.append(edge.downstream_asset_id)
    return False


def build_cytoscape_graph(focus_asset_id: int | None = None, incident_id: int | None = None) -> dict:
    assets = DataAsset.query.order_by(DataAsset.id.asc()).all()
    edges = LineageRelationship.query.all()

    highlighted_nodes = set()
    highlighted_edges = set()
    origin_id = focus_asset_id

    if incident_id:
        inc = db.session.get(Incident, incident_id)
        if inc:
            origin_id = inc.asset_id

    if origin_id:
        highlighted_nodes.add(origin_id)
        impact = get_downstream_impact(origin_id)
        for item in impact["affected_assets"]:
            highlighted_nodes.add(item["asset_id"])
        # Highlight every edge connecting nodes inside the impacted subgraph
        for edge in edges:
            if edge.upstream_asset_id in highlighted_nodes and edge.downstream_asset_id in highlighted_nodes:
                highlighted_edges.add((edge.upstream_asset_id, edge.downstream_asset_id))

    # Active incident count per asset
    open_incidents = Incident.query.filter(Incident.status.in_(["open", "investigating"])).all()
    incident_counts: dict[int, int] = {}
    for inc in open_incidents:
        incident_counts[inc.asset_id] = incident_counts.get(inc.asset_id, 0) + 1

    # Compute topological layer rank for crisp left-to-right layout
    in_degree = {a.id: 0 for a in assets}
    out_map = {a.id: [] for a in assets}
    for e in edges:
        if e.downstream_asset_id in in_degree and e.upstream_asset_id in out_map:
            in_degree[e.downstream_asset_id] += 1
            out_map[e.upstream_asset_id].append(e.downstream_asset_id)

    layers = {}
    q = deque([aid for aid, deg in in_degree.items() if deg == 0])
    while q:
        curr = q.popleft()
        curr_layer = layers.get(curr, 0)
        for nxt in out_map.get(curr, []):
            layers[nxt] = max(layers.get(nxt, 0), curr_layer + 1)
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                q.append(nxt)

    elements = []
    for asset in assets:
        is_origin = origin_id == asset.id
        is_impacted = asset.id in highlighted_nodes and not is_origin
        elements.append({
            "data": {
                "id": f"asset_{asset.id}",
                "asset_id": asset.id,
                "asset_code": asset.asset_code,
                "label": asset.display_name,
                "name": asset.name,
                "domain": asset.business_domain,
                "owner": asset.owner_name,
                "source_type": asset.source_type,
                "record_count": asset.current_record_count,
                "health_status": asset.health_status,
                "quality_score": round(asset.quality_score or 0.0, 1),
                "trust_score": round(asset.trust_score or 0.0, 1),
                "is_report": bool(asset.is_report),
                "open_incidents": incident_counts.get(asset.id, 0),
                "layer": layers.get(asset.id, 0),
                "highlighted": "origin" if is_origin else ("impacted" if is_impacted else "none"),
            }
        })

    for edge in edges:
        is_hl = (edge.upstream_asset_id, edge.downstream_asset_id) in highlighted_edges
        elements.append({
            "data": {
                "id": f"edge_{edge.id}",
                "source": f"asset_{edge.upstream_asset_id}",
                "target": f"asset_{edge.downstream_asset_id}",
                "relationship_type": edge.relationship_type,
                "transformation_notes": edge.transformation_notes or "",
                "highlighted": is_hl,
            }
        })

    return {
        "elements": elements,
        "node_count": len(assets),
        "edge_count": len(edges),
        "focus_asset_id": origin_id,
        "highlighted_asset_ids": sorted(highlighted_nodes),
    }
