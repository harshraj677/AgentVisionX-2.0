"""A REAL uvicorn server running the real application with a STAND-IN model, search and embedder (no network, no keys, no
cost). Used for network, restart, load and browser tests. All data goes to the folder given; nothing else is touched.
Usage: python serve_fake.py <data_dir> [--port 8000] [--delay-ms 0] [--no-history]"""
import argparse
import asyncio
import os
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[3] / "backend"
sys.path.insert(0, str(BACKEND))

parser = argparse.ArgumentParser()
parser.add_argument("data_dir")
parser.add_argument("--port", type=int, default=8000)
parser.add_argument("--delay-ms", type=int, default=0)
parser.add_argument("--no-history", action="store_true")
args = parser.parse_args()
data = Path(args.data_dir)
data.mkdir(parents=True, exist_ok=True)
os.environ["USAGE_DB_PATH"] = str(data / "usage.db")
os.environ["HISTORY_DB_PATH"] = str(data / "history.db")

import uvicorn  # noqa: E402

from app.core.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402
from app.providers.base import ProviderResult  # noqa: E402
from app.schemas.chat import Usage  # noqa: E402
from tests.agent_fakes import ROLE_BY_SYSTEM, AgentProvider, routing  # noqa: E402
from tests.doc_fakes import FakeEmbedder, InMemoryDocumentStore  # noqa: E402
from tests.research_fakes import FakeSearch  # noqa: E402


class StandIn(AgentProvider):
    async def generate(self, messages, model, system=None, max_tokens=None):
        # Runs with documents add rules after the agent's own system prompt, so match on the start.
        system = next((known for known in ROLE_BY_SYSTEM if system and system.startswith(known)), system)
        if system not in ROLE_BY_SYSTEM:  # plain chat
            await asyncio.sleep(args.delay_ms / 1000)
            return ProviderResult(text="This is the stand-in model answering from the audit server [D1].", model=model,
                                  usage=Usage(input_tokens=12, output_tokens=9, total_tokens=21, source="provider"))
        result = await super().generate(messages, model, system)
        self.calls.clear()
        self.spans.clear()
        return result


provider = StandIn(router=routing(search=True, research=True, analysis=True),
                   writing="## Stand-in answer\n\nThe audit server wrote this from two sources [1][2].")
provider.delay = {role: args.delay_ms / 1000 for role in ROLE_BY_SYSTEM.values()}
settings = Settings(_env_file=None, gemini_api_key=None, openai_api_key=None, xai_api_key=None, deepseek_api_key=None,
                    anthropic_api_key=None, database_url=None, rate_limit_enabled=False, log_level="WARNING",
                    provider_config_path=str(data / "providers.json"), usage_db_path=str(data / "usage.db"),
                    history_db_path=str(data / "history.db"), history_enabled=not args.no_history,
                    execution_max_active=200, rag_min_similarity=0.0)
app = create_app(settings)
app.state.registry._providers["gemini"] = provider
app.state.orchestrator.search = FakeSearch()
app.state.documents.store = InMemoryDocumentStore()
app.state.documents.embedder = FakeEmbedder()
uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")
