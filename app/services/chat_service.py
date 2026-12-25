"""Grounded, read-only AI Copilot chat service for DataGuard.

Reuses the configured Gemini / OpenAI-compatible REST integration from
`ai_rca_service.py` with:
  - Live read-only context snapshot from DataGuard's MySQL/SQLite tables
  - Page-aware enrichment when viewing a specific dataset or incident
  - Strict server-side citation URL whitelist (never trusts LLM-supplied URLs)
  - Automatic deterministic fallback when no LLM is configured or on failure
  - Per-user isolated conversation history (never leaks secrets or credentials)
"""
import json
import re
import urllib.error
from flask import current_app
from app.models import db
from app.models.entities import (
    ChatMessage,
    DataAsset,
    GovernanceReview,
    Incident,
    LineageRelationship,
    TrustScore,
    utcnow,
)
from app.services.ai_rca_service import (
    _call_gemini,
    _call_openai,
    _strip_json_fences,
    get_llm_status,
)
from app.services.lineage_service import get_downstream_impact, get_upstream_dependencies
from app.services.scheduler_service import get_or_create_schedule

MAX_MESSAGE_LENGTH = 1500
MAX_HISTORY_TURNS = 6
MAX_STORED_HISTORY = 40

ASSET_PATH_RE = re.compile(r"^/assets/(\d+)")
INCIDENT_PATH_RE = re.compile(r"^/incidents/(\d+)")


def _build_live_context(user, page_context: str | None = None) -> tuple[dict, dict[str, dict]]:
    """Build a strictly non-sensitive, live DataGuard snapshot and citation whitelist."""
    assets = DataAsset.query.order_by(DataAsset.id.asc()).all()
    edges = LineageRelationship.query.all()
    open_incidents = (
        Incident.query.filter(Incident.status.in_(["open", "investigating"]))
        .order_by(Incident.detected_at.desc(), Incident.id.desc())
        .all()
    )
    recent_incidents = (
        Incident.query.order_by(Incident.detected_at.desc(), Incident.id.desc()).limit(8).all()
    )
    reviews = (
        GovernanceReview.query.order_by(GovernanceReview.created_at.desc(), GovernanceReview.id.desc())
        .limit(10)
        .all()
    )
    sched = get_or_create_schedule()

    citation_map: dict[str, dict] = {}
    asset_summaries = []
    for a in assets:
        citation_map[a.asset_code] = {
            "code": a.asset_code,
            "label": a.name,
            "url": f"/assets/{a.id}",
            "type": "asset",
        }
        latest_trust = (
            TrustScore.query.filter_by(asset_id=a.id)
            .order_by(TrustScore.calculated_at.desc(), TrustScore.id.desc())
            .first()
        )
        deductions = []
        if latest_trust and latest_trust.deductions_json:
            try:
                deductions = [d.get("reason", "") for d in json.loads(latest_trust.deductions_json)[:3]]
            except (ValueError, TypeError):
                deductions = []

        asset_summaries.append({
            "code": a.asset_code,
            "id": a.id,
            "name": a.name,
            "display_name": a.display_name,
            "domain": a.business_domain,
            "owner": a.owner_name,
            "is_report": bool(a.is_report),
            "health": a.health_status,
            "baseline_records": a.baseline_record_count,
            "current_records": a.current_record_count,
            "freshness_sla_hours": a.expected_freshness_hours,
            "quality_score": round(float(a.quality_score or 0.0), 1),
            "trust_score": round(float(a.trust_score or 0.0), 1),
            "trust_deductions": deductions,
        })

    incident_summaries = []
    for inc in recent_incidents:
        citation_map[inc.incident_code] = {
            "code": inc.incident_code,
            "label": inc.title[:48],
            "url": f"/incidents/{inc.id}",
            "type": "incident",
        }
        ev_brief = [
            {"citation_id": f"EV-{e.rank_order}", "title": e.title, "summary": e.summary, "weight": round(e.weight_score or 0.0, 1)}
            for e in list(inc.evidence or [])[:4]
        ]
        incident_summaries.append({
            "code": inc.incident_code,
            "id": inc.id,
            "asset": inc.asset.name if inc.asset else None,
            "title": inc.title,
            "issue_type": inc.issue_type,
            "severity": inc.severity,
            "status": inc.status,
            "probable_root_cause": inc.probable_root_cause or "",
            "confidence_level": inc.confidence_level,
            "confidence_score": round(float(inc.confidence_score or 0.0), 1),
            "evidence": ev_brief,
        })

    review_summaries = []
    for r in reviews:
        citation_map[r.finding_code] = {
            "code": r.finding_code,
            "label": f"{r.decision}: {r.asset.name if r.asset else 'finding'}",
            "url": "/governance",
            "type": "governance",
        }
        review_summaries.append({
            "code": r.finding_code,
            "asset": r.asset.name if r.asset else None,
            "incident_code": r.incident.incident_code if r.incident else None,
            "decision": r.decision,
            "issue_summary": r.issue_summary,
            "suggested_action": r.suggested_action,
            "notes": r.notes or "",
        })

    lineage_edges = [
        {
            "from": e.upstream_asset.name if e.upstream_asset else str(e.upstream_asset_id),
            "to": e.downstream_asset.name if e.downstream_asset else str(e.downstream_asset_id),
            "type": e.relationship_type,
        }
        for e in edges
    ]

    # Page-aware focus enrichment
    focused_context = None
    safe_path = (page_context or "").strip()[:160]
    m_asset = ASSET_PATH_RE.match(safe_path)
    m_inc = INCIDENT_PATH_RE.match(safe_path)
    if m_asset:
        a_obj = db.session.get(DataAsset, int(m_asset.group(1)))
        if a_obj:
            down = get_downstream_impact(a_obj.id)
            up = get_upstream_dependencies(a_obj.id)
            focused_context = {
                "page_type": "asset_detail",
                "asset_code": a_obj.asset_code,
                "name": a_obj.name,
                "description": a_obj.description or "",
                "upstream_names": [u["asset"]["name"] for u in up],
                "downstream_impact": [
                    {"name": d["name"], "is_report": d["is_report"], "owner": d["owner_name"], "path": d["path_display"]}
                    for d in down.get("affected_assets", [])
                ],
                "columns": [
                    {"name": c.column_name, "type": c.data_type, "null_pct": round(c.null_percentage or 0.0, 2)}
                    for c in a_obj.columns.limit(20).all()
                ],
            }
    elif m_inc:
        i_obj = db.session.get(Incident, int(m_inc.group(1)))
        if i_obj:
            down = get_downstream_impact(i_obj.asset_id)
            focused_context = {
                "page_type": "incident_detail",
                "incident_code": i_obj.incident_code,
                "asset": i_obj.asset.name if i_obj.asset else None,
                "description": i_obj.description,
                "probable_root_cause": i_obj.probable_root_cause or "",
                "downstream_reports": [r["name"] for r in down.get("affected_reports", [])],
                "evidence": [
                    {"citation_id": f"EV-{e.rank_order}", "title": e.title, "summary": e.summary}
                    for e in list(i_obj.evidence or [])
                ],
            }

    total_assets = len(assets)
    healthy_cnt = sum(1 for a in assets if a.health_status == "healthy")
    warning_cnt = sum(1 for a in assets if a.health_status == "warning")
    critical_cnt = sum(1 for a in assets if a.health_status == "critical")
    avg_trust = round(sum((a.trust_score or 0.0) for a in assets) / total_assets, 1) if total_assets else 0.0

    context = {
        "viewer_role": user.role if user else "analyst",
        "current_page": safe_path or "/dashboard",
        "focused_page_entity": focused_context,
        "summary": {
            "total_datasets": total_assets,
            "healthy_datasets": healthy_cnt,
            "warning_datasets": warning_cnt,
            "critical_datasets": critical_cnt,
            "overall_trust_score": avg_trust,
            "active_incidents": len(open_incidents),
            "pending_governance_reviews": sum(1 for r in reviews if r.decision == "pending"),
        },
        "datasets": asset_summaries,
        "lineage_edges": lineage_edges,
        "recent_incidents": incident_summaries,
        "governance_reviews": review_summaries,
        "monitoring_scheduler": {
            "is_enabled": bool(sched.is_enabled),
            "interval_minutes": sched.interval_minutes,
            "last_run_status": sched.last_run_status,
            "last_run_trigger": sched.last_run_trigger,
            "last_run_at": sched.last_run_at.isoformat() + "Z" if sched.last_run_at else None,
            "next_run_at": sched.next_run_at.isoformat() + "Z" if sched.next_run_at else None,
            "total_runs": sched.total_runs or 0,
        },
    }
    return context, citation_map


def _build_chat_prompt(question: str, context: dict, recent_history: list[dict]) -> str:
    return (
        "You are DataGuard AI Copilot, an expert, concise enterprise data observability assistant.\n"
        "STRICT RULES:\n"
        "- Answer strictly using the LIVE DATAGUARD CONTEXT JSON below. Never fabricate dataset names, counts, scores, timestamps, or incidents.\n"
        "- When referencing root causes, use calibrated language (\"may indicate\", \"probable\", \"consistent with\") — never claim confirmed root cause without human log verification.\n"
        "- You are READ-ONLY: if asked to modify data, delete datasets, reset demo, or change settings, explain clearly where the user can do that in DataGuard (and note admin role if required).\n"
        "- Cite only real codes present in the context (e.g. AST-003, INC-2026-001, FND-001).\n"
        "- Keep answers concise, structured, and easy to scan (max ~180 words).\n"
        "- Return STRICT JSON ONLY matching this exact schema:\n"
        "{\n"
        '  "answer": "Plain helpful answer text (newlines allowed, light **bold** and `code` allowed).",\n'
        '  "citation_codes": ["AST-003", "INC-2026-001"],\n'
        '  "follow_ups": ["Short suggested follow-up question 1", "Short suggested follow-up question 2"]\n'
        "}\n\n"
        f"RECENT CONVERSATION:\n{json.dumps(recent_history, ensure_ascii=True)}\n\n"
        f"LIVE DATAGUARD CONTEXT:\n{json.dumps(context, ensure_ascii=True)}\n\n"
        f"USER QUESTION:\n{question}"
    )


def _sanitize_citations(codes, citation_map: dict[str, dict]) -> list[dict]:
    if not isinstance(codes, list):
        return []
    seen = set()
    verified = []
    for raw in codes[:6]:
        key = str(raw).strip().upper()
        if key in citation_map and key not in seen:
            seen.add(key)
            verified.append(citation_map[key])
    return verified


def _deterministic_answer(question: str, context: dict, citation_map: dict[str, dict]) -> dict:
    q = question.lower()
    s = context["summary"]
    datasets = context["datasets"]
    incidents = context["recent_incidents"]
    reviews = context["governance_reviews"]
    sched = context["monitoring_scheduler"]

    # Check if user asked about a specific dataset's downstream impact
    mentioned_asset = next((d for d in datasets if d["name"].lower() in q or d["display_name"].lower() in q), None)
    if mentioned_asset and any(k in q for k in ("impact", "downstream", "depend", "affect", "report", "blast", "break")):
        impact = get_downstream_impact(mentioned_asset["id"])
        affected = impact.get("affected_assets", [])
        reports = impact.get("affected_reports", [])
        if not affected:
            return {
                "answer": f"`{mentioned_asset['name']}` ({mentioned_asset['code']}) has no downstream dependent datasets recorded in lineage.",
                "citations": _sanitize_citations([mentioned_asset["code"]], citation_map),
                "follow_ups": ["Which datasets are critical right now?", "Show overall trust score summary."],
            }
        lines = [
            f"If `{mentioned_asset['name']}` degrades, **{len(affected)} downstream asset(s)** ({len(reports)} report(s)) are exposed:"
        ]
        codes = [mentioned_asset["code"]]
        for item in affected[:6]:
            tag = " [Report]" if item["is_report"] else ""
            lines.append(f"- `{item['name']}`{tag} (owner: {item['owner_name']}) — path: `{item['path_display']}`")
            codes.append(item["asset_code"])
        return {
            "answer": "\n".join(lines),
            "citations": _sanitize_citations(codes, citation_map),
            "follow_ups": ["What is the current trust score breakdown?", "Are there any open incidents?"],
        }

    # Trust score questions
    if any(k in q for k in ("trust", "score", "deduction", "suitable")):
        if mentioned_asset:
            ded = "; ".join(x for x in mentioned_asset["trust_deductions"] if x) or "No active deductions."
            return {
                "answer": (
                    f"`{mentioned_asset['name']}` has Trust Score **{mentioned_asset['trust_score']}/100**, "
                    f"Quality Score **{mentioned_asset['quality_score']}/100**, health **{mentioned_asset['health'].upper()}**.\n"
                    f"Deductions: {ded}"
                ),
                "citations": _sanitize_citations([mentioned_asset["code"]], citation_map),
                "follow_ups": [f"What downstream assets depend on {mentioned_asset['name']}?", "Are there any open incidents?"],
            }
        ranked = sorted(datasets, key=lambda d: d["trust_score"])
        lines = [f"Overall catalog Trust Score averages **{s['overall_trust_score']}/100** across {s['total_datasets']} datasets:"]
        for d in ranked[:6]:
            lines.append(f"- `{d['name']}`: **{d['trust_score']}** ({d['health']})")
        return {
            "answer": "\n".join(lines),
            "citations": _sanitize_citations([d["code"] for d in ranked[:4]], citation_map),
            "follow_ups": ["Which datasets are unhealthy?", "What governance findings are pending?"],
        }

    # Incident / RCA questions
    if any(k in q for k in ("incident", "rca", "root cause", "anomaly", "drop", "fail")):
        if not incidents:
            return {
                "answer": "There are currently **0 incidents** recorded — all monitored datasets are healthy. You can test the workflow using **Simulate -80% Drop** in the top bar.",
                "citations": [],
                "follow_ups": ["Show overall trust score summary.", "What is the monitoring scheduler status?"],
            }
        inc = incidents[0]
        codes = [inc["code"]]
        asset_match = next((d for d in datasets if d["name"] == inc["asset"]), None)
        if asset_match:
            codes.append(asset_match["code"])
        lines = [
            f"Latest incident: **{inc['code']}** on `{inc['asset']}` ({inc['severity'].upper()}, status: {inc['status']}).",
            f"Probable root cause ({inc['confidence_level']} confidence, {inc['confidence_score']:.0f}%): {inc['probable_root_cause']}",
        ]
        if inc["evidence"]:
            top_ev = inc["evidence"][0]
            lines.append(f"Top evidence ({top_ev['citation_id']}): {top_ev['title']} — {top_ev['summary']}")
        lines.append("Note: Rule-based correlation requires human verification before confirming root cause.")
        return {
            "answer": "\n".join(lines),
            "citations": _sanitize_citations(codes, citation_map),
            "follow_ups": [f"What downstream reports depend on {inc['asset']}?", "What governance findings are pending?"],
        }

    # Governance questions
    if any(k in q for k in ("governance", "review", "finding", "approve", "pending")):
        pending = [r for r in reviews if r["decision"] == "pending"]
        if not pending:
            return {
                "answer": f"There are **0 pending governance findings** right now ({len(reviews)} total recent findings reviewed).",
                "citations": _sanitize_citations([r["code"] for r in reviews[:3]], citation_map),
                "follow_ups": ["Which datasets are unhealthy?", "Show overall trust score summary."],
            }
        lines = [f"There are **{len(pending)} pending governance finding(s)** awaiting admin review on `/governance`:"]
        for r in pending[:5]:
            lines.append(f"- **{r['code']}** (`{r['asset']}`): {r['issue_summary']}")
        return {
            "answer": "\n".join(lines),
            "citations": _sanitize_citations([r["code"] for r in pending[:4]], citation_map),
            "follow_ups": ["Summarize the latest incident.", "Show overall trust score summary."],
        }

    # Scheduler / monitoring questions
    if any(k in q for k in ("schedul", "cron", "auto", "monitor", "next run", "last run")):
        state = "ENABLED" if sched["is_enabled"] else "PAUSED"
        last_txt = f"{sched['last_run_at']} ({sched['last_run_status']})" if sched["last_run_at"] else "never"
        next_txt = sched["next_run_at"] or "not scheduled"
        return {
            "answer": (
                f"Automated Monitoring Scheduler is **{state}** (interval: every **{sched['interval_minutes']} min**).\n"
                f"- Total runs: **{sched['total_runs']}**\n- Last run: {last_txt}\n- Next due: {next_txt}\n"
                "Admins can update or trigger scans on `/quality`."
            ),
            "citations": [],
            "follow_ups": ["Which datasets are unhealthy?", "Show overall trust score summary."],
        }

    # Default overview / health question
    unhealthy = [d for d in datasets if d["health"] != "healthy"]
    lines = [
        f"DataGuard currently monitors **{s['total_datasets']} datasets**: "
        f"**{s['healthy_datasets']} healthy**, **{s['warning_datasets']} warning**, **{s['critical_datasets']} critical**. "
        f"Average Trust Score is **{s['overall_trust_score']}/100**, with **{s['active_incidents']} active incident(s)** "
        f"and **{s['pending_governance_reviews']} pending governance review(s)**."
    ]
    codes = []
    if unhealthy:
        lines.append("Attention needed on: " + ", ".join(f"`{d['name']}` ({d['health']}, trust {d['trust_score']})" for d in unhealthy[:5]) + ".")
        codes.extend(d["code"] for d in unhealthy[:4])
    return {
        "answer": "\n".join(lines),
        "citations": _sanitize_citations(codes, citation_map),
        "follow_ups": [
            "Which datasets have the lowest trust score?",
            "What downstream reports depend on sales_orders_raw?",
            "What is the monitoring scheduler status?",
        ],
    }


def get_chat_history(user_id: int, limit: int = MAX_STORED_HISTORY) -> list[dict]:
    rows = (
        ChatMessage.query.filter_by(user_id=user_id)
        .order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc())
        .limit(limit)
        .all()
    )
    rows.reverse()
    return [r.to_dict() for r in rows]


def clear_chat_history(user_id: int) -> int:
    deleted = ChatMessage.query.filter_by(user_id=user_id).delete()
    db.session.commit()
    return deleted


def ask_copilot(user, message: str, page_context: str | None = None) -> dict:
    question = (message or "").strip()
    if not question:
        raise ValueError("Message cannot be empty.")
    if len(question) > MAX_MESSAGE_LENGTH:
        raise ValueError(f"Message must be {MAX_MESSAGE_LENGTH} characters or fewer.")

    safe_page = (page_context or "").strip()[:160] or None

    # Fetch recent conversation turns before adding the new question
    prior_rows = (
        ChatMessage.query.filter_by(user_id=user.id)
        .order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc())
        .limit(MAX_HISTORY_TURNS)
        .all()
    )
    prior_rows.reverse()
    recent_history = [{"role": r.role, "content": r.content[:500]} for r in prior_rows]

    user_msg = ChatMessage(
        user_id=user.id,
        role="user",
        content=question,
        page_context=safe_page,
        created_at=utcnow(),
    )
    db.session.add(user_msg)
    db.session.flush()

    context, citation_map = _build_live_context(user, safe_page)
    llm_status = get_llm_status()

    mode = "deterministic_fallback"
    provider = "rule_engine"
    model_name = None
    payload = None

    if llm_status["configured"]:
        cfg = current_app.config
        prompt = _build_chat_prompt(question, context, recent_history)
        timeout = int(cfg.get("LLM_TIMEOUT_SECONDS", 15))
        try:
            if llm_status["active_provider"] == "gemini":
                raw = _call_gemini(prompt, cfg["GEMINI_API_KEY"], llm_status["active_model"], timeout)
            else:
                raw = _call_openai(
                    prompt,
                    cfg["OPENAI_API_KEY"],
                    llm_status["active_model"],
                    cfg["OPENAI_BASE_URL"],
                    timeout,
                )
            parsed = json.loads(_strip_json_fences(raw))
            answer_text = str(parsed.get("answer") or "").strip()
            if not answer_text:
                raise ValueError("Empty answer from LLM.")
            citations = _sanitize_citations(parsed.get("citation_codes", []), citation_map)
            raw_fu = parsed.get("follow_ups") or []
            follow_ups = [str(x).strip()[:90] for x in raw_fu[:3] if str(x).strip()] if isinstance(raw_fu, list) else []
            payload = {
                "answer": answer_text[:3000],
                "citations": citations,
                "follow_ups": follow_ups,
            }
            mode = "llm"
            provider = llm_status["active_provider"]
            model_name = llm_status["active_model"]
        except (urllib.error.URLError, TimeoutError, ValueError, json.JSONDecodeError, KeyError):
            payload = None

    if payload is None:
        payload = _deterministic_answer(question, context, citation_map)

    assistant_msg = ChatMessage(
        user_id=user.id,
        role="assistant",
        content=payload["answer"],
        generation_mode=mode,
        provider=provider,
        model_name=model_name,
        citations_json=json.dumps(payload.get("citations", [])),
        follow_ups_json=json.dumps(payload.get("follow_ups", [])),
        page_context=safe_page,
        created_at=utcnow(),
    )
    db.session.add(assistant_msg)
    db.session.commit()

    return {
        "user_message": user_msg.to_dict(),
        "assistant_message": assistant_msg.to_dict(),
        "ai_status": llm_status,
    }
