"""Optional, guardrailed AI-Assisted Root Cause Analysis summary service.

Layers an optional LLM narrative (Gemini or OpenAI-compatible REST API) on top of
DataGuard's deterministic, evidence-ranked rule-based RCA output.

Guardrails enforced on every summary:
  1. Strict grounding: only structured incident metadata, ranked evidence items
     with explicit EV-<rank> citation IDs, and downstream impact are sent.
  2. Citation verification: every cited ID returned by the LLM is validated
     against the incident's actual EV-# IDs; hallucinated IDs are stripped and counted.
  3. Safe deterministic fallback: if no API key is configured, LLM_PROVIDER=disabled,
     mode='deterministic', API call fails/times out, response JSON is malformed,
     or zero valid citations remain, DataGuard falls back to a deterministic summary
     built purely from the rule-ranked evidence.
  4. Persistent disclaimer: every summary carries calibrated uncertainty language
     and never claims confirmed root cause without human verification.
"""
import json
import re
import time
import urllib.error
import urllib.request
from flask import current_app
from app.models import db
from app.models.entities import Incident, IncidentAISummary, utcnow
from app.services.activity_service import log_activity
from app.services.lineage_service import get_downstream_impact

RETRYABLE_HTTP_CODES = {429, 500, 502, 503, 504}
GEMINI_FALLBACK_MODELS = ("gemini-2.5-flash-lite", "gemini-flash-latest")

DEFAULT_DISCLAIMER = (
    "This summary is a decision aid generated strictly from DataGuard's ranked rule-based evidence. "
    "It does not confirm root cause — verify upstream source logs and pipeline outputs before taking corrective action."
)


def get_llm_status() -> dict:
    """Return non-sensitive LLM configuration status for UI display."""
    cfg = current_app.config
    pref = (cfg.get("LLM_PROVIDER") or "auto").lower()
    gemini_ready = bool(cfg.get("GEMINI_API_KEY"))
    openai_ready = bool(cfg.get("OPENAI_API_KEY"))

    selected_provider = None
    selected_model = None
    if pref == "gemini" and gemini_ready:
        selected_provider = "gemini"
        selected_model = cfg.get("GEMINI_MODEL") or "gemini-2.5-flash"
    elif pref == "openai" and openai_ready:
        selected_provider = "openai"
        selected_model = cfg.get("OPENAI_MODEL") or "gpt-4o-mini"
    elif pref == "auto":
        if gemini_ready:
            selected_provider = "gemini"
            selected_model = cfg.get("GEMINI_MODEL") or "gemini-2.5-flash"
        elif openai_ready:
            selected_provider = "openai"
            selected_model = cfg.get("OPENAI_MODEL") or "gpt-4o-mini"

    return {
        "configured": selected_provider is not None,
        "provider_preference": pref,
        "active_provider": selected_provider or "rule_engine",
        "active_model": selected_model,
        "fallback_available": True,
    }


def _build_evidence_bundle(incident: Incident, impact: dict) -> tuple[dict, set[str], list[dict]]:
    evidence_rows = list(incident.evidence or [])
    valid_ids: set[str] = set()
    serialized_evidence: list[dict] = []

    for e in evidence_rows:
        cid = f"EV-{e.rank_order}"
        valid_ids.add(cid)
        serialized_evidence.append({
            "citation_id": cid,
            "evidence_db_id": e.id,
            "rank_order": e.rank_order,
            "type": e.evidence_type,
            "title": e.title,
            "summary": e.summary,
            "weight_score": round(float(e.weight_score or 0.0), 1),
            "source_asset": e.source_asset.name if e.source_asset else None,
        })

    bundle = {
        "incident_code": incident.incident_code,
        "asset_name": incident.asset.name if incident.asset else None,
        "title": incident.title,
        "issue_type": incident.issue_type,
        "severity": incident.severity,
        "status": incident.status,
        "description": incident.description,
        "rule_based_probable_root_cause": incident.probable_root_cause or "",
        "rule_based_confidence_level": incident.confidence_level,
        "rule_based_confidence_score": round(float(incident.confidence_score or 0.0), 1),
        "evidence": serialized_evidence,
        "downstream_impact": {
            "total_affected": impact.get("total_affected", 0),
            "total_reports_affected": impact.get("total_reports_affected", 0),
            "affected_assets": [a["name"] for a in (impact.get("affected_assets") or [])[:6]],
            "affected_reports": [r["name"] for r in (impact.get("affected_reports") or [])[:4]],
        },
        "recommended_steps": json.loads(incident.recommended_steps_json or "[]"),
    }
    return bundle, valid_ids, serialized_evidence


def _build_prompt(bundle: dict) -> str:
    return (
        "You are a senior data reliability engineer summarizing a DataGuard incident.\n"
        "STRICT GUARDRAILS:\n"
        "- Use ONLY facts present in the EVIDENCE JSON below. Do not invent logs, metrics, timestamps, or causes.\n"
        "- Every finding MUST cite exact citation_id values from the evidence list (e.g. \"EV-1\", \"EV-2\").\n"
        "- Use calibrated, non-definitive language (\"may indicate\", \"plausible\", \"consistent with\"). "
        "NEVER state a root cause is confirmed.\n"
        "- Output valid JSON ONLY (no markdown prose) matching this exact schema:\n"
        "{\n"
        '  "summary": "2-3 concise executive sentences referencing EV-# IDs.",\n'
        '  "cited_evidence_ids": ["EV-1", "EV-2"],\n'
        '  "key_findings": [{"statement": "...", "evidence_ids": ["EV-1"]}],\n'
        '  "recommended_next_checks": ["actionable verification step"],\n'
        '  "uncertainty_note": "1 concise sentence explaining what still needs human verification."\n'
        "}\n\n"
        f"EVIDENCE JSON:\n{json.dumps(bundle, ensure_ascii=True)}"
    )


def _strip_json_fences(raw_text: str) -> str:
    text = (raw_text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


def _call_gemini_once(prompt: str, api_key: str, model: str, timeout: int) -> str:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.15,
            "maxOutputTokens": 1500,
            "responseMimeType": "application/json",
        },
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    candidates = body.get("candidates") or []
    if not candidates:
        raise ValueError("Gemini returned no candidates.")
    parts = (candidates[0].get("content") or {}).get("parts") or []
    if not parts or not parts[0].get("text"):
        raise ValueError("Gemini returned empty text.")
    return parts[0]["text"]


def _call_gemini(prompt: str, api_key: str, model: str, timeout: int) -> str:
    """Call Gemini REST API with retry on transient 429/5xx and model fallback."""
    candidates = [model] + [m for m in GEMINI_FALLBACK_MODELS if m != model]
    last_exc = None

    for idx, candidate in enumerate(candidates):
        attempts = 2 if idx == 0 else 1
        for attempt in range(attempts):
            try:
                return _call_gemini_once(prompt, api_key, candidate, timeout)
            except urllib.error.HTTPError as exc:
                last_exc = exc
                if exc.code in RETRYABLE_HTTP_CODES:
                    if attempt < attempts - 1:
                        time.sleep(0.6)
                        continue
                    break  # try next fallback model
                if exc.code == 404 and idx < len(candidates) - 1:
                    break  # model unavailable on this key, try fallback
                raise
            except (urllib.error.URLError, TimeoutError) as exc:
                last_exc = exc
                if attempt < attempts - 1:
                    time.sleep(0.6)
                    continue
                break

    if last_exc is not None:
        raise last_exc
    raise RuntimeError("Gemini call failed with no response.")


def _call_openai(prompt: str, api_key: str, model: str, base_url: str, timeout: int) -> str:
    url = f"{base_url}/chat/completions"
    payload = {
        "model": model,
        "temperature": 0.15,
        "max_tokens": 700,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": "Return strict grounded JSON only. Never invent facts or citations."},
            {"role": "user", "content": prompt},
        ],
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    choices = body.get("choices") or []
    if not choices:
        raise ValueError("LLM endpoint returned no choices.")
    content = (choices[0].get("message") or {}).get("content")
    if not content:
        raise ValueError("LLM endpoint returned empty content.")
    return content


def _validate_and_sanitize_llm_output(raw_text: str, valid_ids: set[str]) -> dict:
    cleaned = _strip_json_fences(raw_text)
    parsed = json.loads(cleaned)
    if not isinstance(parsed, dict):
        raise ValueError("LLM response JSON must be an object.")

    summary_text = str(parsed.get("summary") or "").strip()
    if not summary_text:
        raise ValueError("LLM response missing 'summary'.")

    invalid_count = 0

    def _filter_ids(raw_list) -> list[str]:
        nonlocal invalid_count
        if not isinstance(raw_list, list):
            return []
        kept = []
        for item in raw_list:
            cid = str(item).strip().upper()
            if cid in valid_ids:
                if cid not in kept:
                    kept.append(cid)
            elif cid:
                invalid_count += 1
        return kept

    cited_ids = _filter_ids(parsed.get("cited_evidence_ids", []))
    raw_findings = parsed.get("key_findings") or []
    key_findings = []
    if isinstance(raw_findings, list):
        for f in raw_findings[:5]:
            if isinstance(f, dict):
                stmt = str(f.get("statement") or "").strip()
                f_ids = _filter_ids(f.get("evidence_ids", []))
                if stmt:
                    key_findings.append({"statement": stmt, "evidence_ids": f_ids})
                    for fid in f_ids:
                        if fid not in cited_ids:
                            cited_ids.append(fid)

    # Guardrail: require at least one valid citation when evidence exists
    if valid_ids and not cited_ids:
        raise ValueError("LLM output failed citation grounding check (0 valid EV-# citations).")

    raw_checks = parsed.get("recommended_next_checks") or []
    next_checks = [str(c).strip() for c in raw_checks[:5] if str(c).strip()] if isinstance(raw_checks, list) else []

    uncertainty_note = str(parsed.get("uncertainty_note") or "").strip() or (
        "Root cause remains probable rather than confirmed until source extraction logs and upstream ownership checks are completed."
    )

    return {
        "summary": summary_text[:1800],
        "cited_evidence_ids": cited_ids,
        "key_findings": key_findings,
        "recommended_next_checks": next_checks,
        "uncertainty_note": uncertainty_note[:600],
        "invalid_citations_stripped": invalid_count,
    }


def _build_deterministic_summary(bundle: dict, evidence_items: list[dict]) -> dict:
    top_evidence = evidence_items[:4]
    cited_ids = [e["citation_id"] for e in top_evidence]
    citation_str = ", ".join(cited_ids) if cited_ids else "none"

    asset_name = bundle.get("asset_name") or "unknown dataset"
    severity = str(bundle.get("severity") or "medium").upper()
    conf_level = bundle.get("rule_based_confidence_level") or "medium"
    conf_score = bundle.get("rule_based_confidence_score") or 0
    impact = bundle.get("downstream_impact") or {}
    affected_cnt = impact.get("total_affected", 0)
    reports_cnt = impact.get("total_reports_affected", 0)
    probable = bundle.get("rule_based_probable_root_cause") or "An anomaly was detected and requires manual investigation."

    impact_clause = (
        f" Downstream exposure covers {affected_cnt} asset(s) including {reports_cnt} business report(s)."
        if affected_cnt > 0
        else " No downstream dependent assets are currently linked."
    )
    summary_text = (
        f"[{severity}] On '{asset_name}', DataGuard's rule-based engine assessed a probable cause "
        f"({conf_level} confidence, {conf_score:.0f}%) supported by evidence {citation_str}: "
        f"{probable}{impact_clause}"
    )

    key_findings = [
        {
            "statement": f"{e['title']} (weight {e['weight_score']:.0f}): {e['summary']}",
            "evidence_ids": [e["citation_id"]],
        }
        for e in top_evidence
    ]
    next_checks = list(bundle.get("recommended_steps") or [])[:4]
    if not next_checks:
        next_checks = [
            f"Inspect source extraction and pipeline logs for '{asset_name}'.",
            "Confirm expected record counts and schema contract with the dataset owner.",
        ]

    uncertainty_note = (
        f"Deterministic rule-based summary ({conf_level} confidence, {conf_score:.0f}%): "
        "correlated signals suggest a plausible origin, not a confirmed root cause. Verify pipeline logs before remediation."
    )

    return {
        "summary": summary_text,
        "cited_evidence_ids": cited_ids,
        "key_findings": key_findings,
        "recommended_next_checks": next_checks,
        "uncertainty_note": uncertainty_note,
        "invalid_citations_stripped": 0,
    }


def generate_incident_ai_summary(
    incident: Incident,
    user=None,
    force_deterministic: bool = False,
) -> dict:
    """Generate and persist a guardrailed AI-assisted (or deterministic fallback) RCA summary."""
    impact = get_downstream_impact(incident.asset_id)
    bundle, valid_ids, serialized_evidence = _build_evidence_bundle(incident, impact)
    status = get_llm_status()

    generation_mode = "deterministic_fallback"
    provider = "rule_engine"
    model_name = None
    fallback_reason = None
    result_data = None

    if force_deterministic:
        fallback_reason = "Deterministic mode requested explicitly."
    elif not status["configured"]:
        fallback_reason = (
            "LLM provider disabled or API key not configured; used deterministic rule-based evidence summary."
        )
    else:
        cfg = current_app.config
        timeout = int(cfg.get("LLM_TIMEOUT_SECONDS", 15))
        prompt = _build_prompt(bundle)
        provider_choice = status["active_provider"]
        model_choice = status["active_model"]
        try:
            if provider_choice == "gemini":
                raw = _call_gemini(prompt, cfg["GEMINI_API_KEY"], model_choice, timeout)
            else:
                raw = _call_openai(
                    prompt,
                    cfg["OPENAI_API_KEY"],
                    model_choice,
                    cfg["OPENAI_BASE_URL"],
                    timeout,
                )
            result_data = _validate_and_sanitize_llm_output(raw, valid_ids)
            generation_mode = "llm"
            provider = provider_choice
            model_name = model_choice
        except (urllib.error.URLError, TimeoutError, ValueError, json.JSONDecodeError, KeyError) as exc:
            fallback_reason = f"LLM synthesis unavailable ({type(exc).__name__}: {str(exc)[:180]}). Fell back to deterministic evidence summary."

    if result_data is None:
        result_data = _build_deterministic_summary(bundle, serialized_evidence)

    record = IncidentAISummary(
        incident_id=incident.id,
        generation_mode=generation_mode,
        provider=provider,
        model_name=model_name,
        summary_text=result_data["summary"],
        key_findings_json=json.dumps(result_data["key_findings"]),
        recommended_checks_json=json.dumps(result_data["recommended_next_checks"]),
        cited_evidence_ids_json=json.dumps(result_data["cited_evidence_ids"]),
        invalid_citations_stripped=int(result_data.get("invalid_citations_stripped", 0)),
        uncertainty_note=result_data["uncertainty_note"],
        disclaimer=DEFAULT_DISCLAIMER,
        fallback_reason=fallback_reason,
        generated_by_id=user.id if user else None,
        generated_by_name=user.full_name if user else "DataGuard System",
        created_at=utcnow(),
    )
    db.session.add(record)
    log_activity(
        action_type="ai_rca_summary",
        entity_type="incident",
        entity_id=incident.incident_code,
        user=user,
        actor_name=user.full_name if user else "DataGuard RCA Assistant",
        description=(
            f"Generated {'LLM-assisted' if generation_mode == 'llm' else 'deterministic'} RCA summary "
            f"for {incident.incident_code} citing {len(result_data['cited_evidence_ids'])} evidence item(s)."
        ),
        metadata={
            "mode": generation_mode,
            "provider": provider,
            "model": model_name,
            "invalid_citations_stripped": result_data.get("invalid_citations_stripped", 0),
        },
    )
    db.session.commit()
    return record.to_dict()


def get_latest_ai_summary(incident_id: int) -> dict | None:
    row = (
        IncidentAISummary.query.filter_by(incident_id=incident_id)
        .order_by(IncidentAISummary.created_at.desc(), IncidentAISummary.id.desc())
        .first()
    )
    return row.to_dict() if row else None
