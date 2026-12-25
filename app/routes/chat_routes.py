from flask import Blueprint, jsonify, request
from app.services.ai_rca_service import get_llm_status
from app.services.chat_service import (
    ask_copilot,
    clear_chat_history,
    get_chat_history,
)
from app.utils.decorators import get_current_user, login_required_api

chat_bp = Blueprint("chat", __name__, url_prefix="/api/chat")


@chat_bp.get("/history")
@login_required_api
def chat_history():
    user = get_current_user()
    return jsonify({
        "messages": get_chat_history(user.id),
        "ai_status": get_llm_status(),
    })


@chat_bp.post("")
@login_required_api
def chat_send():
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    message = data.get("message", "")
    page_context = data.get("page_context", "")

    try:
        result = ask_copilot(user=user, message=message, page_context=page_context)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    return jsonify(result)


@chat_bp.delete("/history")
@login_required_api
def chat_clear():
    user = get_current_user()
    deleted = clear_chat_history(user.id)
    return jsonify({"message": "Conversation cleared.", "deleted": deleted})
