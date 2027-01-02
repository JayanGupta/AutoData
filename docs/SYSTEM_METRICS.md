# System Architecture & Automated Health Metrics

Last automated check: **2027-01-02 17:51:19 UTC** ([Workflow Run](https://github.com/JayanGupta/AutoData/actions/runs/53334616942))

## Automated Code & Security Checks

| Check | Status | Details | Checked At |
| :--- | :--- | :--- | :--- |
| **Backend Unit & API Tests** | Passed | Ran 93 tests in 7.225s | 2027-01-02 17:51:19 UTC |
| **Backend Dependency Audit (`pip-audit`)** | Passed | `backend/requirements.txt` | 2027-01-02 17:51:19 UTC |
| **Frontend ESLint** | Passed | `npm run lint` | 2027-01-02 17:51:19 UTC |
| **Frontend Production Build** | Passed | `npm run build` | 2027-01-02 17:51:19 UTC |
| **Frontend TypeScript Check** | Passed | `tsc --noEmit` | 2027-01-02 17:51:19 UTC |
| **Frontend Security Audit (`npm audit`)** | Passed | `--omit=dev --audit-level=high` | 2027-01-02 17:51:19 UTC |

## Codebase Inventory

| Area | Count | Path |
| :--- | :--- | :--- |
| **Backend Python Modules** | 26 | `backend/app/` |
| **Backend Test Files** | 5 | `backend/tests/` |
| **Frontend TypeScript Files** | 57 | `frontend/app/`, `frontend/src/` |
| **Sample Datasets** | 3 | `sample_data/` |

*Updated automatically by the daily health-check workflow (`.github/workflows/daily_commit.yml`).*
