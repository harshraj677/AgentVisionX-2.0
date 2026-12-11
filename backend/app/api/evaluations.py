"""Evaluation datasets and runs."""
import json
import uuid

from fastapi import Depends, Request

from app.api.playground import _gate, visible
from app.auth.deps import Principal, require_user
from app.core.errors import AppError
from app.executions.trace import utc_now
from app.schemas.chat import ChatMessage
from app.schemas.evaluation import Dataset, DatasetIn, DatasetList, EvalResult, EvalRun, EvalRunIn, EvalRunList, ExecutionEvalIn

MAX_DATASETS = 100


def _dataset(row) -> Dataset:
    return Dataset(id=row["id"], name=row["name"], created_at=row["created_at"], cases=json.loads(row["cases"]))


def _find(db, table: str, key: str, principal: Principal, what: str):
    where, args = visible(principal)
    row = db.execute(f"SELECT * FROM {table} WHERE id=? AND {where}", (key, *args)).fetchone()
    if row is None:
        raise AppError(404, f"{what}_not_found", f"There is no such {what}.")
    return row


async def list_datasets(request: Request, principal: Principal = Depends(require_user)) -> DatasetList:
    where, args = visible(principal)
    with request.app.state.history.transaction() as db:
        rows = db.execute(f"SELECT * FROM datasets WHERE {where} ORDER BY created_at DESC, rowid DESC", args).fetchall()
        return DatasetList(datasets=[_dataset(r) for r in rows])


async def create_dataset(body: DatasetIn, request: Request, principal: Principal = Depends(require_user)) -> Dataset:
    # Every stored text passes the privacy gate first.
    for case in body.cases:
        await _gate(request, "\n".join([case.question, case.expected, *case.must_include]), body.privacy_ack)
    where, args = visible(principal)
    with request.app.state.history.transaction() as db:
        if db.execute(f"SELECT COUNT(*) FROM datasets WHERE {where}", args).fetchone()[0] >= MAX_DATASETS:
            raise AppError(409, "too_many_datasets", f"Up to {MAX_DATASETS} datasets can be saved.")
        dataset_id = f"ds_{uuid.uuid4().hex}"
        db.execute("INSERT INTO datasets VALUES (?,?,?,?,?,?)",
                   (dataset_id, principal.owner or "", principal.client, body.name,
                    json.dumps([c.model_dump() for c in body.cases]), utc_now()))
        return _dataset(_find(db, "datasets", dataset_id, principal, "dataset"))


async def start_run(dataset_id: str, body: EvalRunIn, request: Request,
                    principal: Principal = Depends(require_user)) -> EvalRun:
    """Runs every case through the real agents: it spends provider calls."""
    state = request.app.state
    with state.history.transaction() as db:
        cases = _dataset(_find(db, "datasets", dataset_id, principal, "dataset")).cases
    for case in cases:  # ask for any confirmation before the batch starts, not as a failure of every case
        await state.privacy.enforce([ChatMessage(role="user", content=case.question)], body.privacy_ack,
                                    request.state.request_id)
    run_id = state.evaluations.start(dataset_id, cases, body, principal.owner, principal.client,
                                     request.state.request_id)
    with state.history.transaction() as db:
        return state.evaluations.load(db, _find(db, "eval_runs", run_id, principal, "run"), True)


async def list_runs(dataset_id: str, request: Request, principal: Principal = Depends(require_user)) -> EvalRunList:
    state = request.app.state
    where, args = visible(principal)
    with state.history.transaction() as db:
        _find(db, "datasets", dataset_id, principal, "dataset")
        rows = db.execute(f"SELECT * FROM eval_runs WHERE dataset_id=? AND {where} ORDER BY created_at DESC, rowid DESC "
                          "LIMIT 50", (dataset_id, *args)).fetchall()
        return EvalRunList(runs=[state.evaluations.load(db, r, False) for r in rows])


async def get_run(run_id: str, request: Request, principal: Principal = Depends(require_user)) -> EvalRun:
    state = request.app.state
    with state.history.transaction() as db:
        return state.evaluations.load(db, _find(db, "eval_runs", run_id, principal, "run"), True)


async def cancel_run(run_id: str, request: Request, principal: Principal = Depends(require_user)) -> EvalRun:
    state = request.app.state
    with state.history.transaction() as db:
        _find(db, "eval_runs", run_id, principal, "run")
    state.evaluations.cancel(run_id)
    return await get_run(run_id, request, principal)


async def evaluate_execution(execution_id: str, body: ExecutionEvalIn, request: Request,
                             principal: Principal = Depends(require_user)) -> EvalResult:
    """Scores one execution that already ran (used by the voice agent). Nothing is re-run; a model judgement is one extra
    call and only happens when `model_assisted` is true. A finished execution is required."""
    state = request.app.state
    record = state.executions.store.get(execution_id, principal.owner, principal.client)  # 404 if gone or not yours
    snapshot = record.recorder.snapshot()
    if snapshot.status not in ("completed", "failed", "cancelled"):
        raise AppError(409, "execution_not_finished", "Wait for the execution to finish before evaluating it.")
    return await state.evaluations.evaluate_execution(snapshot, body.model_assisted, principal.owner, request.state.request_id)


ROUTES = (
    ("POST", "/api/evaluations/executions/{execution_id}", evaluate_execution, EvalResult, 200),
    ("GET", "/api/evaluations/datasets", list_datasets, DatasetList, 200),
    ("POST", "/api/evaluations/datasets", create_dataset, Dataset, 201),
    ("GET", "/api/evaluations/datasets/{dataset_id}/runs", list_runs, EvalRunList, 200),
    ("POST", "/api/evaluations/datasets/{dataset_id}/runs", start_run, EvalRun, 202),
    ("GET", "/api/evaluations/runs/{run_id}", get_run, EvalRun, 200),
    ("POST", "/api/evaluations/runs/{run_id}/cancel", cancel_run, EvalRun, 200),
)
