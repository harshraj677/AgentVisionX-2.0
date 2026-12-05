"""Saved prompts for the Playground. Running one is an ordinary POST /api/executions (workflow "agents") with
`origin` and `prompt_version_id`: there is no second way to run agents."""
import json
import uuid

from fastapi import Depends, Request
from pydantic import ValidationError

from app.auth.deps import Principal, require_user
from app.core.errors import AppError
from app.executions.trace import utc_now
from app.schemas.chat import ChatMessage
from app.schemas.playground import Prompt, PromptIn, PromptList, PromptRuns, PromptVersionIn

MAX_PROMPTS = 200
MAX_VERSIONS = 100


def visible(principal: Principal, table: str = "") -> tuple[str, tuple]:
    """Ownership rule shared by saved data: the owner, and in dev_header mode another device only its own."""
    p = f"{table}." if table else ""
    return f"{p}owner=? AND (? IS NULL OR {p}client=?)", (principal.owner or "", principal.client, principal.client)


async def _gate(request: Request, text: str, ack: bool) -> None:
    """Text is stored only if the same privacy gate that guards a run accepts it."""
    state = request.app.state
    if len(text) > state.settings.max_message_chars:
        raise AppError(422, "message_too_long", f"Prompts are limited to {state.settings.max_message_chars} characters.")
    await state.privacy.enforce([ChatMessage(role="user", content=text)], ack, request.state.request_id)


def _config(body: PromptVersionIn) -> str:
    try:
        return json.dumps(body.checked_config())
    except ValidationError:
        raise AppError(422, "invalid_configuration", "The saved run options are not valid.") from None


def _load(db, principal: Principal, prompt_id: str | None = None) -> list[Prompt]:
    where, args = visible(principal)
    if prompt_id:
        where, args = where + " AND id=?", (*args, prompt_id)
    prompts = db.execute(f"SELECT * FROM prompts WHERE {where} ORDER BY created_at DESC, rowid DESC", args).fetchall()
    return [Prompt(id=p["id"], name=p["name"], created_at=p["created_at"], versions=[
        {**dict(v), "config": json.loads(v["config"])}
        for v in db.execute("SELECT id, version, text, config, created_at FROM prompt_versions WHERE prompt_id=? "
                            "ORDER BY version", (p["id"],)).fetchall()]) for p in prompts]


def _one(db, principal: Principal, prompt_id: str) -> Prompt:
    found = _load(db, principal, prompt_id)
    if not found:
        raise AppError(404, "prompt_not_found", "There is no such prompt.")
    return found[0]


def _add_version(db, prompt_id: str, number: int, text: str, config: str) -> None:
    db.execute("INSERT INTO prompt_versions VALUES (?,?,?,?,?,?)",
               (f"pv_{uuid.uuid4().hex}", prompt_id, number, text, config, utc_now()))


async def list_prompts(request: Request, principal: Principal = Depends(require_user)) -> PromptList:
    with request.app.state.history.transaction() as db:
        return PromptList(prompts=_load(db, principal))


async def create_prompt(body: PromptIn, request: Request, principal: Principal = Depends(require_user)) -> Prompt:
    await _gate(request, f"{body.name}\n{body.text}", body.privacy_ack)
    config = _config(body)
    with request.app.state.history.transaction() as db:
        if len(_load(db, principal)) >= MAX_PROMPTS:
            raise AppError(409, "too_many_prompts", f"Up to {MAX_PROMPTS} prompts can be saved.")
        prompt_id = f"pr_{uuid.uuid4().hex}"
        db.execute("INSERT INTO prompts VALUES (?,?,?,?,?)",
                   (prompt_id, principal.owner or "", principal.client, body.name, utc_now()))
        _add_version(db, prompt_id, 1, body.text, config)
        return _one(db, principal, prompt_id)


async def add_version(prompt_id: str, body: PromptVersionIn, request: Request,
                      principal: Principal = Depends(require_user)) -> Prompt:
    await _gate(request, body.text, body.privacy_ack)
    config = _config(body)
    with request.app.state.history.transaction() as db:
        prompt = _one(db, principal, prompt_id)
        if len(prompt.versions) >= MAX_VERSIONS:
            raise AppError(409, "too_many_versions", f"A prompt can have up to {MAX_VERSIONS} versions.")
        _add_version(db, prompt_id, prompt.versions[-1].version + 1, body.text, config)
        return _one(db, principal, prompt_id)


async def prompt_runs(prompt_id: str, request: Request, principal: Principal = Depends(require_user)) -> PromptRuns:
    history = request.app.state.history
    with history.transaction() as db:
        versions = {v.id: v.version for v in _one(db, principal, prompt_id).versions}
    where, args = visible(principal)
    marks = ",".join("?" * len(versions))
    rows = history.runs_where(f"{where} AND json_extract(config, '$.prompt_version_id') IN ({marks})",
                              (*args, *versions), 100)
    runs = []
    for s, meta in rows:
        result = s.result or {}
        quality = result.get("quality") or {}
        version_id = meta["config"]["prompt_version_id"]
        runs.append({
            "execution_id": s.execution_id, "version_id": version_id, "version": versions[version_id],
            "status": s.status, "created_at": s.created_at, "duration_ms": s.duration_ms, "usage": s.usage,
            "models": result.get("models") or [], "agents": (s.orchestration or {}).get("selected_agents") or [],
            "quality_status": quality.get("status"), "revisions": quality.get("revisions"),
            "source_count": len(result.get("sources") or []), "response": result.get("response"),
            "error": s.error.message if s.error else None,
        })
    return PromptRuns(runs=runs)


# (method, path, handler, response model, status)
ROUTES = (
    ("GET", "/api/prompts", list_prompts, PromptList, 200),
    ("POST", "/api/prompts", create_prompt, Prompt, 201),
    ("POST", "/api/prompts/{prompt_id}/versions", add_version, Prompt, 201),
    ("GET", "/api/prompts/{prompt_id}/runs", prompt_runs, PromptRuns, 200),
)
