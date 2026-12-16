# System Architecture & Automated Health Metrics

Last automated check: **2026-12-16 20:43:47 UTC** ([Workflow Run](https://github.com/JayanGupta/AutoData/actions/runs/49900090991))

## Automated Code & Security Checks

| Check | Status | Details | Checked At |
| :--- | :--- | :--- | :--- |
| **Backend Unit & API Tests** | Passed | Ran 80 tests in 3.237s | 2026-12-16 20:43:47 UTC |
| **Backend Dependency Audit (`pip-audit`)** | Passed | `backend/requirements.txt` | 2026-12-16 20:43:47 UTC |
| **Frontend ESLint** | Passed | `npm run lint` | 2026-12-16 20:43:47 UTC |
| **Frontend Production Build** | Passed | `npm run build` | 2026-12-16 20:43:47 UTC |
| **Frontend TypeScript Check** | Passed | `tsc --noEmit` | 2026-12-16 20:43:47 UTC |
| **Frontend Security Audit (`npm audit`)** | Passed | `--omit=dev --audit-level=high` | 2026-12-16 20:43:47 UTC |

## Codebase Inventory

| Area | Count | Path |
| :--- | :--- | :--- |
| **Backend Python Modules** | 25 | `backend/app/` |
| **Backend Test Files** | 4 | `backend/tests/` |
| **Frontend TypeScript Files** | 57 | `frontend/app/`, `frontend/src/` |
| **Sample Datasets** | 3 | `sample_data/` |

*Updated automatically by the daily health-check workflow (`.github/workflows/daily_commit.yml`).*
