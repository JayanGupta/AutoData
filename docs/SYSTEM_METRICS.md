# System Architecture & Automated Health Metrics

Last automated check: **2027-01-01 19:23:34 UTC** ([Workflow Run](https://github.com/JayanGupta/AutoData/actions/runs/53187228953))

## Automated Code & Security Checks

| Check | Status | Details | Checked At |
| :--- | :--- | :--- | :--- |
| **Backend Unit & API Tests** | Passed | Ran 93 tests in 8.324s | 2027-01-01 19:23:34 UTC |
| **Backend Dependency Audit (`pip-audit`)** | Failed (known Pillow CVE-2026-137940) | `backend/requirements.txt` | 2027-01-01 19:23:34 UTC |
| **Frontend ESLint** | Passed | `npm run lint` | 2027-01-01 19:23:34 UTC |
| **Frontend Production Build** | Passed | `npm run build` | 2027-01-01 19:23:34 UTC |
| **Frontend TypeScript Check** | Passed | `tsc --noEmit` | 2027-01-01 19:23:34 UTC |
| **Frontend Security Audit (`npm audit`)** | Passed | `--omit=dev --audit-level=high` | 2027-01-01 19:23:34 UTC |

## Codebase Inventory

| Area | Count | Path |
| :--- | :--- | :--- |
| **Backend Python Modules** | 26 | `backend/app/` |
| **Backend Test Files** | 5 | `backend/tests/` |
| **Frontend TypeScript Files** | 57 | `frontend/app/`, `frontend/src/` |
| **Sample Datasets** | 3 | `sample_data/` |

*Updated automatically by the daily health-check workflow (`.github/workflows/daily_commit.yml`).*
