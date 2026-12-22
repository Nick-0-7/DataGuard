import json
from pathlib import Path
import pandas as pd
from flask import current_app, has_app_context
from app.models import db
from app.models.entities import AssetColumn, DataAsset, QualityCheck, utcnow

CORE_SAMPLE_ASSETS = {
    "crm_export",
    "customers",
    "sales_orders_raw",
    "orders_clean",
    "revenue_report",
    "monthly_forecast",
}


def _normalize_dtype(dtype) -> str:
    s = str(dtype).lower()
    if "int" in s:
        return "integer"
    if "float" in s or "double" in s:
        return "float"
    if "bool" in s:
        return "boolean"
    if "datetime" in s or "timestamp" in s:
        return "datetime"
    return "string"


def load_asset_dataframe(asset: DataAsset) -> pd.DataFrame:
    path = Path(asset.file_path) if asset.file_path else None

    # Self-heal core synthetic CSVs if container filesystem was reset (e.g. redeploy without volume)
    if (path is None or not path.exists()) and asset.name in CORE_SAMPLE_ASSETS and has_app_context():
        sample_dir = Path(current_app.config["SAMPLE_DATA_FOLDER"])
        expected_path = sample_dir / f"{asset.name}.csv"
        if not expected_path.exists():
            from database.data_generator import generate_all_sample_datasets
            file_map = generate_all_sample_datasets(sample_dir)
            for name, csv_path in file_map.items():
                row = DataAsset.query.filter_by(name=name).first()
                if row and (not row.file_path or not Path(row.file_path).exists()):
                    row.file_path = str(csv_path.resolve())
            db.session.flush()
        if expected_path.exists():
            asset.file_path = str(expected_path.resolve())
            db.session.flush()
            path = expected_path

    if path is None:
        raise FileNotFoundError(f"No backing CSV file is linked to dataset '{asset.name}'.")
    if not path.exists():
        raise FileNotFoundError(f"Dataset file not found on disk: {path.name}")
    return pd.read_csv(path, low_memory=False)


def profile_dataframe(df: pd.DataFrame) -> dict:
    row_count = int(len(df))
    columns_profile = []
    schema_map = {}
    total_cells = row_count * max(len(df.columns), 1)
    total_nulls = 0

    for col in df.columns:
        series = df[col]
        norm_type = _normalize_dtype(series.dtype)
        null_count = int(series.isna().sum())
        total_nulls += null_count
        null_pct = round((null_count / row_count) * 100.0, 2) if row_count > 0 else 0.0
        distinct_count = int(series.nunique(dropna=True))
        samples = [
            str(v)[:60] for v in series.dropna().head(5).tolist()
        ]
        schema_map[col] = norm_type
        columns_profile.append({
            "column_name": str(col),
            "data_type": norm_type,
            "raw_dtype": str(series.dtype),
            "is_nullable": null_count > 0,
            "null_count": null_count,
            "null_percentage": null_pct,
            "distinct_count": distinct_count,
            "sample_values": samples,
        })

    overall_null_rate = round((total_nulls / total_cells) * 100.0, 2) if total_cells > 0 else 0.0
    duplicate_rows = int(df.duplicated().sum()) if row_count > 0 else 0

    return {
        "row_count": row_count,
        "column_count": int(len(df.columns)),
        "overall_null_rate": overall_null_rate,
        "duplicate_rows": duplicate_rows,
        "schema_map": schema_map,
        "columns": columns_profile,
    }


def apply_profile_to_asset(
    asset: DataAsset,
    df: pd.DataFrame,
    set_as_baseline: bool = False,
    update_timestamp: bool = True,
) -> dict:
    profile = profile_dataframe(df)
    expected_schema = {}
    if asset.expected_schema_json:
        try:
            expected_schema = json.loads(asset.expected_schema_json)
        except (ValueError, TypeError):
            expected_schema = {}

    if set_as_baseline or not expected_schema:
        expected_schema = profile["schema_map"]
        asset.expected_schema_json = json.dumps(expected_schema)
        asset.baseline_record_count = profile["row_count"]
        asset.baseline_null_rate = profile["overall_null_rate"]

    asset.current_record_count = profile["row_count"]
    if update_timestamp:
        asset.last_updated_at = utcnow()

    # Replace column profile metadata cleanly
    AssetColumn.query.filter_by(asset_id=asset.id).delete()
    for col in profile["columns"]:
        db.session.add(
            AssetColumn(
                asset_id=asset.id,
                column_name=col["column_name"],
                data_type=col["data_type"],
                is_nullable=col["is_nullable"],
                null_count=col["null_count"],
                null_percentage=col["null_percentage"],
                distinct_count=col["distinct_count"],
                sample_values_json=json.dumps(col["sample_values"]),
                is_expected=col["column_name"] in expected_schema,
            )
        )

    ensure_default_quality_checks(asset)
    db.session.flush()
    return profile


def ensure_default_quality_checks(asset: DataAsset) -> list[QualityCheck]:
    existing = {c.check_type: c for c in asset.quality_checks.all()}
    defaults = [
        {
            "check_type": "freshness",
            "check_name": f"{asset.name} Freshness SLA",
            "description": f"Verifies dataset is updated within expected {asset.expected_freshness_hours}h window.",
            "threshold_warning": float(asset.expected_freshness_hours),
            "threshold_critical": float(asset.expected_freshness_hours * 2),
            "expected_value": f"<= {asset.expected_freshness_hours} hours",
        },
        {
            "check_type": "volume",
            "check_name": f"{asset.name} Record Volume",
            "description": "Compares observed record count against historical baseline.",
            "threshold_warning": 20.0,
            "threshold_critical": 40.0,
            "expected_value": f"{asset.baseline_record_count:,} records",
        },
        {
            "check_type": "schema",
            "check_name": f"{asset.name} Schema Integrity",
            "description": "Validates required columns and normalized data types match expected contract.",
            "threshold_warning": 1.0,
            "threshold_critical": 2.0,
            "expected_value": f"{len(json.loads(asset.expected_schema_json or '{}'))} columns",
        },
        {
            "check_type": "missing_values",
            "check_name": f"{asset.name} Missing Value Rate",
            "description": "Detects unusual increases in null/missing values across all columns.",
            "threshold_warning": 5.0,
            "threshold_critical": 15.0,
            "expected_value": f"<= {max(asset.baseline_null_rate + 5.0, 5.0):.1f}% nulls",
        },
    ]
    created = []
    for cfg in defaults:
        if cfg["check_type"] not in existing:
            chk = QualityCheck(asset_id=asset.id, **cfg, is_active=True)
            db.session.add(chk)
            created.append(chk)
        else:
            chk = existing[cfg["check_type"]]
            chk.expected_value = cfg["expected_value"]
            if cfg["check_type"] == "freshness":
                chk.threshold_warning = cfg["threshold_warning"]
                chk.threshold_critical = cfg["threshold_critical"]
    db.session.flush()
    return created


def generate_asset_code() -> str:
    last = DataAsset.query.order_by(DataAsset.id.desc()).first()
    next_num = (last.id + 1) if last else 1
    return f"AST-{next_num:03d}"
