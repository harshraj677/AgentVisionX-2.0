"""Graph structure of each REAL pipeline. A node exists only where the services run a distinct operation; the order is
the order ChatService.chat / ResearchService.research execute them. Change these together with the services."""
from dataclasses import dataclass

from app.schemas.execution import NodeType, UnavailableStage, WorkflowName


@dataclass(frozen=True)
class NodeSpec:
    id: str
    name: str
    type: NodeType
    description: str


@dataclass(frozen=True)
class WorkflowSpec:
    nodes: tuple[NodeSpec, ...]  # executed sequentially, so edges connect neighbours
    unavailable: tuple[UnavailableStage, ...] = ()


_REASONING = UnavailableStage(
    name="Reasoning",
    reason="There is no separate reasoning operation. Any model reasoning happens inside the single provider call "
    "(Response Generation) and cannot be observed.",
)

WORKFLOWS: dict[WorkflowName, WorkflowSpec] = {
    "chat": WorkflowSpec(
        nodes=(
            NodeSpec("query_input", "Query Input", "input", "Validates the request and its conversation limits."),
            NodeSpec("input_privacy", "Input Privacy Check", "privacy",
                     "Scans user messages and earlier assistant replies locally before anything leaves the backend."),
            NodeSpec("context_analysis", "Context Analysis", "routing",
                     "Classifies the task locally and plans which configured model should answer."),
            NodeSpec("response_generation", "Response Generation", "generation",
                     "Calls the planned AI model, with a bounded fallback if it fails."),
            NodeSpec("response_check", "Response Safety Check", "validation",
                     "Scans the reply locally and applies the response privacy policy. It does not judge answer quality."),
        ),
        unavailable=(
            UnavailableStage(name="Retrieval", reason="Chat sends no retrieved data to the model. The Research workflow has a real retrieval step."),
            _REASONING,
        ),
    ),
    "research": WorkflowSpec(
        nodes=(
            NodeSpec("query_input", "Query Input", "input", "Validates the research question."),
            NodeSpec("input_privacy", "Input Privacy Check", "privacy",
                     "Scans the question locally before anything leaves the backend."),
            NodeSpec("context_analysis", "Route Planning", "routing",
                     "Checks research configuration and plans which configured model should answer."),
            NodeSpec("retrieval", "Retrieval", "retrieval",
                     "Runs one web search, then validates, de-duplicates and bounds the sources."),
            NodeSpec("response_generation", "Response Generation", "generation",
                     "Calls the planned AI model to write an answer from the sources, with a bounded fallback."),
            NodeSpec("response_check", "Response Safety Check", "validation",
                     "Scans the answer and the displayed source text under the response privacy policy."),
            NodeSpec("citation_check", "Citation Check", "validation",
                     "Removes citations and links that do not match a returned source. It does not verify claims."),
        ),
        unavailable=(_REASONING,),
    ),
    # Multi-agent: only these three stages are fixed. Agent nodes and the final step are added once routing decides.
    "agents": WorkflowSpec(
        nodes=(
            NodeSpec("query_input", "Query Input", "input", "Validates the request."),
            NodeSpec("input_privacy", "Input Privacy Check", "privacy",
                     "Scans the query locally before anything leaves the backend."),
            NodeSpec("agent_routing", "Query Routing", "routing",
                     "Decides which specialist agents this query needs and how they depend on each other."),
        ),
    ),
}
