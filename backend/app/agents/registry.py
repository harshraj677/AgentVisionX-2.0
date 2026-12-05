"""The fixed agent registry. Five agents, defined here and nowhere else; nothing can register more at run time."""
from dataclasses import dataclass
from types import MappingProxyType

from app.agents.contracts import AgentId


@dataclass(frozen=True)
class AgentSpec:
    id: AgentId
    name: str
    purpose: str
    description: str


_SPECS = (
    AgentSpec("search", "Search Agent", "Searches the web and returns validated, de-duplicated sources.",
              "Used when current or source-backed information is needed. Web addresses are validated; page text is treated as untrusted."),
    AgentSpec("research", "Research Agent", "Analyses the retrieved sources into cited findings, conflicts and gaps.",
              "Runs after Search. Every finding points to numbered sources, and conflicting or missing evidence is listed."),
    AgentSpec("analysis", "Analysis Agent", "Analyses requirements, compares alternatives and reasons about them.",
              "Used for explanations, comparisons and recommendations. Can run alongside the web search when it does not need it."),
    AgentSpec("writing", "Writing Agent", "Writes the response from the query and upstream results.",
              "Runs on every request and follows the format you asked for, keeping citations."),
    AgentSpec("quality", "Quality Agent", "Reviews the draft for relevance, support, citations and gaps.",
              "Runs on every request. A rejected draft is rewritten a limited number of times."),
)

AGENTS: MappingProxyType[str, AgentSpec] = MappingProxyType({s.id: s for s in _SPECS})
