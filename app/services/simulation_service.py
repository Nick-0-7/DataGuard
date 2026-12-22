from datetime import timedelta
from pathlib import Path
import numpy as np
import pandas as pd
from app.models import db
from app.models.entities import DataAsset, PipelineRun, utcnow
from app.services.activity_service import log_activity
from app.services.dataset_service import load_asset_dataframe
from app.services.lineage_service import get_downstream_impact
from app.services.quality_service import run_quality_checks_for_asset


def _generate_run_code(prefix: str = "RUN") -> str:
    last = PipelineRun.query.order_by(PipelineRun.id.desc()).first()
    seq = (last.id + 1) if last else 1
    return f"{prefix}-{utcnow().strftime('%Y%m%d')}-{seq:03d}"


def inject_anomaly(
    asset_name: str,
    anomaly_type: str,
    user=None,
    params: dict | None = None,
) -> dict:
    """Inject a real data anomaly by modifying the dataset CSV or freshness timestamp,
    logging a corresponding pipeline event, and running the full observability workflow.

    Supported anomaly_type values:
      - volume_drop     (default: sales_orders_raw 10,000 -> 2,000 records, -80%)
      - stale_data      (backdates last_updated_at past 2x SLA)
      - missing_columns (drops critical column(s) from CSV)
      - missing_values  (injects NaN values into key column(s))
    """
    params = params or {}
    asset = DataAsset.query.filter_by(name=asset_name).first()
    if not asset:
        raise ValueError(f"Dataset '{asset_name}' not found.")

    actor = user.full_name if user else "Anomaly Simulator"
    summary = ""

    if anomaly_type == "volume_drop":
        df = load_asset_dataframe(asset)
        original_count = len(df)
        target_ratio = float(params.get("keep_ratio", 0.20))
        target_ratio = max(0.05, min(0.80, target_ratio))
        target_count = int(params.get("target_count", max(1, round(original_count * target_ratio))))
        if target_count >= original_count:
            target_count = max(1, round(original_count * 0.20))

        truncated = df.iloc[:target_count].copy()
        truncated.to_csv(asset.file_path, index=False)

        drop_pct = round(((target_count - original_count) / max(original_count, 1)) * 100.0, 1)
        summary = (
            f"Simulated volume drop on '{asset.name}': {original_count:,} -> {target_count:,} records "
            f"({drop_pct:+.1f}%)."
        )
        db.session.add(
            PipelineRun(
                run_code=_generate_run_code("SIM"),
                asset_id=asset.id,
                pipeline_name=f"ingest_{asset.name}_batch",
                source_system=asset.source_type,
                status="partial",
                records_expected=asset.baseline_record_count or original_count,
                records_processed=target_count,
                duration_seconds=18.4,
                error_message=(
                    f"Incomplete extraction batch detected: source stream terminated early after "
                    f"{target_count:,} of {asset.baseline_record_count or original_count:,} expected records."
                ),
                started_at=utcnow() - timedelta(minutes=6),
                finished_at=utcnow() - timedelta(minutes=5),
            )
        )

    elif anomaly_type == "stale_data":
        hours_stale = int(params.get("hours_stale", max(asset.expected_freshness_hours * 3, 72)))
        asset.last_updated_at = utcnow() - timedelta(hours=hours_stale)
        summary = (
            f"Simulated stale dataset on '{asset.name}': last update shifted to {hours_stale} hours ago "
            f"(expected SLA <= {asset.expected_freshness_hours}h)."
        )
        db.session.add(
            PipelineRun(
                run_code=_generate_run_code("SIM"),
                asset_id=asset.id,
                pipeline_name=f"sync_{asset.name}_scheduled",
                source_system=asset.source_type,
                status="failed",
                records_expected=asset.baseline_record_count,
                records_processed=0,
                duration_seconds=4.2,
                error_message=f"Scheduled extract timed out; no new partition committed in {hours_stale}h.",
                started_at=utcnow() - timedelta(hours=2),
                finished_at=utcnow() - timedelta(hours=2) + timedelta(seconds=4),
            )
        )

    elif anomaly_type == "missing_columns":
        df = load_asset_dataframe(asset)
        # Drop 1-2 meaningful non-first columns so primary ID stays intact for clarity
        drop_candidates = [c for c in ["gross_amount", "unit_price", "net_amount_usd", "email", "region", "total_revenue_usd"] if c in df.columns]
        if not drop_candidates:
            drop_candidates = list(df.columns[-2:]) if len(df.columns) > 2 else list(df.columns[-1:])
        cols_to_drop = drop_candidates[:2] if len(drop_candidates) >= 2 else drop_candidates
        modified = df.drop(columns=cols_to_drop)
        modified.to_csv(asset.file_path, index=False)
        summary = f"Simulated schema drift on '{asset.name}': removed column(s) {', '.join(cols_to_drop)}."
        db.session.add(
            PipelineRun(
                run_code=_generate_run_code("SIM"),
                asset_id=asset.id,
                pipeline_name=f"schema_sync_{asset.name}",
                source_system=asset.source_type,
                status="warning",
                records_expected=asset.baseline_record_count,
                records_processed=len(modified),
                duration_seconds=22.1,
                error_message=f"Source payload omitted expected column(s): {', '.join(cols_to_drop)}.",
                started_at=utcnow() - timedelta(minutes=8),
                finished_at=utcnow() - timedelta(minutes=7),
            )
        )

    elif anomaly_type == "missing_values":
        df = load_asset_dataframe(asset)
        rng = np.random.default_rng(42)
        null_fraction = float(params.get("null_fraction", 0.45))
        null_fraction = max(0.15, min(0.85, null_fraction))
        target_cols = [c for c in df.columns if c not in ("order_id", "customer_id", "crm_account_id", "order_date", "forecast_month")][:3]
        if not target_cols:
            target_cols = list(df.columns[:2])
        for col in target_cols:
            mask = rng.random(len(df)) < null_fraction
            df.loc[mask, col] = np.nan
        df.to_csv(asset.file_path, index=False)
        summary = (
            f"Simulated elevated missing values on '{asset.name}': injected ~{int(null_fraction * 100)}% nulls "
            f"into column(s) {', '.join(target_cols)}."
        )
        db.session.add(
            PipelineRun(
                run_code=_generate_run_code("SIM"),
                asset_id=asset.id,
                pipeline_name=f"transform_{asset.name}",
                source_system=asset.source_type,
                status="warning",
                records_expected=asset.baseline_record_count,
                records_processed=len(df),
                duration_seconds=19.7,
                error_message=f"Null surge detected during upstream field mapping on: {', '.join(target_cols)}.",
                started_at=utcnow() - timedelta(minutes=5),
                finished_at=utcnow() - timedelta(minutes=4),
            )
        )

    else:
        raise ValueError(
            f"Unsupported anomaly type '{anomaly_type}'. Choose: volume_drop, stale_data, missing_columns, missing_values."
        )

    db.session.flush()
    log_activity(
        action_type="simulation_injected",
        entity_type="data_asset",
        entity_id=asset.asset_code,
        user=user,
        actor_name=actor,
        description=summary,
        metadata={"anomaly_type": anomaly_type, "asset_name": asset.name},
    )

    # Trigger full quality check + incident + RCA + trust recalculation + governance finding
    scan = run_quality_checks_for_asset(
        asset,
        create_incidents=True,
        actor_name="DataGuard Automated Monitor",
        user=user,
    )
    impact = get_downstream_impact(asset.id)

    return {
        "simulation": {
            "anomaly_type": anomaly_type,
            "asset_name": asset.name,
            "summary": summary,
        },
        "quality_scan": scan,
        "downstream_impact": impact,
    }


def reset_demo_state(sample_dir: Path, user=None) -> dict:
    """Restore original synthetic CSV datasets and re-seed clean baseline state."""
    from database.seed_data import seed_database

    result = seed_database(sample_dir=sample_dir, reset=True, preserve_users=True)
    log_activity(
        action_type="demo_reset",
        entity_type="system",
        entity_id="DEMO",
        user=user,
        actor_name=user.full_name if user else "Administrator",
        description="Reset DataGuard demonstration environment back to clean baseline (sales_orders_raw = 10,000 records).",
        commit=True,
    )
    return result
