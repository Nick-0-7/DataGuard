# DataGuard — Intelligent Enterprise Data Trust & Autonomous Operations Platform

**Competition:** WCE Hackathon 2027 &nbsp;|&nbsp; **Problem Statement:** PS2

DataGuard is a full-stack enterprise data observability, lineage, trust-scoring, and human-in-the-loop governance platform built with **Flask**, **SQLAlchemy / MySQL**, **Pandas**, **NumPy**, **Bootstrap 5**, **Chart.js**, and **Cytoscape.js**.

---

## Architecture

```
Browser (Bootstrap 5 + Chart.js + Cytoscape.js)
        │
        ▼
Flask REST API (app/routes/)  ──  Role-Based Access Control (admin / analyst)
        │
        ▼
Observability Services (app/services/)
  ├── dataset_service.py      → Pandas CSV profiling & schema baselines
  ├── quality_service.py      → Freshness, Volume, Schema & Missing Value checks
  ├── lineage_service.py      → Directed DAG traversal & downstream impact analysis
  ├── rca_service.py          → Transparent, evidence-ranked rule-based RCA
  ├── ai_rca_service.py       → Optional guardrailed LLM summary w/ citation checks & fallback
  ├── trust_service.py        → 4-dimension explainable Trust Score (0–100)
  ├── governance_service.py   → Human-in-the-loop finding review & audit log
  ├── scheduler_service.py    → Automated monitoring schedule, lease lock & cron runner
  └── simulation_service.py   → Live anomaly injection & clean baseline reset
        │
        ▼
MySQL 8.0 (12 normalized tables via SQLAlchemy ORM; SQLite local fallback if DB_PASSWORD unset)
```

---

## Core Modules

1. **Command Dashboard** — Live KPIs, quality trend, health distribution, volume-vs-baseline comparison, recent incidents, alerts, pipeline runs, and audit activity.
2. **Data Asset Catalog** — Searchable, filterable, sortable catalog with 6 interconnected synthetic datasets (`crm_export`, `customers`, `sales_orders_raw`, `orders_clean`, `revenue_report`, `monthly_forecast`), metadata editing, registration, and CSV upload/profiling.
3. **Data Lineage Explorer** — Interactive Cytoscape.js DAG with zoom/pan, node selection, upstream/downstream exploration, and incident impact highlighting.
4. **Data Quality Monitoring & Simulation Studio** — Real Pandas checks for Freshness, Volume, Schema drift, and Missing values, plus 4 live anomaly injectors (`volume_drop`, `stale_data`, `missing_columns`, `missing_values`).
5. **Incident Management & Root Cause Analysis** — Evidence-ranked probable causes (transparent rule weights, calibrated confidence, never claims confirmation without evidence) with dedicated investigation views and mini impact lineage graph.
6. **Downstream Impact Analysis** — Identifies every affected dataset, business report, owner, dependency path, and potential business impact.
7. **Data Trust Center** — Explainable 0–100 score:
   `Trust Score = (Freshness × 0.25) + (Quality × 0.35) + (Lineage × 0.20) + (Governance × 0.20)`
   with score-deduction reasons, historical trends, and purpose-aware suitability (`Financial Reporting`, `Executive Forecasting`, `Operational Pipelines`, `Preliminary Analysis`).
8. **Governance & Review Center** — Human-in-the-loop review queue (`Approve`, `Reject`, `Request Investigation`) with notes, reviewer attribution, timestamps, and immutable audit trail.

---

## Installation & Setup

### 1. Install Dependencies
```powershell
cd DataGuard
pip install -r requirements.txt
```

### 2. Configure Environment
Copy `.env.example` to `.env` and fill in your credentials:
```powershell
Copy-Item .env.example .env
```
Key variables:
- `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` — Connects to MySQL 8.0 via PyMySQL.
- `DATABASE_URL` — Optional full SQLAlchemy URI override.
- `SEED_ADMIN_PASSWORD`, `SEED_ANALYST_PASSWORD` — Passwords for initial `admin` and `analyst` accounts (if omitted, secure random passwords are generated and printed once at startup).
- `SECRET_KEY` — Flask session signing key.

> **Note:** If `DB_PASSWORD` and `DATABASE_URL` are left blank, DataGuard automatically uses a local SQLite database (`dataguard_local.db`) so you can run or test immediately before connecting MySQL.

### 3. Initialize MySQL Schema (when using MySQL 8.0)
```powershell
mysql -u root -p < database/schema.sql
```

### 4. Seed Synthetic Datasets & Run Server
```powershell
python -m database.seed_data
python run.py
```
Open `http://127.0.0.1:5000` in your browser.

---

## Essential Hackathon Demo Scenario

1. Start from the clean baseline: **`sales_orders_raw` = 10,000 records**, all 6 datasets **Healthy**.
2. Click **Simulate -80% Drop** in the top bar (or open **Quality & Simulation** and click **Sudden Volume Drop**).
3. DataGuard automatically:
   - Truncates `sales_orders_raw.csv` from **10,000 → 2,000 records (-80%)** and logs a partial pipeline run.
   - Executes all 4 Pandas quality checks and detects the volume anomaly.
   - Raises a **CRITICAL** incident (`INC-2026-001`).
   - Traverses lineage (`sales_orders_raw → orders_clean → revenue_report → monthly_forecast`).
   - Ranks plausible root cause with weighted evidence and calibrated confidence.
   - Recalculates 4-dimension trust scores & purpose-aware suitability across datasets.
   - Creates a pending governance finding (`FND-001`).
4. Sign in as **Administrator**, open **Governance Review**, add notes, and click **Approve / Reject / Request Investigation**.
5. Click **Reset Demo** in the top bar to restore the clean 10,000-record baseline.

---

## REST API Summary

| Group | Endpoints |
|---|---|
| Auth | `POST /api/auth/login`, `POST /api/auth/logout`, `GET /api/auth/me` |
| Health | `GET /api/health` |
| Dashboard | `GET /api/dashboard` |
| Assets | `GET/POST /api/assets`, `GET/PUT/DELETE /api/assets/<id>`, `POST /api/assets/upload` |
| Lineage | `GET /api/lineage`, `GET /api/lineage/<id>/dependencies`, `GET/POST /api/lineage/relationships`, `DELETE /api/lineage/relationships/<id>` |
| Quality | `GET /api/quality/overview`, `POST /api/quality/run`, `POST /api/quality/run/<id>`, `GET/PUT /api/quality/schedule`, `POST /api/quality/cron/run` |
| Anomalies & Impact | `GET /api/anomalies`, `GET /api/impact/<id>` |
| Incidents | `GET /api/incidents`, `GET /api/incidents/<id>`, `POST /api/incidents/<id>/analyze`, `POST /api/incidents/<id>/ai-summary`, `PATCH /api/incidents/<id>/status` |
| Trust | `GET /api/trust`, `GET /api/trust/<id>`, `POST /api/trust/recalculate` |
| Governance | `GET /api/governance`, `POST /api/governance/<id>/decision` |
| Simulation | `POST /api/simulation/inject`, `POST /api/simulation/reset` |
| AI Copilot | `GET /api/chat/history`, `POST /api/chat`, `DELETE /api/chat/history` |

---

## Running Automated Tests

```powershell
pytest -v
```
Tests cover baseline seeding, registration, editing, CSV profiling, freshness/volume/schema/null checks, lineage traversal, RCA evidence ranking, trust score math, governance RBAC, full end-to-end `-80%` demo scenario, and demo reset.
