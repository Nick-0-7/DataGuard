import os
from pathlib import Path
from app import create_app
from app.models import db

app = create_app(auto_seed=False)

if __name__ == "__main__":
    with app.app_context():
        db.create_all()
        from database.seed_data import seed_database
        seed_res = seed_database(Path(app.config["SAMPLE_DATA_FOLDER"]), reset=False)
        print(f"[DataGuard] Database backend: {app.config['DB_BACKEND'].upper()}")
        if seed_res.get("generated_credentials"):
            print("[DataGuard] Generated one-time local credentials (customize via .env):")
            for role, (uname, pw) in seed_res["generated_credentials"].items():
                print(f"  - {role.upper()}: username={uname} | password={pw}")

    port = int(os.getenv("PORT", "5000"))
    debug = os.getenv("FLASK_DEBUG", "0") == "1"
    app.run(host="127.0.0.1", port=port, debug=debug)
