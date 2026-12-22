from flask import Blueprint, jsonify, request, session
from werkzeug.security import check_password_hash
from app.models.entities import User
from app.services.activity_service import log_activity
from app.utils.decorators import get_current_user, login_required_api

auth_bp = Blueprint("auth", __name__, url_prefix="/api/auth")


@auth_bp.post("/login")
def login():
    data = request.get_json(silent=True) or {}
    identifier = (data.get("username") or data.get("email") or "").strip()
    password = data.get("password") or ""

    if not identifier or not password:
        return jsonify({"error": "Username/email and password are required."}), 400

    user = User.query.filter(
        (User.username == identifier) | (User.email == identifier)
    ).first()
    if not user or not user.is_active or not check_password_hash(user.password_hash, password):
        return jsonify({"error": "Invalid credentials."}), 401

    session["user_id"] = user.id
    session["role"] = user.role
    session.permanent = bool(data.get("remember_me", False))
    log_activity(
        action_type="user_login",
        entity_type="user",
        entity_id=user.id,
        user=user,
        description=f"{user.full_name} ({user.role}) signed in to DataGuard.",
        commit=True,
    )
    return jsonify({"user": user.to_dict()})


@auth_bp.post("/logout")
def logout():
    user = get_current_user()
    if user:
        log_activity(
            action_type="user_logout",
            entity_type="user",
            entity_id=user.id,
            user=user,
            description=f"{user.full_name} signed out.",
            commit=True,
        )
    session.clear()
    return jsonify({"message": "Signed out successfully."})


@auth_bp.get("/me")
@login_required_api
def me():
    return jsonify({"user": get_current_user().to_dict()})
