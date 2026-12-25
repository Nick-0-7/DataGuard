"""Database seeding & demo reset script for DataGuard.

Usage:
  python -m database.seed_data          # Seeds DB (idempotent if already populated)
  python -m database.seed_data --reset  # Restores clean demo baseline
"""
import argparse
import os
import secrets
from datetime import timedelta
from pathlib import Path
import numpy as np
from werkzeug.security import generate_password_hash

from app.models import db
from app.models.entities import (
    ActivityLog,
    AssetColumn,
    DataAsset,
    GovernanceReview,
    Incident,
    IncidentAISummary,
    IncidentEvidence,
    LineageRelationship,
    PipelineRun,
    QualityCheck,
    QualityResult,
    TrustScore,
    User,
    utcnow,
)
from app.services.dataset_service import apply_profile_to_asset, load_asset_dataframe
from app.services.trust_service import recalculate_all_trust_scores
from database.data_generator import generate_all_sample_datasets


ASSET_SPECS = [
    {
        "asset_code": "AST-001",
        "name": "crm_export",
        "display_name": "CRM Export",
        "description": "Raw daily customer account export extracted from the enterprise CRM platform via SFTP.",
        "business_domain": "Customer Operations",
        "owner_name": "Priya Deshmukh",
        "owner_email": "priya.deshmukh@dataguard.local",
        "source_type": "CRM SFTP Export",
        "storage_location": "s3://enterprise-landing/crm/crm_export.csv",
        "expected_freshness_hours": 24,
        "is_report": False,
        "purpose_criticality": "operational_etl",
    },
    {
        "asset_code": "AST-002",
        "name": "customers",
        "display_name": "Customers",
        "description": "Curated master customer dimension table standardized with region, segment, and loyalty tiers.",
        "business_domain": "Customer Operations",
        "owner_name": "Priya Deshmukh",
        "owner_email": "priya.deshmukh@dataguard.local",
        "source_type": "Warehouse Table",
        "storage_location": "mysql://dataguard_dw/curated.customers",
        "expected_freshness_hours": 24,
        "is_report": False,
        "purpose_criticality": "operational_etl",
    },
    {
        "asset_code": "AST-003",
        "name": "sales_orders_raw",
        "display_name": "Sales Orders Raw",
        "description": "Raw transactional order feed ingested from the ERP order-processing database (10,000 baseline rows).",
        "business_domain": "Sales & Revenue",
        "owner_name": "Rohan Kulkarni",
        "owner_email": "rohan.kulkarni@dataguard.local",
        "source_type": "ERP Database Extract",
        "storage_location": "s3://enterprise-landing/erp/sales_orders_raw.csv",
        "expected_freshness_hours": 12,
        "is_report": False,
        "purpose_criticality": "operational_etl",
    },
    {
        "asset_code": "AST-004",
        "name": "orders_clean",
        "display_name": "Orders Clean",
        "description": "Validated, deduplicated orders enriched with customer segment and region metadata for analytics.",
        "business_domain": "Sales & Revenue",
        "owner_name": "Ananya Joshi",
        "owner_email": "ananya.joshi@dataguard.local",
        "source_type": "ETL Curated Layer",
        "storage_location": "mysql://dataguard_dw/curated.orders_clean",
        "expected_freshness_hours": 12,
        "is_report": False,
        "purpose_criticality": "operational_etl",
    },
    {
        "asset_code": "AST-005",
        "name": "revenue_report",
        "display_name": "Revenue Report",
        "description": "Daily executive revenue aggregation used by Finance for close reconciliation and KPI reporting.",
        "business_domain": "Finance",
        "owner_name": "Vikram Mehta",
        "owner_email": "vikram.mehta@dataguard.local",
        "source_type": "BI Report Dataset",
        "storage_location": "bi://finance-prod/dashboards/revenue_report",
        "expected_freshness_hours": 24,
        "is_report": True,
        "purpose_criticality": "financial_reporting",
    },
    {
        "asset_code": "AST-006",
        "name": "monthly_forecast",
        "display_name": "Monthly Forecast",
        "description": "Rolling 24-month revenue forecast combining realized actuals and projected confidence bounds.",
        "business_domain": "Finance & Strategy",
        "owner_name": "Neha Patil",
        "owner_email": "neha.patil@dataguard.local",
        "source_type": "Planning Dataset",
        "storage_location": "bi://executive-planning/models/monthly_forecast",
        "expected_freshness_hours": 48,
        "is_report": True,
        "purpose_criticality": "executive_analytics",
    },
]

LINEAGE_SPECS = [
    ("crm_export", "customers", "ingestion", "Standardizes CRM account fields and assigns customer segments."),
    ("sales_orders_raw", "orders_clean", "etl_transform", "Cleanses raw orders, normalizes net USD revenue, filters eligible orders."),
    ("customers", "orders_clean", "etl_transform", "Enriches sales orders with customer region and segment attributes."),
    ("orders_clean", "revenue_report", "aggregation", "Aggregates daily order count, unique buyers, gross margin, and net revenue."),
    ("revenue_report", "monthly_forecast", "forecast_model", "Rolls daily revenue into monthly actuals to calibrate rolling forecasts."),
]


def _ensure_seed_users() -> dict:
    created_credentials = {}

    admin_user = os.getenv("SEED_ADMIN_USERNAME", "admin").strip() or "admin"
    admin_email = os.getenv("SEED_ADMIN_EMAIL", "admin@dataguard.local").strip() or "admin@dataguard.local"
    admin_pw = os.getenv("SEED_ADMIN_PASSWORD", "").strip()

    analyst_user = os.getenv("SEED_ANALYST_USERNAME", "analyst").strip() or "analyst"
    analyst_email = os.getenv("SEED_ANALYST_EMAIL", "analyst@dataguard.local").strip() or "analyst@dataguard.local"
    analyst_pw = os.getenv("SEED_ANALYST_PASSWORD", "").strip()

    if not User.query.filter_by(username=admin_user).first():
        if not admin_pw:
            admin_pw = secrets.token_urlsafe(12)
            created_credentials["admin"] = (admin_user, admin_pw)
        db.session.add(
            User(
                username=admin_user,
                email=admin_email,
                full_name="Aarav Sharma",
                password_hash=generate_password_hash(admin_pw),
                role="admin",
                is_active=True,
            )
        )

    if not User.query.filter_by(username=analyst_user).first():
        if not analyst_pw:
            analyst_pw = secrets.token_urlsafe(12)
            created_credentials["analyst"] = (analyst_user, analyst_pw)
        db.session.add(
            User(
                username=analyst_user,
                email=analyst_email,
                full_name="Meera Nair",
                password_hash=generate_password_hash(analyst_pw),
                role="analyst",
                is_active=True,
            )
        )

    db.session.flush()
    return created_credentials


def seed_database(sample_dir: Path, reset: bool = False, preserve_users: bool = True) -> dict:
    sample_dir = Path(sample_dir)

    if reset:
        ActivityLog.query.delete()
        GovernanceReview.query.delete()
        IncidentAISummary.query.delete()
        IncidentEvidence.query.delete()
        Incident.query.delete()
        TrustScore.query.delete()
        QualityResult.query.delete()
        QualityCheck.query.delete()
        PipelineRun.query.delete()
        LineageRelationship.query.delete()
        AssetColumn.query.delete()
        DataAsset.query.delete()
        if not preserve_users:
            User.query.delete()
        db.session.commit()

    creds = _ensure_seed_users()

    if DataAsset.query.count() > 0 and not reset:
        # On ephemeral container hosts (e.g. Railway redeploys), MySQL persists while
        # sample_data/*.csv may be wiped. Always ensure core synthetic CSVs exist on disk.
        core_names = [spec["name"] for spec in ASSET_SPECS]
        missing_any = any(not (sample_dir / f"{name}.csv").exists() for name in core_names)
        repaired_paths = 0
        if missing_any:
            file_map = generate_all_sample_datasets(sample_dir)
            for name, csv_path in file_map.items():
                asset = DataAsset.query.filter_by(name=name).first()
                if asset:
                    resolved = str(csv_path.resolve())
                    if not asset.file_path or not Path(asset.file_path).exists():
                        asset.file_path = resolved
                        repaired_paths += 1
        db.session.commit()
        return {
            "status": "already_seeded",
            "assets": DataAsset.query.count(),
            "regenerated_csvs": missing_any,
            "repaired_paths": repaired_paths,
            "generated_credentials": creds,
        }

    file_map = generate_all_sample_datasets(sample_dir)
    now = utcnow()
    rng = np.random.default_rng(101)
    assets_by_name: dict[str, DataAsset] = {}

    for idx, spec in enumerate(ASSET_SPECS):
        csv_path = file_map[spec["name"]]
        asset = DataAsset(
            asset_code=spec["asset_code"],
            name=spec["name"],
            display_name=spec["display_name"],
            description=spec["description"],
            business_domain=spec["business_domain"],
            owner_name=spec["owner_name"],
            owner_email=spec["owner_email"],
            source_type=spec["source_type"],
            storage_location=spec["storage_location"],
            file_path=str(csv_path.resolve()),
            expected_freshness_hours=spec["expected_freshness_hours"],
            is_report=spec["is_report"],
            purpose_criticality=spec["purpose_criticality"],
            health_status="healthy",
            quality_score=98.0,
            trust_score=97.0,
            last_updated_at=now - timedelta(hours=1 + (idx % 3)),
        )
        db.session.add(asset)
        db.session.flush()

        df = load_asset_dataframe(asset)
        apply_profile_to_asset(asset, df, set_as_baseline=True, update_timestamp=False)
        assets_by_name[asset.name] = asset

    # Directed lineage relationships
    for up_name, down_name, rel_type, notes in LINEAGE_SPECS:
        up = assets_by_name[up_name]
        down = assets_by_name[down_name]
        db.session.add(
            LineageRelationship(
                upstream_asset_id=up.id,
                downstream_asset_id=down.id,
                relationship_type=rel_type,
                transformation_notes=notes,
            )
        )
    db.session.flush()

    # Historical pipeline runs (last 7 days, clean healthy baseline)
    run_counter = 1
    for days_ago in range(6, -1, -1):
        ts = now - timedelta(days=days_ago, hours=2)
        for asset in assets_by_name.values():
            dur = round(float(rng.uniform(12.0, 48.0)), 1)
            db.session.add(
                PipelineRun(
                    run_code=f"RUN-{ts.strftime('%Y%m%d')}-{run_counter:03d}",
                    asset_id=asset.id,
                    pipeline_name=f"ingest_{asset.name}_batch" if not asset.is_report else f"refresh_{asset.name}",
                    source_system=asset.source_type,
                    status="success",
                    records_expected=asset.baseline_record_count,
                    records_processed=asset.baseline_record_count,
                    duration_seconds=dur,
                    error_message=None,
                    started_at=ts,
                    finished_at=ts + timedelta(seconds=dur),
                )
            )
            run_counter += 1

    # Historical quality check results & trust score timeline (last 7 days)
    for days_ago in range(6, 0, -1):
        ts = now - timedelta(days=days_ago, hours=1)
        for asset in assets_by_name.values():
            checks = {c.check_type: c for c in asset.quality_checks.all()}
            f_score = round(float(rng.uniform(94.0, 99.5)), 1)
            v_score = round(float(rng.uniform(95.0, 99.8)), 1)
            s_score = 100.0
            m_score = round(float(rng.uniform(94.0, 99.2)), 1)
            q_blend = round(v_score * 0.4 + s_score * 0.35 + m_score * 0.25, 1)
            overall = round(f_score * 0.25 + q_blend * 0.35 + 100.0 * 0.20 + 100.0 * 0.20, 1)

            if "freshness" in checks:
                db.session.add(QualityResult(
                    check_id=checks["freshness"].id, asset_id=asset.id, check_type="freshness",
                    status="pass", score=f_score,
                    expected_value=f"<= {asset.expected_freshness_hours}h",
                    observed_value=f"{rng.uniform(0.8, 3.5):.1f}h ago", deviation_pct=0.0, executed_at=ts,
                ))
            if "volume" in checks:
                jitter = int(rng.integers(-60, 61)) if asset.baseline_record_count > 500 else 0
                obs = asset.baseline_record_count + jitter
                dev = round((jitter / max(asset.baseline_record_count, 1)) * 100.0, 2)
                db.session.add(QualityResult(
                    check_id=checks["volume"].id, asset_id=asset.id, check_type="volume",
                    status="pass", score=v_score,
                    expected_value=f"{asset.baseline_record_count:,} records",
                    observed_value=f"{obs:,} records", deviation_pct=dev, executed_at=ts,
                ))
            if "schema" in checks:
                col_cnt = asset.columns.count()
                db.session.add(QualityResult(
                    check_id=checks["schema"].id, asset_id=asset.id, check_type="schema",
                    status="pass", score=s_score,
                    expected_value=f"{col_cnt} columns",
                    observed_value=f"{col_cnt} cols", deviation_pct=0.0, executed_at=ts,
                ))
            if "missing_values" in checks:
                db.session.add(QualityResult(
                    check_id=checks["missing_values"].id, asset_id=asset.id, check_type="missing_values",
                    status="pass", score=m_score,
                    expected_value=f"<= {asset.baseline_null_rate + 5.0:.1f}% nulls",
                    observed_value=f"{asset.baseline_null_rate:.1f}% nulls", deviation_pct=0.0, executed_at=ts,
                ))
            db.session.add(TrustScore(
                asset_id=asset.id,
                overall_score=overall,
                freshness_score=f_score,
                quality_score=q_blend,
                lineage_score=100.0,
                governance_score=100.0,
                trust_tier="high",
                purpose_assessments_json="[]",
                deductions_json="[]",
                calculated_at=ts,
            ))

    # Current baseline check snapshot (clean)
    for asset in assets_by_name.values():
        checks = {c.check_type: c for c in asset.quality_checks.all()}
        col_cnt = asset.columns.count()
        hrs = round((now - asset.last_updated_at).total_seconds() / 3600.0, 1)
        if "freshness" in checks:
            db.session.add(QualityResult(
                check_id=checks["freshness"].id, asset_id=asset.id, check_type="freshness",
                status="pass", score=98.0,
                expected_value=f"<= {asset.expected_freshness_hours}h",
                observed_value=f"{hrs:.1f}h ago", deviation_pct=0.0, executed_at=now,
            ))
        if "volume" in checks:
            db.session.add(QualityResult(
                check_id=checks["volume"].id, asset_id=asset.id, check_type="volume",
                status="pass", score=100.0,
                expected_value=f"{asset.baseline_record_count:,} records",
                observed_value=f"{asset.current_record_count:,} records", deviation_pct=0.0, executed_at=now,
            ))
        if "schema" in checks:
            db.session.add(QualityResult(
                check_id=checks["schema"].id, asset_id=asset.id, check_type="schema",
                status="pass", score=100.0,
                expected_value=f"{col_cnt} columns",
                observed_value=f"{col_cnt} cols", deviation_pct=0.0, executed_at=now,
            ))
        if "missing_values" in checks:
            db.session.add(QualityResult(
                check_id=checks["missing_values"].id, asset_id=asset.id, check_type="missing_values",
                status="pass", score=99.0,
                expected_value=f"<= {asset.baseline_null_rate + 5.0:.1f}% nulls",
                observed_value=f"{asset.baseline_null_rate:.1f}% nulls", deviation_pct=0.0, executed_at=now,
            ))

    db.session.flush()
    recalculate_all_trust_scores(persist=True)

    db.session.add(
        ActivityLog(
            actor_name="DataGuard Bootstrap",
            action_type="system_seed",
            entity_type="system",
            entity_id="INIT",
            description=(
                "Initialized DataGuard enterprise catalog with 6 interconnected datasets, "
                "5 lineage edges, baseline quality checks, and 7-day observability history."
            ),
            created_at=now,
        )
    )
    db.session.commit()

    return {
        "status": "seeded",
        "assets": len(assets_by_name),
        "lineage_edges": len(LINEAGE_SPECS),
        "sales_orders_raw_records": assets_by_name["sales_orders_raw"].current_record_count,
        "generated_credentials": creds,
    }


def main():
    import time
    from sqlalchemy.exc import OperationalError

    parser = argparse.ArgumentParser(description="Seed DataGuard database")
    parser.add_argument("--reset", action="store_true", help="Drop existing demo data and re-seed baseline")
    args = parser.parse_args()

    from app import create_app

    app = create_app(auto_seed=False)
    with app.app_context():
        for attempt in range(1, 11):
            try:
                db.create_all()
                break
            except OperationalError as exc:
                if attempt == 10:
                    raise
                print(f"[DataGuard] Waiting for database (attempt {attempt}/10): {exc}")
                time.sleep(2)
        res = seed_database(Path(app.config["SAMPLE_DATA_FOLDER"]), reset=args.reset)
        print("DataGuard seed result:", {k: v for k, v in res.items() if k != "generated_credentials"})
        if res.get("generated_credentials"):
            print("\nGenerated one-time local user passwords (set SEED_*_PASSWORD in .env to customize):")
            for role, (uname, pw) in res["generated_credentials"].items():
                print(f"  {role}: username={uname} password={pw}")


if __name__ == "__main__":
    main()
