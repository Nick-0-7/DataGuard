from functools import wraps
from flask import jsonify, redirect, request, session, url_for
from app.models.entities import User
from app.models import db


def get_current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    return db.session.get(User, user_id)


def login_required_api(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        user = get_current_user()
        if not user or not user.is_active:
            return jsonify({"error": "Authentication required."}), 401
        return fn(*args, **kwargs)

    return wrapper


def admin_required_api(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        user = get_current_user()
        if not user or not user.is_active:
            return jsonify({"error": "Authentication required."}), 401
        if user.role != "admin":
            return jsonify(
                {
                    "error": "Administrator privileges required for this action.",
                    "required_role": "admin",
                    "current_role": user.role,
                }
            ), 403
        return fn(*args, **kwargs)

    return wrapper


def login_required_page(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        user = get_current_user()
        if not user or not user.is_active:
            return redirect(url_for("web.login_page", next=request.path))
        return fn(*args, **kwargs)

    return wrapper
