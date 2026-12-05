"""A scripted model for multi-agent tests: it answers according to which agent's system prompt it receives. Test only."""
import asyncio
import json
import threading
import time

from app.agents.router import ROUTER_SYSTEM
from app.agents.specialists import ANALYSIS_SYSTEM, QUALITY_SYSTEM, RESEARCH_SYSTEM, WRITING_SYSTEM
from app.providers.base import LLMProvider, ProviderResult
from app.services.evaluation_service import JUDGE_SYSTEM
from app.schemas.chat import Usage

ROLE_BY_SYSTEM = {ROUTER_SYSTEM: "router", RESEARCH_SYSTEM: "research", ANALYSIS_SYSTEM: "analysis",
                  WRITING_SYSTEM: "writing", QUALITY_SYSTEM: "quality",
                  JUDGE_SYSTEM: "judge"}


def routing(search=False, research=False, analysis=False, uses_retrieved=True) -> str:
    return json.dumps({"needs_web_search": search, "needs_deep_research": research, "needs_analysis": analysis,
                       "analysis_uses_retrieved_information": uses_retrieved,
                       "search_query": "test query" if search else None, "reasoning": "Scripted decision."})


def verdict(approved=True, **extra) -> str:
    return json.dumps({"approved": approved, "addresses_request": approved, "unsupported_claims": [], "citation_issues": [],
                       "missing_information": [], "corrections": [] if approved else ["Say more."],
                       "summary": "Fine." if approved else "Too thin.", **extra})


DEFAULTS = {
    "router": routing(analysis=True),
    "research": json.dumps({"summary": "RESEARCH-SUMMARY", "findings": [{"statement": "RESEARCH-FINDING", "source_ids": [1, 9]}],
                            "conflicts": [], "gaps": []}),
    "analysis": json.dumps({"summary": "ANALYSIS-SUMMARY", "requirements": [], "points": ["ANALYSIS-POINT"],
                            "recommendation": None, "limitations": []}),
    "writing": "FINAL-DRAFT [1]",
    "quality": verdict(),
    "judge": json.dumps({"relevance": 4, "factual_consistency": None, "completeness": 3, "citation_quality": None,
                        "rationale": "Scripted."}),
}


class AgentProvider(LLMProvider):
    """`script[role]` is a list consumed in order (the last item repeats). Items: str, Exception, or an
    asyncio-friendly gate: ("wait", threading.Event, text)."""

    name = "gemini"

    def __init__(self, usage: bool = True, **script):
        self.script = {role: list(v) if isinstance(v, list) else [v] for role, v in script.items()}
        self.usage = usage
        self.calls: list[tuple[str, str]] = []  # (role, prompt)
        self.spans: list[tuple[str, float, float]] = []
        self.delay: dict[str, float] = {}
        self.entered: dict[str, threading.Event] = {r: threading.Event() for r in DEFAULTS}

    def is_configured(self) -> bool:
        return True

    def list_models(self) -> list[str]:
        return ["test-model"]

    def default_model(self) -> str | None:
        return "test-model"

    def roles(self) -> list[str]:
        return [r for r, _ in self.calls]

    def prompt(self, role: str, index: int = 0) -> str:
        return [p for r, p in self.calls if r == role][index]

    async def generate(self, messages, model, system=None):
        role = ROLE_BY_SYSTEM[system]
        start = time.perf_counter()
        self.calls.append((role, messages[-1].content))
        self.entered[role].set()
        queue = self.script.get(role)
        item = (queue.pop(0) if len(queue) > 1 else queue[0]) if queue else DEFAULTS[role]
        await asyncio.sleep(self.delay.get(role, 0))
        if isinstance(item, tuple):
            _, gate, item = item
            while not gate.is_set():
                await asyncio.sleep(0.005)
        self.spans.append((role, start, time.perf_counter()))
        if isinstance(item, Exception):
            raise item
        usage = Usage(input_tokens=10, output_tokens=5, total_tokens=15, source="provider") if self.usage else Usage()
        return ProviderResult(text=item, model=model, usage=usage)
