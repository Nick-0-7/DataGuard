from pathlib import Path
from flask import Flask, jsonify, request
from werkzeug.middleware.proxy_fix import ProxyFix
from app.config import Config
from app.models import db


def create_app(config_class=Config, auto_seed: bool = False) -> Flask:
    app = Flask(
        __name__,
        template_folder="templates",
        static_folder="static",
    )
    app.config.from_object(config_class)
    # Trust X-Forwarded-Proto / Host headers from Railway reverse proxy
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    Path(app.config["UPLOAD_FOLDER"]).mkdir(parents=True, exist_ok=True)
    Path(app.config["SAMPLE_DATA_FOLDER"]).mkdir(parents=True, exist_ok=True)

    db.init_app(app)

    # Register blueprints
    from app.routes.auth_routes import auth_bp
    from app.routes.web_routes import web_bp
    from app.routes.dashboard_routes import dashboard_bp
    from app.routes.asset_routes import assets_bp
    from app.routes.lineage_routes import lineage_bp
    from app.routes.quality_routes import quality_bp
    from app.routes.incident_routes import incidents_bp
    from app.routes.trust_routes import trust_bp
    from app.routes.governance_routes import governance_bp
    from app.routes.simulation_routes import simulation_bp
    from app.routes.chat_routes import chat_bp

    for bp in (
        auth_bp,
        web_bp,
        dashboard_bp,
        assets_bp,
        lineage_bp,
        quality_bp,
        incidents_bp,
        trust_bp,
        governance_bp,
        simulation_bp,
        chat_bp,
    ):
        app.register_blueprint(bp)

    @app.get("/api/health")
    def healthcheck():
        return jsonify({
            "status": "ok",
            "app": "DataGuard",
            "db_backend": app.config.get("DB_BACKEND", "mysql"),
        })

    # Clean JSON error responses for API routes
    @app.errorhandler(404)
    def not_found(err):
        if request.path.startswith("/api/"):
            return jsonify({"error": "Requested resource not found."}), 404
        return ("Page not found", 404)

    @app.errorhandler(413)
    def file_too_large(err):
        return jsonify({"error": "Uploaded file exceeds maximum allowed size (16 MB)."}), 413

    @app.errorhandler(500)
    def server_error(err):
        db.session.rollback()
        if request.path.startswith("/api/"):
            return jsonify({"error": "An internal server error occurred."}), 500
        return ("Internal server error", 500)

    if auto_seed:
        with app.app_context():
            db.create_all()
            from database.seed_data import seed_database
            seed_database(Path(app.config["SAMPLE_DATA_FOLDER"]), reset=False)

    # Start optional background monitoring thread (disabled in tests unless explicitly enabled)
    if app.config.get("SCHEDULER_ENABLED") and not app.config.get("TESTING"):
        import os
        # Avoid launching twice inside Flask debug reloader parent process
        if not app.debug or os.environ.get("WERKZEUG_RUN_MAIN") == "true":
            with app.app_context():
                db.create_all()
            from app.services.scheduler_service import start_background_scheduler
            start_background_scheduler(app)

    return app
