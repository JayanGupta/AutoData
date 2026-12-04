# System Architecture & Automated Health Metrics

Last automated check: **2026-12-04 20:15:15 UTC** ([Workflow Run](https://github.com/JayanGupta/AutoData/actions/runs/47416519235))

## Automated Code & Security Checks

| Check | Status | Details | Checked At |
| :--- | :--- | :--- | :--- |
| **Backend Unit & API Tests** | Failed | Ran 72 tests in 0.728s | 2026-12-04 20:15:15 UTC |
| **Backend Dependency Audit (`pip-audit`)** | Passed | `backend/requirements.txt` | 2026-12-04 20:15:15 UTC |
| **Frontend ESLint** | Passed | `npm run lint` | 2026-12-04 20:15:15 UTC |
| **Frontend Production Build** | Passed | `npm run build` | 2026-12-04 20:15:15 UTC |
| **Frontend TypeScript Check** | Passed | `tsc --noEmit` | 2026-12-04 20:15:15 UTC |
| **Frontend Security Audit (`npm audit`)** | Passed | `--omit=dev --audit-level=high` | 2026-12-04 20:15:15 UTC |

## Codebase Inventory

| Area | Count | Path |
| :--- | :--- | :--- |
| **Backend Python Modules** | 24 | `backend/app/` |
| **Backend Test Files** | 3 | `backend/tests/` |
| **Frontend TypeScript Files** | 57 | `frontend/app/`, `frontend/src/` |
| **Sample Datasets** | 3 | `sample_data/` |

*Updated automatically by the daily health-check workflow (`.github/workflows/daily_commit.yml`).*
