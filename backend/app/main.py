"""AutoData - FastAPI backend.

Exposes the data processing engine and the AI layer over HTTP so the frontend
can consume them. The app runs fully locally; an LLM API key is optional.

Highlights:
- Async upload jobs with real progress (POST /api/jobs/upload).
- Sync upload retained for scripting/tests (POST /api/datasets).
- Export of the current (possibly cleaned) dataset as CSV or XLSX.
- Reports in Markdown, HTML and PDF.
- Cleaning pipeline with history + undo.
"""

from __future__ import annotations

import io
import json
import logging
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from copy import copy

from pathlib import Path
from typing import Literal

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from . import config
from .ai import nlu
from .ai.sql_runner import QueryError, run_query
from .data_engine import preview_rows, rows_slice
from .data_engine.cleaning import matching_rows, prepare_clean, review_clean
from .data_engine.recipes import export_recipe, replay
from .data_engine.dashboard import calculate_dashboard_metrics
from .data_engine.loader import DataLoadError, fetch_google_sheet_tabs, load_dataframe, merge_dataframes
from .data_store.storage import load_dashboard_layout, save_dashboard_layout
from .report import build_report_html, build_report_markdown, build_report_pdf, prepare_report
from .security import RateLimitMiddleware
from .sessions.store import store
from .workspace import WorkspaceMiddleware, can_access, workspace_owner

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("autodata")

SAMPLE_DATA_DIR = Path(__file__).resolve().parents[2] / "sample_data"

SAMPLE_CATALOG = [
    {
        "name": "sales_data",
        "title": "Retail sales",
        "description": "1,201 orders with revenue, regions, channels and product categories. Includes deliberately injected quality issues to explore.",
        "file": "sales_data.csv",
        "file_type": ".csv",
        "tags": ["retail", "time series", "categories"],
    },
    {
        "name": "customer_churn",
        "title": "Customer churn",
        "description": "1,501 telecom customers with plans, contracts, usage and churn outcomes — ideal for classification-style exploration.",
        "file": "customer_churn.csv",
        "file_type": ".csv",
        "tags": ["telecom", "categories", "target"],
    },
    {
        "name": "web_traffic",
        "title": "Web traffic",
        "description": "365 days of marketing metrics with a clear trend and weekly seasonality — perfect for time-series analysis.",
        "file": "web_traffic.csv",
        "file_type": ".csv",
        "tags": ["marketing", "time series", "seasonality"],
    },
]

app = FastAPI(title="AI Data Analyst", version="2.0.0")

app.add_middleware(RateLimitMiddleware)
app.add_middleware(WorkspaceMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Retry-After"],
)


class AskRequest(BaseModel):
    question: str


class CleanRequest(BaseModel):
    action: str
    date_format: str | None = None
    column: str | None = None
    value: str | int | float | None = None
    columns: list[str] | None = None
    keep: Literal["first", "last"] | None = None
    operator: str | None = None
    expected_revision: str | None = None

    def operation_params(self) -> dict:
        return self.model_dump(exclude={"action", "expected_revision"}, exclude_none=True)


class GoogleSheetImportRequest(BaseModel):
    urls: list[str]
    combine: bool = False
    sheet_name: str | None = None


class MergeDatasetsRequest(BaseModel):
    left_session_id: str
    right_session_id: str
    how: str = "inner"
    left_on: str | None = None
    right_on: str | None = None
    name: str | None = None


class DashboardLayoutRequest(BaseModel):
    layout: dict


class ChartFilter(BaseModel):
    column: str
    operator: Literal["equals", "contains", "gt", "lt", "blank"]
    value: str = ""


class DashboardMetric(BaseModel):
    id: str = Field(max_length=160)
    type: Literal["kpi", "chart", "note"]
    column: str | None = None
    aggregation: Literal["sum", "avg", "min", "max", "count", "unique", "none"] | None = None
    x: str | None = None
    y: str | None = None


    chart_type: str | None = None
    date_axis: bool = False
    row_filter: ChartFilter | None = None


class DashboardMetricsRequest(BaseModel):
    row_filter: ChartFilter | None = None
    widgets: list[DashboardMetric] = Field(max_length=100)
    search: str = Field(default="", max_length=200)
    category_column: str = ""
    category_value: str = ""


class SqlRunRequest(BaseModel):
    query: str



class _JobStore:
    """In-memory registry of analysis jobs (status, stage, progress, result)."""

    def __init__(self):
        self._jobs: dict[str, dict] = {}
        self._lock = threading.Lock()
        self._last_sweep = time.monotonic()

    def _prune(self):
        now = time.monotonic()
        if now - self._last_sweep >= 60:
            self._jobs = {
                job_id: job for job_id, job in self._jobs.items()
                if job["finished_at"] is None or now - job["finished_at"] < 3600
            }
            self._last_sweep = now

    def create(self, name: str) -> str:
        job_id = uuid.uuid4().hex
        with self._lock:
            self._prune()
            self._jobs[job_id] = {
                "id": job_id,
                "name": name,
                "status": "queued",
                "stage": "validating",
                "progress": 0,
                "message": "Waiting to start",
                "error": None,
                "session_id": None,
                "finished_at": None,
                "owner": workspace_owner.get(),
            }
        return job_id

    def update(self, job_id: str, **fields) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is not None:
                job.update(fields)
                if job["status"] in {"done", "error"}:
                    job["finished_at"] = time.monotonic()

    def get(self, job_id: str) -> dict | None:
        with self._lock:
            self._prune()
            job = self._jobs.get(job_id)
            if job is None or not can_access(job["owner"]):
                return None
            return {key: value for key, value in job.items() if key not in {"finished_at", "owner"}}


jobs = _JobStore()
upload_workers = ThreadPoolExecutor(max_workers=2, thread_name_prefix="autodata-upload")
upload_slots = threading.BoundedSemaphore(6)


def _validate_upload(filename: str, data: bytes) -> None:
    """Shared validation for file uploads.

    Checks both file extension (against ``config.ALLOWED_EXTENSIONS``) and
    file size (against ``config.MAX_UPLOAD_BYTES``).  Raises
    :class:`~fastapi.HTTPException` with a descriptive 400 message on failure.
    """
    ext = Path(filename).suffix.lower()
    if ext not in config.ALLOWED_EXTENSIONS:
        allowed = ", ".join(sorted(config.ALLOWED_EXTENSIONS))
        raise HTTPException(
            status_code=400,
            detail=(
                f"Unsupported file type '{ext}'. "
                f"Allowed types: {allowed}"
            ),
        )
    if len(data) > config.MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=400,
            detail=(
                f"File is too large ({len(data) / (1024 * 1024):.1f} MB). "
                f"Maximum allowed size is {config.MAX_UPLOAD_MB} MB."
            ),
        )


def _get_session_or_404(session_id: str):
    session = store.get(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Dataset session not found or expired.")
    return session


def _snapshot(session_id: str) -> dict:
    session = _get_session_or_404(session_id)
    engine = session.engine
    snapshot = {
        "dataset": {
            "id": session.id,
            "name": session.name,
            "rows": engine.summary["row_count"],
            "columns": engine.summary["column_count"],
            "created_at": session.created_at,
            "last_access": session.last_access,
            "file_size": session.file_size,
            "file_type": session.file_type,
            "favorite": session.favorite,
            "preview": preview_rows(engine.df),
        },
        "revision": engine.revision,
        "summary": engine.summary,
        "columns": engine.columns,
        "quality": engine.quality,
        "charts": engine.chart_suggestions,
    }
    snapshot["dataset"]["quality_score"] = engine.quality["summary"]["quality_score"]
    return snapshot


def _run_analysis_job(job_id: str, data: bytes, filename: str, sheet_name: str | None) -> None:
    try:
        jobs.update(job_id, status="running", stage="loading", progress=15,
                    message="Parsing file…")
        df = load_dataframe(data, filename, sheet_name)
        jobs.update(job_id, stage="analyzing", progress=55, message="Profiling columns…")
        from .data_engine import analyze

        engine = analyze(df)
        jobs.update(job_id, stage="building", progress=85, message="Building charts and insights…")
        session = store.create(filename, engine, file_size=len(data), file_type=Path(filename).suffix or "")
        jobs.update(job_id, status="done", stage="done", progress=100,
                    message="Analysis complete", session_id=session.id)
    except DataLoadError as exc:
        jobs.update(job_id, status="error", error=str(exc))
    except Exception as exc:  # noqa: BLE001
        logger.exception("Analysis job %s failed", job_id)
        jobs.update(job_id, status="error", error=f"Analysis failed: {exc}")


@app.get("/api/workspace")
def initialize_workspace():
    return {"isolated": config.WORKSPACE_ISOLATION}


@app.get("/api/health")
def health():
    return {"status": "ok", "llm_enabled": config.llm_enabled(), "time": time.time()}


@app.get("/api/llm/status")
def llm_status():
    return {
        "enabled": config.llm_enabled(),
        "model": config.USER_LLM_MODEL if config.llm_enabled() else None,
        "base_url": config.USER_LLM_BASE_URL if config.llm_enabled() else None,
        "mode": "llm" if config.llm_enabled() else "local",
    }


@app.post("/api/jobs/upload")
async def create_upload_job(
    file: UploadFile = File(...),
    sheet_name: str | None = Form(default=None),
):
    if file.filename is None:
        raise HTTPException(status_code=400, detail="No file name provided.")
    if not upload_slots.acquire(blocking=False):
        raise HTTPException(status_code=429, detail="Upload queue is busy.", headers={"Retry-After": "5"})
    try:
        data = await file.read(config.MAX_UPLOAD_BYTES + 1)
        _validate_upload(file.filename, data)
        job_id = jobs.create(file.filename)
        future = upload_workers.submit(copy_context().run, _run_analysis_job, job_id, data, file.filename, sheet_name)
    except BaseException:
        upload_slots.release()
        raise
    future.add_done_callback(lambda _: upload_slots.release())
    return {"job_id": job_id, "name": file.filename}


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    return job


@app.post("/api/datasets")
async def upload_dataset(
    file: UploadFile = File(...),
    sheet_name: str | None = Form(default=None),
):
    if file.filename is None:
        raise HTTPException(status_code=400, detail="No file name provided.")
    data = await file.read(config.MAX_UPLOAD_BYTES + 1)
    _validate_upload(file.filename, data)
    try:
        df = await run_in_threadpool(load_dataframe, data, file.filename, sheet_name)
    except DataLoadError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    from .data_engine import analyze

    engine = await run_in_threadpool(analyze, df)
    session = await run_in_threadpool(
        store.create, file.filename, engine, file_size=len(data), file_type=Path(file.filename).suffix or ""
    )
    return await run_in_threadpool(_snapshot, session.id)


@app.post("/api/datasets/sample")
def upload_sample_dataset(name: str = "sales_data"):
    entry = next((s for s in SAMPLE_CATALOG if s["name"] == name), None)
    if entry is None:
        raise HTTPException(status_code=400, detail=f"Unknown sample dataset '{name}'.")
    path = SAMPLE_DATA_DIR / entry["file"]
    try:
        data = path.read_bytes()
        df = load_dataframe(data, path.name)
    except DataLoadError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail="Sample data not available.") from exc

    from .data_engine import analyze

    engine = analyze(df)
    session = store.create(path.name, engine, file_size=len(data), file_type=".csv")
    return _snapshot(session.id)


@app.get("/api/samples")
def list_samples():
    catalog = []
    for entry in SAMPLE_CATALOG:
        path = SAMPLE_DATA_DIR / entry["file"]
        size = path.stat().st_size if path.exists() else 0
        catalog.append({**entry, "size": size})
    return {"samples": catalog}


@app.get("/api/datasets/{session_id}")
def get_dataset(session_id: str):
    return _snapshot(session_id)


@app.get("/api/datasets")
def list_datasets():
    return {"datasets": store.list_sessions()}


@app.delete("/api/datasets/{session_id}")
def delete_dataset(session_id: str):
    if not store.delete(session_id):
        raise HTTPException(status_code=404, detail="Dataset session not found.")
    return {"ok": True}


class UpdateDatasetRequest(BaseModel):
    name: str | None = None
    favorite: bool | None = None


@app.patch("/api/datasets/{session_id}")
def update_dataset(session_id: str, request: UpdateDatasetRequest):
    session = _get_session_or_404(session_id)
    try:
        if request.name is not None:
            updated = store.rename(session.id, request.name)
            if updated is None:
                raise HTTPException(status_code=404, detail="Dataset session not found.")
        if request.favorite is not None:
            updated = store.set_favorite(session.id, request.favorite)
            if updated is None:
                raise HTTPException(status_code=404, detail="Dataset session not found.")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"session": next(
        (s for s in store.list_sessions() if s["id"] == session.id), None
    )}


@app.post("/api/datasets/{session_id}/duplicate")
def duplicate_dataset(session_id: str):
    dup = store.duplicate(session_id)
    if dup is None:
        raise HTTPException(status_code=404, detail="Dataset session not found.")
    return _snapshot(dup.id)


@app.get("/api/datasets/{session_id}/overview")
def get_overview(session_id: str):
    return _snapshot(session_id)


@app.get("/api/datasets/{session_id}/rows")
def get_rows(session_id: str, offset: int = 0, limit: int = 100,
             column: str | None = None, operator: str | None = None, value: str = ""):
    session = _get_session_or_404(session_id)
    if offset < 0 or limit < 1 or limit > 1000:
        raise HTTPException(status_code=400, detail="offset >= 0 and 1 <= limit <= 1000 required.")
    df = session.engine.df
    if column is not None or operator is not None:
        try:
            df = df.loc[matching_rows(df, column, operator, value)]
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    total = len(df)
    rows = rows_slice(df, offset=offset, limit=limit)
    return {
        "offset": offset,
        "limit": limit,
        "total": total,
        "columns": list(df.columns),
        "rows": rows,
    }


@app.get("/api/datasets/{session_id}/export")
def export_dataset(session_id: str, fmt: str = "csv"):
    session = _get_session_or_404(session_id)
    base = ".".join(session.name.rsplit(".", 1)[:-1]) if "." in session.name else session.name
    base = base or "dataset"
    if fmt == "csv":
        buf = io.StringIO()
        session.engine.df.to_csv(buf, index=False)
        content = buf.getvalue().encode("utf-8")
        media_type = "text/csv; charset=utf-8"
        filename = f"{base}-cleaned.csv"
    elif fmt == "xlsx":
        buf = io.BytesIO()
        with pd_writer(buf) as writer:
            session.engine.df.to_excel(writer, index=False, sheet_name="data")
        content = buf.getvalue()
        media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        filename = f"{base}-cleaned.xlsx"
    else:
        raise HTTPException(status_code=400, detail="fmt must be 'csv' or 'xlsx'.")
    return StreamingResponse(
        io.BytesIO(content),
        media_type=media_type,
        headers={"Content-Disposition": f"attachment; filename={json.dumps(filename)}"},
    )


def pd_writer(buf: io.BytesIO):
    """Context manager for pandas ExcelWriter (compat across pandas versions)."""
    import pandas as pd

    return pd.ExcelWriter(buf, engine="openpyxl")


@app.post("/api/datasets/{session_id}/clean/preview")
def preview_clean(session_id: str, request: CleanRequest):
    engine = _get_session_or_404(session_id).engine
    params = request.operation_params()
    try:
        result, description = prepare_clean(engine.df, request.action, params)
        review = review_clean(engine.df, result, description, request.action, params)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {**review, "revision": engine.revision}


def check_revision(expected: str | None, current: str):
    if expected is not None and expected != current:
        raise HTTPException(status_code=409, detail="The dataset changed. Review the current data and try again.")


@app.post("/api/datasets/{session_id}/clean")
def clean_dataset(session_id: str, request: CleanRequest):
    session = _get_session_or_404(session_id)
    with session.clean_lock:
        check_revision(request.expected_revision, session.engine.revision)
        try:
            _, description = session.apply_clean(request.action, request.operation_params())
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        try:
            store.persist(session)
        except Exception:
            session.undo_clean()
            raise
        snapshot = _snapshot(session.id)
        snapshot["cleaning"] = {"description": description, "history_length": len(session.history)}
        return snapshot


@app.post("/api/datasets/{session_id}/clean/undo")
def undo_clean(session_id: str, expected_revision: str | None = None):
    session = _get_session_or_404(session_id)
    with session.clean_lock:
        check_revision(expected_revision, session.engine.revision)
        previous = session.engine
        previous_entry = session.history[-1] if session.history else None
        restored = session.undo_clean()
        if restored is None:
            return {"ok": True, "undone": False}
        engine, description = restored
        try:
            store.persist(session)
        except Exception:
            session.history.append(previous_entry)
            session.engine = previous
            raise
        snapshot = _snapshot(session.id)
        snapshot["cleaning"] = {"description": description, "history_length": len(session.history), "undone": True}
        return snapshot


class RecipeRequest(BaseModel):
    content: str
    expected_revision: str


@app.get("/api/datasets/{session_id}/recipe")
def save_recipe(session_id: str, expected_revision: str):
    session = _get_session_or_404(session_id)
    with session.clean_lock:
        check_revision(expected_revision, session.engine.revision)
        try:
            return {"content": export_recipe(session.history)}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/datasets/{session_id}/recipe/preview")
def preview_recipe(session_id: str, request: RecipeRequest):
    engine = _get_session_or_404(session_id).engine
    check_revision(request.expected_revision, engine.revision)
    try:
        return {"revision": engine.revision, "reviews": replay(request.content, engine)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/datasets/{session_id}/recipe/apply")
def apply_recipe(session_id: str, request: RecipeRequest):
    session = _get_session_or_404(session_id)
    with session.clean_lock:
        check_revision(request.expected_revision, session.engine.revision)
        # Existing history entries and engines are immutable during cleaning.
        staged = copy(session)
        staged.history = session.history.copy()
        try:
            replay(request.content, session.engine, staged)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not store.commit_recipe(session, staged):
            raise HTTPException(status_code=409, detail="Dataset is no longer available.")
        return {"ok": True}


@app.get("/api/datasets/{session_id}/cleaning")
def cleaning_history(session_id: str):
    session = _get_session_or_404(session_id)
    return {"steps": session.cleaning_history(), "length": len(session.history)}


@app.get("/api/datasets/{session_id}/quality")
def get_quality(session_id: str):
    session = _get_session_or_404(session_id)
    return {"quality": session.engine.quality}


@app.get("/api/datasets/{session_id}/charts")
def get_charts(session_id: str):
    session = _get_session_or_404(session_id)
    return {"charts": session.engine.chart_suggestions, "correlations": session.engine.correlations}


@app.get("/api/datasets/{session_id}/insights")
def get_insights(session_id: str):
    session = _get_session_or_404(session_id)
    return {"insights": session.engine.cached_insights()}


@app.post("/api/datasets/{session_id}/insights/generate")
def regenerate_insights(session_id: str):
    session = _get_session_or_404(session_id)
    session.engine.invalidate()
    return {"insights": session.engine.cached_insights()}


@app.get("/api/datasets/{session_id}/suggested-questions")
def suggested_questions(session_id: str):
    session = _get_session_or_404(session_id)
    return {"questions": nlu.suggested_questions(session.engine)}


@app.post("/api/datasets/{session_id}/ask")
def ask_question(session_id: str, request: AskRequest):
    session = _get_session_or_404(session_id)
    if not request.question.strip():
        raise HTTPException(status_code=400, detail="Question cannot be empty.")
    try:
        result = nlu.answer(request.question.strip(), session.engine, memory=session.conversation)
    except Exception as exc:  # noqa: BLE001 - always return a graceful answer
        logger.exception("Question failed for session %s", session_id)
        result = {
            "answer": f"Sorry, something went wrong while answering ({(type(exc).__name__)}: {exc}). "
                      "Please rephrase your question.",
            "numbers": [],
            "explanation": "The analyst engine raised an error.",
            "mode": "error",
            "sql": None,
            "chart": None,
        }
    session.conversation.append({"role": "user", "content": request.question.strip()})
    session.conversation.append(
        {"role": "assistant", "content": result.get("answer", ""), "intent": result.get("intent")}
    )
    if len(session.conversation) > 20:
        session.conversation = session.conversation[-20:]
    store.persist(session)
    return result


@app.get("/api/datasets/{session_id}/report")
def get_report(session_id: str, fmt: str = "markdown", revision: str | None = None, sections: str | None = None):
    session = _get_session_or_404(session_id)
    engine, name = session.engine, session.name
    if revision is not None and revision != engine.revision:
        raise HTTPException(status_code=409, detail="The dataset changed. Reopen the report before exporting.")
    if fmt not in {"html", "markdown", "pdf"}:
        raise HTTPException(status_code=400, detail="fmt must be 'html', 'markdown', or 'pdf'.")

    try:
        report = prepare_report(engine, name, cleaning_steps=len(session.history),
                                sections=tuple(sections.split(",")) if sections is not None else None)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if fmt == "pdf":
        pdf = build_report_pdf(report)
        base = Path(name).stem or "dataset"
        return StreamingResponse(
            io.BytesIO(pdf),
            media_type="application/pdf",
            headers={"Content-Disposition": f"attachment; filename={json.dumps(base + '-report.pdf')}"},
        )
    md = build_report_markdown(report)
    if fmt == "html":
        return {"format": "html", "content": build_report_html(report), "markdown": md, "revision": engine.revision}
    return {"format": "markdown", "content": md, "markdown": md, "revision": engine.revision}


@app.get("/api/datasets/{session_id}/conversation")
def get_conversation(session_id: str):
    """Return the stored analyst conversation so it can be restored client-side."""
    session = _get_session_or_404(session_id)
    return {"conversation": session.conversation}


@app.get("/api/datasets/{session_id}/executive-summary")
def get_executive_summary(session_id: str):
    """Rule-based executive analytics: overview, KPIs, takeaways, recommendations."""
    session = _get_session_or_404(session_id)
    from .ai.executive import build_executive_summary

    return build_executive_summary(session.engine)


@app.get("/api/datasets/{session_id}/advanced-charts")
def get_advanced_charts(session_id: str):
    """Advanced chart specs plus intelligent recommendations for the data."""
    session = _get_session_or_404(session_id)
    from .data_engine.advanced_charts import build_advanced_charts, build_chart_recommendations

    return {
        "charts": build_advanced_charts(session.engine),
        "recommendations": build_chart_recommendations(session.engine),
    }


@app.post("/api/datasets/google-sheets")
def import_google_sheets(request: GoogleSheetImportRequest):
    """Import one or multiple Google Sheets / tabs by link or ID."""
    from .data_engine import analyze
    import pandas as pd

    valid_urls = [u.strip() for u in request.urls if u.strip()]
    if not valid_urls:
        raise HTTPException(status_code=400, detail="Please provide at least one Google Sheet URL or ID.")

    all_tabs: list[tuple[str, pd.DataFrame]] = []
    for url in valid_urls:
        try:
            tabs = fetch_google_sheet_tabs(url, target_sheet_name=request.sheet_name)
            all_tabs.extend(tabs)
        except DataLoadError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Failed to import from Google Sheets: {exc}") from exc

    if not all_tabs:
        raise HTTPException(status_code=400, detail="No readable sheets or data rows were found.")

    created_sessions = []
    if request.combine and len(all_tabs) > 1:
        # Combine all tabs into one single unified dataset
        combined_df = pd.concat([df for _, df in all_tabs], ignore_index=True, sort=False).dropna(how="all").dropna(axis=1, how="all").reset_index(drop=True)
        engine = analyze(combined_df)
        session = store.create(f"Combined Google Sheets ({len(all_tabs)} tabs)", engine, file_size=0, file_type=".gsheet")
        created_sessions.append(session)
    else:
        # Create individual dataset sessions for each tab / sheet
        for tab_name, df in all_tabs:
            engine = analyze(df)
            session = store.create(tab_name, engine, file_size=0, file_type=".gsheet")
            created_sessions.append(session)

    primary_session = created_sessions[0]
    return {
        "snapshot": _snapshot(primary_session.id),
        "created_ids": [s.id for s in created_sessions],
        "created_count": len(created_sessions),
        "sessions": store.list_sessions(),
    }


@app.post("/api/datasets/merge")
def merge_datasets_endpoint(request: MergeDatasetsRequest):
    """Merge or concatenate two datasets into a new combined dataset session."""
    from .data_engine import analyze

    left = _get_session_or_404(request.left_session_id)
    right = _get_session_or_404(request.right_session_id)

    try:
        merged_df = merge_dataframes(
            left.engine.df,
            right.engine.df,
            how=request.how,
            left_on=request.left_on,
            right_on=request.right_on,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Merge failed: {exc}") from exc

    merged_name = (request.name or f"{left.name} + {right.name}").strip()
    engine = analyze(merged_df)
    new_session = store.create(merged_name, engine, file_size=0, file_type=left.file_type or ".csv")
    return {
        "snapshot": _snapshot(new_session.id),
        "sessions": store.list_sessions(),
    }


@app.post("/api/datasets/{session_id}/dashboard-metrics")
def dashboard_metrics(session_id: str, request: DashboardMetricsRequest):
    session = _get_session_or_404(session_id)
    try:
        return calculate_dashboard_metrics(
            session.engine.df,
            [widget.model_dump() for widget in request.widgets],
            row_filter=request.row_filter.model_dump() if request.row_filter else None,
            search=request.search,
            category_column=request.category_column,
            category_value=request.category_value,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/datasets/{session_id}/dashboard-layout")
def get_dashboard_layout(session_id: str):
    """Load custom dashboard layout for a dataset session."""
    _get_session_or_404(session_id)
    layout = load_dashboard_layout(session_id)
    return {"layout": layout}


@app.post("/api/datasets/{session_id}/dashboard-layout")
def set_dashboard_layout(session_id: str, request: DashboardLayoutRequest):
    """Save custom dashboard layout for a dataset session."""
    _get_session_or_404(session_id)
    save_dashboard_layout(session_id, request.layout)
    return {"ok": True}


@app.post("/api/datasets/{session_id}/sql")
def execute_sql_query(session_id: str, request: SqlRunRequest):
    """Safely run SQL query on the dataset in-memory with validation."""
    session = _get_session_or_404(session_id)
    query = (request.query or "").strip()
    if not query:
        raise HTTPException(status_code=400, detail="Query cannot be empty.")

    start_time = time.time()
    try:
        result = run_query(session.engine.df, query)
        elapsed_ms = round((time.time() - start_time) * 1000, 2)
        result["elapsed_ms"] = elapsed_ms
        return result
    except QueryError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"SQL execution error: {exc}") from exc


@app.exception_handler(Exception)
async def unhandled_exception_handler(request, exc: Exception):
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"detail": "An unexpected error occurred."})
