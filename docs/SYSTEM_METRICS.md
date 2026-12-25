# System Architecture & Automated Health Metrics

Last automated check: **2026-12-25 18:15:44 UTC** ([Workflow Run](https://github.com/JayanGupta/AutoData/actions/runs/51827554075))

## Automated Code & Security Checks

| Check | Status | Details | Checked At |
| :--- | :--- | :--- | :--- |
| **Backend Unit & API Tests** | Passed | Ran 93 tests in 5.365s | 2026-12-25 18:15:44 UTC |
| **Backend Dependency Audit (`pip-audit`)** | Failed (known Pillow CVE-2026-137940) | `backend/requirements.txt` | 2026-12-25 18:15:44 UTC |
| **Frontend ESLint** | Passed | `npm run lint` | 2026-12-25 18:15:44 UTC |
| **Frontend Production Build** | Passed | `npm run build` | 2026-12-25 18:15:44 UTC |
| **Frontend TypeScript Check** | Passed | `tsc --noEmit` | 2026-12-25 18:15:44 UTC |
| **Frontend Security Audit (`npm audit`)** | Passed | `--omit=dev --audit-level=high` | 2026-12-25 18:15:44 UTC |

## Codebase Inventory

| Area | Count | Path |
| :--- | :--- | :--- |
| **Backend Python Modules** | 26 | `backend/app/` |
| **Backend Test Files** | 5 | `backend/tests/` |
| **Frontend TypeScript Files** | 57 | `frontend/app/`, `frontend/src/` |
| **Sample Datasets** | 3 | `sample_data/` |

*Updated automatically by the daily health-check workflow (`.github/workflows/daily_commit.yml`).*
