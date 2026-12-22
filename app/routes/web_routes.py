from flask import Blueprint, redirect, render_template, session, url_for
from app.utils.decorators import get_current_user, login_required_page

web_bp = Blueprint("web", __name__)


def _ctx(active_page: str, page_title: str, **extra):
    user = get_current_user()
    return {
        "active_page": active_page,
        "page_title": page_title,
        "current_user": user.to_dict() if user else None,
        **extra,
    }


@web_bp.get("/")
def root():
    if get_current_user():
        return redirect(url_for("web.dashboard_page"))
    return redirect(url_for("web.login_page"))


@web_bp.get("/login")
def login_page():
    if get_current_user():
        return redirect(url_for("web.dashboard_page"))
    return render_template("login.html")


@web_bp.get("/logout")
def logout_page():
    session.clear()
    return redirect(url_for("web.login_page"))


@web_bp.get("/dashboard")
@login_required_page
def dashboard_page():
    return render_template("dashboard.html", **_ctx("dashboard", "Command Dashboard"))


@web_bp.get("/catalog")
@login_required_page
def catalog_page():
    return render_template("catalog.html", **_ctx("catalog", "Data Asset Catalog"))


@web_bp.get("/assets/<int:asset_id>")
@login_required_page
def asset_detail_page(asset_id: int):
    return render_template("asset_detail.html", **_ctx("catalog", "Dataset Details", asset_id=asset_id))


@web_bp.get("/lineage")
@login_required_page
def lineage_page():
    return render_template("lineage.html", **_ctx("lineage", "Data Lineage Explorer"))


@web_bp.get("/quality")
@login_required_page
def quality_page():
    return render_template("quality.html", **_ctx("quality", "Quality Monitoring & Simulation"))


@web_bp.get("/incidents")
@login_required_page
def incidents_page():
    return render_template("incidents.html", **_ctx("incidents", "Incident Management"))


@web_bp.get("/incidents/<int:incident_id>")
@login_required_page
def incident_detail_page(incident_id: int):
    return render_template("incident_detail.html", **_ctx("incidents", "Incident Investigation", incident_id=incident_id))


@web_bp.get("/trust")
@login_required_page
def trust_page():
    return render_template("trust.html", **_ctx("trust", "Data Trust Center"))


@web_bp.get("/governance")
@login_required_page
def governance_page():
    return render_template("governance.html", **_ctx("governance", "Governance & Review Center"))
