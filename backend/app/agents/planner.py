"""Turns a routing decision into a dependency graph. The rules live here, not in any model."""
from app.agents.contracts import PlanStep, RoutingDecision


def node_id(agent_id: str, revision: int = 0) -> str:
    return f"agent_{agent_id}" if revision == 0 else f"agent_{agent_id}_rev{revision}"


def build_plan(decision: RoutingDecision) -> list[PlanStep]:
    selected = set(decision.selected_agents)
    steps: list[PlanStep] = []
    if "search" in selected:
        steps.append(PlanStep(node_id=node_id("search"), agent_id="search"))
    if "research" in selected:
        steps.append(PlanStep(node_id=node_id("research"), agent_id="research", depends_on=[node_id("search")]))
    retrieval_leaf = node_id("research") if "research" in selected else node_id("search") if "search" in selected else None
    if "analysis" in selected:
        # With no dependency it runs in parallel with the retrieval branch.
        deps = [retrieval_leaf] if retrieval_leaf and decision.analysis_uses_retrieved_information else []
        steps.append(PlanStep(node_id=node_id("analysis"), agent_id="analysis", depends_on=deps))

    # Writing waits for every branch that nothing else already waits for.
    waited = {d for s in steps for d in s.depends_on}
    required, optional = [s.node_id for s in steps if s.node_id not in waited], []
    # If analysis fails but research succeeded, there is still real evidence to write from.
    if "analysis" in selected and "research" in selected:
        required = [n for n in required if n != node_id("analysis")]
        optional = [node_id("analysis")]
        if node_id("research") not in required:
            required.append(node_id("research"))
    steps.append(PlanStep(node_id=node_id("writing"), agent_id="writing", depends_on=required, optional_depends_on=optional))
    if "quality" in selected:
        steps.append(PlanStep(node_id=node_id("quality"), agent_id="quality", depends_on=[node_id("writing")]))
    return steps
