"""Registry, contracts, routing rules, planning, scheduling and lifecycle. No server, provider or network."""
import asyncio
from typing import get_args

import pytest
from pydantic import ValidationError

from app.agents.contracts import AgentId, AgentInput, AgentOutput, PlanStep, SourceReference
from app.agents.llm import UsageMeter, parse_json
from app.agents.planner import build_plan
from app.agents.registry import AGENTS
from app.agents.router import _RouterReply, decide, fallback_decision
from app.agents.scheduler import run_plan
from app.core.errors import AppError
from app.executions.trace import ExecutionRecorder, InvalidTransition
from app.schemas.chat import Usage
from app.schemas.execution import ExecutionNode
from tests.agent_fakes import routing

IDS = ["search", "research", "analysis", "writing", "quality"]


def test_the_registry_holds_exactly_the_five_agents_and_cannot_be_extended():
    assert list(AGENTS) == IDS == list(get_args(AgentId))
    with pytest.raises(TypeError):
        AGENTS["coding"] = AGENTS["search"]


def test_the_contract_rejects_unknown_agents_and_unknown_fields():
    base = {"execution_id": "e", "agent_id": "search", "user_query": "q"}
    AgentInput(**base)
    with pytest.raises(ValidationError):
        AgentInput(**{**base, "agent_id": "coding"})
    with pytest.raises(ValidationError):
        AgentInput(**base, api_key="x")
    with pytest.raises(ValidationError):
        AgentOutput(execution_id="e", agent_id="search", status="done", started_at="a", completed_at="b", duration_ms=1)


def test_source_evidence_is_never_serialised():
    ref = SourceReference(id=1, title="t", url="https://a.org", domain="a.org", retrieved_at="now", evidence="PAGE TEXT")
    assert "PAGE TEXT" not in ref.model_dump_json() and "PAGE TEXT" not in repr(ref)


def test_token_usage_is_unavailable_rather_than_partial():
    reported = Usage(input_tokens=1, output_tokens=2, total_tokens=3, source="provider")
    assert UsageMeter([reported, reported]).total().total_tokens == 6
    assert UsageMeter([reported, Usage()]).total() is None
    assert UsageMeter().total() is None


@pytest.mark.parametrize("flags, expected", [
    (dict(search=False, research=False, analysis=True), ["analysis", "writing", "quality"]),
    (dict(search=True, research=True, analysis=False), ["search", "research", "writing", "quality"]),
    (dict(search=True, research=True, analysis=True), IDS),
    (dict(search=False, research=False, analysis=False), ["writing", "quality"]),
    (dict(search=False, research=True, analysis=False), ["search", "research", "writing", "quality"]),
])
def test_selection_follows_the_fixed_rules(flags, expected):
    d = decide(flags["search"], flags["research"], flags["analysis"], True, reasoning="r")
    assert d.selected_agents == expected


@pytest.mark.parametrize("text", [
    "not json", "{}", '{"needs_web_search": true}',
    routing()[:-1] + ', "agents": ["coding"]}',  # an invented agent cannot get through
])
def test_an_invalid_routing_reply_is_rejected(text):
    with pytest.raises(AppError) as caught:
        parse_json(text, _RouterReply)
    assert caught.value.code == "agent_invalid_output"


def test_fenced_json_is_accepted():
    assert parse_json(f"```json\n{routing(analysis=True)}\n```", _RouterReply).needs_analysis


@pytest.mark.parametrize("query, expected", [
    ("What is machine learning?", ["analysis", "writing", "quality"]),
    ("Find the latest developments in AI.", ["search", "research", "writing", "quality"]),
    ("Compare the latest AI models on performance and pricing.", IDS),
    ("Write a professional email requesting an internship.", ["writing", "quality"]),
])
def test_fallback_rules_stay_selective(query, expected):
    d = fallback_decision(query, "provider_timeout")
    assert d.selected_agents == expected and d.source == "fallback" and d.fallback_reason == "provider_timeout"


def deps(decision):
    return {s.agent_id: (s.depends_on, s.optional_depends_on) for s in build_plan(decision)}


def test_plan_dependencies_for_research_and_comparison():
    d = deps(decide(True, True, True, True, reasoning="r"))
    assert d == {
        "search": ([], []), "research": (["agent_search"], []), "analysis": (["agent_research"], []),
        "writing": (["agent_research"], ["agent_analysis"]), "quality": (["agent_writing"], []),
    }


def test_independent_analysis_is_planned_in_parallel_with_retrieval():
    d = deps(decide(True, True, True, False, reasoning="r"))
    assert d["analysis"] == ([], []) and d["search"] == ([], [])


def test_writing_alone_has_no_dependencies():
    assert deps(decide(False, False, False, False, reasoning="r"))["writing"] == ([], [])


def step(name, *needs, optional=()):
    return PlanStep(node_id=name, agent_id="writing", depends_on=list(needs), optional_depends_on=list(optional))


def schedule(steps, outcomes=None, limit=3, delay=0.02):
    log, active, peak, skipped = [], [0], [0], []

    async def run(s):
        active[0] += 1
        peak[0] = max(peak[0], active[0])
        log.append(("start", s.node_id))
        await asyncio.sleep(delay)
        log.append(("end", s.node_id))
        active[0] -= 1
        return (outcomes or {}).get(s.node_id, True)

    results = asyncio.run(run_plan(steps, run, on_queued=lambda s: None,
                                   on_skipped=lambda s, b: skipped.append((s.node_id, b)), max_concurrency=limit))
    return results, log, peak[0], skipped


def test_dependencies_run_in_order():
    _, log, peak, _ = schedule([step("c", "b"), step("b", "a"), step("a")])
    assert log == [(k, n) for n in "abc" for k in ("start", "end")] and peak == 1


def test_independent_steps_overlap_and_concurrency_is_bounded():
    steps = [step(n) for n in "abcd"] + [step("z", *"abcd")]
    _, log, peak, _ = schedule(steps, limit=2)
    assert peak == 2 and log[-2:] == [("start", "z"), ("end", "z")]
    assert schedule(steps, limit=5)[2] == 4


def test_a_failure_skips_dependents_but_not_independent_branches():
    steps = [step("a"), step("b", "a"), step("c", "b"), step("d")]
    results, log, _, skipped = schedule(steps, outcomes={"a": False})
    assert results == {"a": False, "b": False, "c": False, "d": True}
    assert [n for n, _ in skipped] == ["b", "c"] and ("start", "b") not in log


def test_an_optional_dependency_does_not_block():
    results, *_ = schedule([step("a"), step("b"), step("c", "a", optional=["b"])], outcomes={"b": False})
    assert results["c"] is True


@pytest.mark.parametrize("steps", [[step("a", "b"), step("b", "a")], [step("a", "ghost")]])
def test_cycles_and_unknown_dependencies_are_refused(steps):
    with pytest.raises(ValueError):
        schedule(steps)


def test_cancelling_the_scheduler_cancels_running_steps():
    stopped = []

    async def main():
        async def run(s):
            try:
                await asyncio.sleep(10)
            except asyncio.CancelledError:
                stopped.append(s.node_id)
                raise

        task = asyncio.create_task(run_plan([step("a"), step("b")], run, on_queued=lambda s: None,
                                            on_skipped=lambda s, b: None, max_concurrency=2))
        await asyncio.sleep(0.02)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(main())
    assert sorted(stopped) == ["a", "b"]


def agents_recorder(*ids):
    events = []
    rec = ExecutionRecorder("agents", publish=events.append)
    rec.start()
    rec.add_nodes([ExecutionNode(id=i, execution_id=rec.execution_id, name=i, type="agent", description="d",
                                 agent_id="search", depends_on=["agent_routing"]) for i in ids])
    return rec, events


def test_agent_lifecycle_events_and_parallel_running_nodes():
    rec, events = agents_recorder("a", "b")
    for n in "ab":
        rec.queue_node(n)
        rec.start_node(n)
    assert [x.status for x in rec.state.nodes if x.agent_id] == ["running", "running"]
    rec.complete_node("a")
    assert rec.state.current_node_id == "b"
    types = [e.event_type for e in events if e.node_id == "a" and e.event_type != "agent.log"]
    assert types == ["agent.queued", "agent.started", "agent.completed"]
    assert all(e.agent_id == "search" for e in events if e.node_id in ("a", "b"))
    assert [e.seq for e in events] == list(range(1, len(events) + 1))


def test_illegal_and_duplicate_transitions_are_refused():
    rec, _ = agents_recorder("a")
    with pytest.raises(InvalidTransition):
        rec.complete_node("a")
    rec.start_node("a")
    with pytest.raises(InvalidTransition):
        rec.start_node("a")
    rec.complete_node("a")
    for action in (rec.start_node, rec.queue_node, rec.complete_node, rec.skip_node):
        with pytest.raises(InvalidTransition):
            action("a")


def test_cancel_ends_every_unfinished_node_once_and_nothing_follows():
    rec, events = agents_recorder("a", "b")
    rec.start_node("a")
    rec.cancel()
    rec.cancel()
    rec.log("INFO", "late")
    assert rec.state.status == "cancelled"
    assert {n.status for n in rec.state.nodes} == {"cancelled"}
    assert [e.event_type for e in events][-2:] == ["orchestration.cancelled", "execution.cancelled"]
    assert sum(e.event_type == "execution.cancelled" for e in events) == 1


def test_a_multi_agent_run_cannot_complete_without_a_final_response():
    rec, _ = agents_recorder("a")
    with pytest.raises(InvalidTransition):
        rec.complete({})


def test_chat_graphs_cannot_be_extended():
    rec = ExecutionRecorder("chat")
    rec.start()
    with pytest.raises(InvalidTransition):
        rec.add_nodes([])
