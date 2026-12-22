"""Synthetic enterprise dataset generator for DataGuard.

Generates realistic, interconnected CSV files in sample_data/:
  1. crm_export.csv        (5,000 rows)
  2. customers.csv         (5,000 rows)
  3. sales_orders_raw.csv  (10,000 rows - primary demo scenario baseline)
  4. orders_clean.csv      (10,000 rows)
  5. revenue_report.csv    (365 rows)
  6. monthly_forecast.csv  (24 rows)

Uses synthetic data only, deterministic seed for reproducible demos.
"""
from datetime import date, timedelta
from pathlib import Path
import numpy as np
import pandas as pd


def generate_all_sample_datasets(sample_dir: Path) -> dict[str, Path]:
    sample_dir = Path(sample_dir)
    sample_dir.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(2027)

    regions = np.array(["North America", "EMEA", "APAC", "LATAM"])
    segments = np.array(["Enterprise", "Mid-Market", "SMB"])
    statuses = np.array(["completed", "completed", "completed", "completed", "shipped", "refunded"])
    channels = np.array(["Direct Web", "Partner", "Inside Sales", "Enterprise Field"])
    currencies = np.array(["USD", "USD", "USD", "EUR", "INR"])

    n_customers = 5000
    customer_ids = [f"CUST-{10000 + i}" for i in range(n_customers)]
    signup_base = date(2023, 1, 1)
    signup_dates = [
        (signup_base + timedelta(days=int(d))).isoformat()
        for d in rng.integers(0, 1200, size=n_customers)
    ]
    cust_regions = rng.choice(regions, size=n_customers, p=[0.42, 0.28, 0.20, 0.10])
    cust_segments = rng.choice(segments, size=n_customers, p=[0.20, 0.35, 0.45])
    cust_emails = [f"user_{10000 + i}@example-enterprise.test" for i in range(n_customers)]
    cust_names = [f"Enterprise Account {i + 1:04d}" for i in range(n_customers)]
    crm_tiers = rng.choice(["Platinum", "Gold", "Silver", "Standard"], size=n_customers, p=[0.1, 0.25, 0.35, 0.3])

    # 1. CRM Export (raw source)
    crm_df = pd.DataFrame({
        "crm_account_id": customer_ids,
        "account_name": cust_names,
        "contact_email": cust_emails,
        "region": cust_regions,
        "tier": crm_tiers,
        "created_date": signup_dates,
        "is_active": rng.choice([True, False], size=n_customers, p=[0.93, 0.07]),
    })
    crm_path = sample_dir / "crm_export.csv"
    crm_df.to_csv(crm_path, index=False)

    # 2. Customers (curated master)
    customers_df = pd.DataFrame({
        "customer_id": customer_ids,
        "account_name": cust_names,
        "email": cust_emails,
        "region": cust_regions,
        "segment": cust_segments,
        "loyalty_tier": crm_tiers,
        "signup_date": signup_dates,
        "active_flag": crm_df["is_active"],
    })
    customers_path = sample_dir / "customers.csv"
    customers_df.to_csv(customers_path, index=False)

    # 3. Sales Orders Raw (exact 10,000 rows for hackathon demo baseline)
    n_orders = 10000
    order_ids = [f"ORD-{20260000 + i}" for i in range(n_orders)]
    order_cust_ids = rng.choice(customer_ids, size=n_orders)
    order_base = date(2025, 12, 23)
    day_offsets = rng.integers(0, 365, size=n_orders)
    order_dates = [(order_base + timedelta(days=int(d))).isoformat() for d in day_offsets]
    quantities = rng.integers(1, 25, size=n_orders)
    unit_prices = np.round(rng.lognormal(mean=4.2, sigma=0.75, size=n_orders), 2)
    gross_amounts = np.round(quantities * unit_prices, 2)
    discounts = np.round(rng.choice([0.0, 0.0, 0.05, 0.10, 0.15], size=n_orders), 2)
    order_statuses = rng.choice(statuses, size=n_orders)
    order_channels = rng.choice(channels, size=n_orders)
    order_currencies = rng.choice(currencies, size=n_orders)

    sales_raw_df = pd.DataFrame({
        "order_id": order_ids,
        "customer_id": order_cust_ids,
        "order_date": order_dates,
        "quantity": quantities,
        "unit_price": unit_prices,
        "gross_amount": gross_amounts,
        "discount_rate": discounts,
        "currency": order_currencies,
        "channel": order_channels,
        "order_status": order_statuses,
    })
    sales_raw_path = sample_dir / "sales_orders_raw.csv"
    sales_raw_df.to_csv(sales_raw_path, index=False)

    # 4. Orders Clean (standardized & enriched with customers)
    cust_lookup = customers_df.set_index("customer_id")[["region", "segment"]]
    merged = sales_raw_df.join(cust_lookup, on="customer_id")
    net_revenue = np.round(merged["gross_amount"] * (1.0 - merged["discount_rate"]), 2)
    orders_clean_df = pd.DataFrame({
        "order_id": merged["order_id"],
        "customer_id": merged["customer_id"],
        "order_date": merged["order_date"],
        "region": merged["region"],
        "segment": merged["segment"],
        "channel": merged["channel"],
        "quantity": merged["quantity"],
        "net_amount_usd": net_revenue,
        "order_status": merged["order_status"],
        "is_revenue_eligible": merged["order_status"].isin(["completed", "shipped"]),
    })
    orders_clean_path = sample_dir / "orders_clean.csv"
    orders_clean_df.to_csv(orders_clean_path, index=False)

    # 5. Revenue Report (365 daily aggregates)
    eligible = orders_clean_df[orders_clean_df["is_revenue_eligible"]].copy()
    daily = (
        eligible.groupby("order_date", as_index=False)
        .agg(
            order_count=("order_id", "count"),
            unique_customers=("customer_id", "nunique"),
            total_revenue_usd=("net_amount_usd", "sum"),
            avg_order_value=("net_amount_usd", "mean"),
        )
        .sort_values("order_date")
    )
    daily["total_revenue_usd"] = daily["total_revenue_usd"].round(2)
    daily["avg_order_value"] = daily["avg_order_value"].round(2)
    daily["gross_margin_pct"] = np.round(rng.uniform(54.0, 68.0, size=len(daily)), 2)
    revenue_path = sample_dir / "revenue_report.csv"
    daily.to_csv(revenue_path, index=False)

    # 6. Monthly Forecast (12 actual + 12 projected months)
    forecast_start = date(2025, 1, 1)
    months = []
    actual_vals = []
    projected_vals = []
    lower_ci = []
    upper_ci = []
    confidence = []
    avg_monthly = float(daily["total_revenue_usd"].sum() / 12.0)

    for i in range(24):
        yr = forecast_start.year + (forecast_start.month - 1 + i) // 12
        mo = (forecast_start.month - 1 + i) % 12 + 1
        months.append(f"{yr:04d}-{mo:02d}")
        seasonal = 1.0 + 0.12 * np.sin((mo - 3) * np.pi / 6.0)
        trend = 1.0 + 0.015 * i
        est = avg_monthly * seasonal * trend
        if i < 12:
            actual_vals.append(round(est * rng.uniform(0.95, 1.05), 2))
            projected_vals.append(round(est, 2))
            lower_ci.append(round(est * 0.92, 2))
            upper_ci.append(round(est * 1.08, 2))
            confidence.append(0.95)
        else:
            actual_vals.append(None)
            projected_vals.append(round(est, 2))
            lower_ci.append(round(est * 0.87, 2))
            upper_ci.append(round(est * 1.13, 2))
            confidence.append(round(max(0.72, 0.92 - 0.015 * (i - 12)), 2))

    forecast_df = pd.DataFrame({
        "forecast_month": months,
        "actual_revenue_usd": actual_vals,
        "projected_revenue_usd": projected_vals,
        "lower_bound_usd": lower_ci,
        "upper_bound_usd": upper_ci,
        "model_confidence": confidence,
    })
    forecast_path = sample_dir / "monthly_forecast.csv"
    forecast_df.to_csv(forecast_path, index=False)

    return {
        "crm_export": crm_path,
        "customers": customers_path,
        "sales_orders_raw": sales_raw_path,
        "orders_clean": orders_clean_path,
        "revenue_report": revenue_path,
        "monthly_forecast": forecast_path,
    }
