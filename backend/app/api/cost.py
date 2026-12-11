"""Estimated cost = provider-reported tokens x prices the user (or the server configuration) supplied. The app ships no
prices. A call with no reported usage, or no price in force when it was made, is counted as unknown, never as zero.
This is an estimate for planning, not an invoice."""
import uuid
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal

from fastapi import Depends, Query, Request

from app.auth.deps import Principal, require_user
from app.core.errors import AppError
from app.executions.trace import utc_now
from app.schemas.cost import BudgetIn, CostReport, ExecutionMetrics, Price, PriceIn

MAX_PRICES = 500


def _only_this_computer(principal: Principal) -> None:
    if principal.client is not None:
        raise AppError(403, "local_only", "In development mode, prices and budgets can only be changed on the server's computer.")


def _configured(settings) -> list[Price]:
    """Prices from MODEL_PROFILES (server configuration); they carry no date."""
    found = []
    for model, profile in settings.model_profiles.items():  # keyed by model name, whatever the provider
        if profile.input_cost_per_mtok is None or profile.output_cost_per_mtok is None:
            continue
        found.append(Price(provider="any", model=model, input_per_mtok=profile.input_cost_per_mtok,
                           output_per_mtok=profile.output_cost_per_mtok, note="MODEL_PROFILES in the server configuration",
                           origin="server_config"))
    return found


def price_for(prices: list[Price], provider: str, model: str, day: str) -> Price | None:
    """The newest entered price in force on that day; else the undated server price; else unknown."""
    matches = [p for p in prices if p.model == model and (p.provider == provider or p.origin == "server_config")]
    entered = [p for p in matches if p.effective_from and p.effective_from <= day]
    if entered:
        return max(entered, key=lambda p: (p.effective_from, p.created_at or ""))
    return next((p for p in matches if p.origin == "server_config"), None)


def call_cost(row: dict[str, Any], price: Price | None) -> float | None:
    inp, out, total = row["input_tokens"], row["output_tokens"], row["total_tokens"]
    if price is None or inp is None or (out is None and total is None):
        return None
    # A total above input+output (Gemini's thinking tokens) is billed as output.
    billed_output = max(out or 0, (total - inp) if total is not None else 0)
    return (inp * price.input_per_mtok + billed_output * price.output_per_mtok) / 1_000_000


def figures(rows: list[dict[str, Any]]) -> dict[str, Any]:
    def total(key: str):
        known = [r[key] for r in rows if r[key] is not None]
        return sum(known) if known else None

    costs = [r["cost"] for r in rows if r["cost"] is not None]
    without_usage = sum(r["total_tokens"] is None for r in rows)
    return {
        "model_calls": len(rows), "input_tokens": total("input_tokens"), "output_tokens": total("output_tokens"),
        "total_tokens": total("total_tokens"), "estimated_cost": round(sum(costs), 8) if costs else None,
        "priced_calls": len(costs), "calls_without_usage": without_usage,
        "calls_without_price": sum(r["cost"] is None and r["total_tokens"] is not None for r in rows),
    }


def _bucket_start(day: date, bucket: str) -> date:
    if bucket == "week":
        return day - timedelta(days=day.weekday())
    return day.replace(day=1) if bucket == "month" else day


def build_report(calls: list[dict[str, Any]], prices: list[Price], budgets: list[dict], bucket: str,
                 tz_offset_minutes: int, since: str | None, now: datetime) -> dict[str, Any]:
    shift = timedelta(minutes=tz_offset_minutes)
    for row in calls:
        moment = datetime.fromisoformat(row["ts"])
        row["day"] = (moment + shift).date()
        row["cost"] = call_cost(row, price_for(prices, row["provider"], row["model"], row["day"].isoformat()))
    shown = [r for r in calls if not since or r["day"].isoformat() >= since]

    def grouped(key, limit: int | None = None) -> list[dict]:
        groups: dict[str, list] = defaultdict(list)
        for r in shown:
            groups[key(r)].append(r)
        items = list(groups.items())
        if limit:  # most recent first
            items = sorted(items, key=lambda kv: max(r["ts"] for r in kv[1]), reverse=True)[:limit]
        return [{"key": k, **figures(v)} for k, v in items]

    today = (now + shift).date()
    status = []
    for b in budgets:
        spent = figures([r for r in calls if r["day"] >= _bucket_start(today, b["period"])])
        cost, unpriced = spent["estimated_cost"], spent["model_calls"] - spent["priced_calls"]
        if cost is None and spent["model_calls"]:
            percent, state = None, "unknown"
        else:
            percent = round(100 * (cost or 0) / b["amount"], 2)
            state = "exceeded" if percent >= 100 else "warning" if percent >= b["warn_percent"] else "ok"
            if state == "ok" and unpriced:  # the real spend is higher by an unknown amount: not known to be within budget
                state = "unknown"
        status.append({**b, "spent": cost, "unpriced_calls": unpriced, "percent": percent, "state": state})
    return {
        "totals": figures(shown),
        "by_model": grouped(lambda r: f"{r['provider']} / {r['model']}"),
        "by_provider": grouped(lambda r: r["provider"]),
        "by_agent": grouped(lambda r: r["agent"] or r["workflow"]),
        "by_workflow": grouped(lambda r: r["workflow"]),
        "by_execution": grouped(lambda r: r["execution_id"] or "(not part of an execution)", limit=50),
        "trend": sorted(grouped(lambda r: _bucket_start(r["day"], bucket).isoformat()), key=lambda g: g["key"])[-60:],
        "unpriced_models": sorted({f"{r['provider']} / {r['model']}" for r in calls
                                   if r["cost"] is None and r["total_tokens"] is not None}),
        "budgets": status, "bucket": bucket, "prices": prices,
        "tracking_since": min((r["ts"] for r in calls), default=None),
    }


def _settings_rows(db, owner: str) -> tuple[list[Price], list[dict]]:
    prices = [Price(**{k: v for k, v in dict(r).items() if k != "owner"}) for r in db.execute(
        "SELECT * FROM prices WHERE owner=? ORDER BY provider, model, effective_from DESC", (owner,)).fetchall()]
    budgets = [dict(r) for r in db.execute(
        "SELECT period, amount, warn_percent FROM budgets WHERE owner=? ORDER BY period", (owner,)).fetchall()]
    return prices, budgets


def _report(request: Request, principal: Principal, bucket: str = "day", tz_offset_minutes: int = 0,
            days: int | None = None) -> CostReport:
    owner = principal.owner or ""
    with request.app.state.history.transaction() as db:
        prices, budgets = _settings_rows(db, owner)
    now = datetime.now(timezone.utc)
    since = ((now + timedelta(minutes=tz_offset_minutes)).date() - timedelta(days=days - 1)).isoformat() if days else None
    return CostReport(**build_report(request.app.state.usage.calls(owner), [*prices, *_configured(request.app.state.settings)],
                                     budgets, bucket, tz_offset_minutes, since, now))


async def cost_report(
    request: Request, principal: Principal = Depends(require_user), bucket: Literal["day", "week", "month"] = "day",
    tz_offset_minutes: int = Query(default=0, ge=-840, le=840), days: int | None = Query(default=None, ge=1, le=3660),
) -> CostReport:
    return _report(request, principal, bucket, tz_offset_minutes, days)


async def add_price(body: PriceIn, request: Request, principal: Principal = Depends(require_user)) -> CostReport:
    """Adds a dated price. Earlier entries are kept, so past estimates stay reproducible."""
    _only_this_computer(principal)
    try:
        date.fromisoformat(body.effective_from)
    except ValueError:
        raise AppError(422, "invalid_date", "effective_from is not a real date.") from None
    owner = principal.owner or ""
    with request.app.state.history.transaction() as db:
        if len(_settings_rows(db, owner)[0]) >= MAX_PRICES:
            raise AppError(409, "too_many_prices", f"Up to {MAX_PRICES} price entries can be saved.")
        db.execute("INSERT INTO prices VALUES (?,?,?,?,?,?,?,?,?)",
                   (f"price_{uuid.uuid4().hex}", owner, body.provider, body.model, body.input_per_mtok,
                    body.output_per_mtok, body.note, body.effective_from, utc_now()))
    return _report(request, principal)


async def set_budget(body: BudgetIn, request: Request, principal: Principal = Depends(require_user)) -> CostReport:
    """A budget only warns; nothing is blocked."""
    _only_this_computer(principal)
    owner = principal.owner or ""
    with request.app.state.history.transaction() as db:
        if body.amount:
            db.execute("INSERT OR REPLACE INTO budgets VALUES (?,?,?,?,?)",
                       (owner, body.period, body.amount, body.warn_percent, utc_now()))
        else:
            db.execute("DELETE FROM budgets WHERE owner=? AND period=?", (owner, body.period))
    return _report(request, principal)


def _alternatives(calls: list[dict], candidates: list[tuple[str, str]], prices: list[Price], day: str) -> list[dict]:
    """For each priced (agent, model) pair, the cheapest other usable model that has a price."""
    groups: dict[tuple[str, str, str], list[dict]] = defaultdict(list)
    for row in calls:
        if row["cost"] is not None:
            groups[(row["agent"] or "workflow", row["provider"], row["model"])].append(row)
    found = []
    for (agent, provider, model), rows in groups.items():
        current = sum(r["cost"] for r in rows)
        options = []
        for other_provider, other_model in candidates:
            price = price_for(prices, other_provider, other_model, day)
            if (other_provider, other_model) != (provider, model) and price:
                options.append((sum(call_cost(r, price) for r in rows), f"{other_provider}/{other_model}"))
        if options and (best := min(options))[0] < current:
            found.append({"agent": agent, "from_model": f"{provider}/{model}", "to_model": best[1],
                          "current_cost": round(current, 8), "alternative_cost": round(best[0], 8),
                          "saving": round(current - best[0], 8)})
    return sorted(found, key=lambda a: -a["saving"])


async def execution_metrics(execution_id: str, request: Request,
                            principal: Principal = Depends(require_user)) -> ExecutionMetrics:
    """Tokens, latency and estimated cost of one execution, from the usage record and the prices you entered."""
    owner, state = principal.owner or "", request.app.state
    calls = state.usage.execution_calls(owner, execution_id)
    if calls is None:
        raise AppError(404, "execution_not_found", "No usage record for this execution.")
    with state.history.transaction() as db:
        entered, _ = _settings_rows(db, owner)
    prices = [*entered, *_configured(state.settings)]
    for row in calls:
        row["cost"] = call_cost(row, price_for(prices, row["provider"], row["model"], row["ts"][:10]))

    def grouped(key) -> list[dict]:
        groups: dict[str, list] = defaultdict(list)
        for row in calls:
            groups[key(row)].append(row)
        return [{"key": k, **figures(v)} for k, v in groups.items()]

    today = datetime.now(timezone.utc).date().isoformat()
    models = []
    for provider, model in dict.fromkeys((r["provider"], r["model"]) for r in calls):
        price = price_for(prices, provider, model, today)
        profile = state.settings.model_profiles.get(model)
        window = profile.context_window if profile else None
        adapter = state.router.provider(provider)
        if window is None and adapter is not None:
            window = await adapter.context_window(model)
        sizes = [r["input_tokens"] for r in calls
                 if (r["provider"], r["model"]) == (provider, model) and r["input_tokens"] is not None]
        models.append({"provider": provider, "model": model,
                       "input_per_mtok": price.input_per_mtok if price else None,
                       "output_per_mtok": price.output_per_mtok if price else None,
                       "price_note": price.note if price else None,
                       "context_window": window, "largest_input_tokens": max(sizes, default=None)})

    totals = figures(calls)
    return ExecutionMetrics(
        execution_id=execution_id, totals=totals,
        actual_cost=totals["estimated_cost"] if calls and totals["priced_calls"] == len(calls) else None,
        by_agent=grouped(lambda r: r["agent"] or "workflow"),
        by_model=grouped(lambda r: f"{r['provider']}/{r['model']}"),
        calls=calls, models=models,
        alternatives=_alternatives(calls, [(c.provider, c.model) for c in state.router.eligible()], prices, today),
        budgets=_report(request, principal).budgets)


ROUTES = (
    ("GET", "/api/executions/{execution_id}/metrics", execution_metrics, ExecutionMetrics, 200),
    ("GET", "/api/cost", cost_report, CostReport, 200),
    ("POST", "/api/cost/prices", add_price, CostReport, 201),
    ("POST", "/api/cost/budgets", set_budget, CostReport, 200),
)
