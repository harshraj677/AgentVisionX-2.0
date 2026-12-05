"""Static contract checks between the backend's generated OpenAPI schema and the mobile app's TypeScript types/limits.

Offline and deterministic: the OpenAPI document is built from the app object (no server, database or network) and the
mobile sources are read as text. This catches drift in field names, enum values, request limits and the error codes
the app shows to users. It does not run the mobile app."""
import re
from pathlib import Path

import pytest

from app.main import create_app
from tests.helpers import make_settings

MOBILE = Path(__file__).resolve().parents[2] / "mobile"
BACKEND_APP = Path(__file__).resolve().parents[1] / "app"
pytestmark = pytest.mark.skipif(not MOBILE.exists(), reason="mobile/ is not next to backend/")


@pytest.fixture(scope="module")
def schemas():
    return create_app(make_settings()).openapi()["components"]["schemas"]


def ts_interfaces(*files: str) -> dict[str, dict[str, tuple[bool, str]]]:
    """name -> {field: (optional, type text of its first line)} for the TOP-LEVEL fields of each exported interface."""
    out: dict[str, dict[str, tuple[bool, str]]] = {}
    for rel in files:
        current, depth = None, 0
        for line in (MOBILE / rel).read_text(encoding="utf-8").splitlines():
            start = re.match(r"export interface (\w+)", line)
            if start and current is None:
                current, depth = start.group(1), 0
                out[current] = {}
            if current is None:
                continue
            if depth == 1:
                m = re.match(r"\s*(\w+)(\?)?:\s*(.*)$", line)
                if m:
                    out[current][m.group(1)] = (bool(m.group(2)), m.group(3))
            depth += line.count("{") - line.count("}")
            if depth <= 0 and not line.lstrip().startswith("//"):
                current = None
    return out


def literals(type_text: str) -> set[str]:
    return set(re.findall(r"'([^']+)'", type_text))


def enum_of(prop: dict, schemas: dict) -> set[str] | None:
    if "enum" in prop:
        return set(prop["enum"])
    for key in ("anyOf", "oneOf", "allOf"):
        for part in prop.get(key, []):
            if "$ref" in part:
                part = schemas[part["$ref"].rsplit("/", 1)[-1]]
            found = enum_of(part, schemas)
            if found:
                return found
    return None


TYPES = ts_interfaces("types/chat.ts", "types/documents.ts", "types/research.ts", "types/execution.ts", "types/agents.ts",
                      "types/usage.ts")

# mobile interface -> backend schema(s). Metadata is one mobile type for chat/documents/research answers.
RESPONSES = {
    "TokenTotals": ["TokenTotals"],
    "ExecutionCounts": ["ExecutionCounts"],
    "ModelUsage": ["ModelUsage"],
    "ProviderQuota": ["ProviderQuota"],
    "UsageSummary": ["UsageSummary"],
    "AgentUsage": ["AgentUsage"],
    "AgentUsageList": ["AgentUsageList"],
    "UsageBucket": ["UsageBucket"],
    "UsageHistory": ["UsageHistory"],
    "UsageExecution": ["UsageExecution"],
    "UsageExecutions": ["UsageExecutions"],
    "AgentInfo": ["AgentInfo"],
    "AgentRegistryOut": ["AgentRegistryOut"],
    "DocumentInfo": ["DocumentOut"],
    "DocumentPassage": ["DocumentCitation"],
    "AskDocumentsResponse": ["AskResponse"],
    "ReadyResponse": ["ReadyResponse"],
    "ChatResponse": ["ChatResponse"],
    "ResearchResponse": ["ResearchResponse"],
    "ResearchSource": ["ResearchSource"],
    "ResponseMetadata": ["ChatMetadata", "AskMetadata", "ResearchMetadata"],
    "HealthResponse": ["HealthResponse"],
    "ExecutionSnapshot": ["ExecutionSnapshot"],
    "ExecutionList": ["ExecutionList"],
    "ExecutionSummary": ["ExecutionSummary"],
    "ExecutionNode": ["ExecutionNode"],
    "ExecutionEdge": ["ExecutionEdge"],
    "ExecutionLog": ["ExecutionLog"],
    "ExecutionError": ["ExecutionError"],
    "UnavailableStage": ["UnavailableStage"],
}
REQUESTS = {"AskDocumentsRequest": "AskRequest", "ResearchRequest": "ResearchRequest", "AgentsRequest": "AgentsRequest"}


def test_the_typescript_parser_found_the_types_it_is_supposed_to_check():
    """Guards against the checks below passing vacuously because an interface was renamed or the parser broke."""
    for name in [*RESPONSES, *REQUESTS]:
        assert TYPES.get(name), f"interface {name} was not found in mobile/types"
    assert {"id", "status", "privacy", "chunk_count"} <= set(TYPES["DocumentInfo"])
    assert {"answer", "evidence_status", "passages"} <= set(TYPES["AskDocumentsResponse"])


@pytest.mark.parametrize("ts_name,backend_names", RESPONSES.items())
def test_every_field_the_app_reads_exists_in_the_backend_response(schemas, ts_name, backend_names):
    backend_fields = set().union(*(schemas[n]["properties"].keys() for n in backend_names))
    phantom = set(TYPES[ts_name]) - backend_fields
    assert not phantom, f"{ts_name} declares fields the backend never sends: {sorted(phantom)}"


@pytest.mark.parametrize("ts_name,backend_names", RESPONSES.items())
def test_enum_values_agree_between_app_and_backend(schemas, ts_name, backend_names):
    for field, (_, type_text) in TYPES[ts_name].items():
        ts_values = literals(type_text)
        if not ts_values or "|" not in type_text:
            continue
        for n in backend_names:
            prop = schemas[n]["properties"].get(field)
            backend_values = enum_of(prop, schemas) if prop else None
            if backend_values:
                assert ts_values == backend_values, f"{ts_name}.{field}: app {sorted(ts_values)} vs backend {sorted(backend_values)}"


def test_nested_document_privacy_and_retrieval_fields_agree(schemas):
    # DocumentInfo.privacy is an inline object in TypeScript; compare its keys with the backend model.
    text = (MOBILE / "types/documents.ts").read_text(encoding="utf-8")
    block = re.search(r"privacy: \{(.*?)\n  \};", text, re.S).group(1)
    ts_keys = set(re.findall(r"^\s*(\w+):", block, re.M))
    assert ts_keys == set(schemas["DocumentPrivacy"]["properties"])
    retrieval = re.search(r"retrieval\?: \{(.*?)\n  \};", (MOBILE / "types/chat.ts").read_text(encoding="utf-8"), re.S).group(1)
    assert set(re.findall(r"^\s*(\w+):", retrieval, re.M)) == set(schemas["RetrievalInfo"]["properties"])


@pytest.mark.parametrize("ts_name,backend_name", REQUESTS.items())
def test_requests_only_send_known_fields_and_include_every_required_one(schemas, ts_name, backend_name):
    backend = schemas[backend_name]
    unknown = set(TYPES[ts_name]) - set(backend["properties"])
    assert not unknown, f"{ts_name} sends fields the backend does not define: {sorted(unknown)}"
    missing = set(backend.get("required", [])) - set(TYPES[ts_name])
    assert not missing, f"{ts_name} cannot express required backend fields: {sorted(missing)}"


def test_the_recorded_graphs_the_app_is_tested_with_still_match_the_backend():
    """mobile/tests/fixtures are recordings of real backend traffic; this fails if the pipeline or model has since changed."""
    import json

    from app.executions.workflows import WORKFLOWS
    from app.schemas.execution import ExecutionEvent, ExecutionSnapshot

    for name in ("success", "failure"):
        data = json.loads((MOBILE / f"tests/fixtures/execution-{name}.json").read_text(encoding="utf-8"))
        final = ExecutionSnapshot.model_validate(data["final"])
        assert set(data["final"]) == set(ExecutionSnapshot.model_fields)
        assert [(n.id, n.name, n.description) for n in final.nodes] == [
            (n.id, n.name, n.description) for n in WORKFLOWS["chat"].nodes]
        events = [ExecutionEvent.model_validate(m["event"]) for m in data["messages"] if m["type"] == "event"]
        assert events and events[-1].seq == final.last_seq


def test_the_app_never_sends_more_documents_than_the_backend_accepts(schemas):
    backend_max = schemas["AskRequest"]["properties"]["document_ids"]["maxItems"]
    source = (MOBILE / "services/documentStatus.ts").read_text(encoding="utf-8")
    m = re.search(r"export const MAX_ASK_DOCUMENTS = (\d+);", source)
    assert m, "the app must cap the documents it asks about (MAX_ASK_DOCUMENTS in services/documentStatus.ts)"
    assert int(m.group(1)) <= backend_max


def test_the_ready_states_the_app_understands_are_exactly_the_ones_the_backend_can_report(schemas):
    app_states = literals(re.search(r"export type DatabaseState = ([^;]+);", (MOBILE / "types/chat.ts").read_text(encoding="utf-8")).group(1))
    assert app_states == set(schemas["ReadyResponse"]["properties"]["database"]["enum"])
    validator = (MOBILE / "services/validate.ts").read_text(encoding="utf-8")
    assert literals(re.search(r"DATABASE_STATES = \[([^\]]+)\]", validator).group(1)) == app_states


def test_every_failure_code_stored_on_a_document_has_a_readable_message_in_the_app():
    """The document card shows documentErrorMessage(error_code) with no fallback, so an unmapped code would read
    'Something went wrong.' with no hint. These are exactly the codes the backend can store in `error_code`."""
    service = (BACKEND_APP / "services/document_service.py").read_text(encoding="utf-8")
    embeddings = (BACKEND_APP / "documents/embeddings.py").read_text(encoding="utf-8")
    stored = set(re.findall(r'_fail\(owner, doc, "(\w+)"\)', service))
    stored |= set(re.findall(r'EmbeddingError\(\d+,\s*"(\w+)"', embeddings))
    stored.discard("embedding_not_configured")  # raised before a document is stored, never saved as an error_code
    stored.add("documents_database_unavailable")  # written by the chunk-write recovery path
    stored.add("indexing_interrupted")
    messages = set(re.findall(r"^\s{2}(\w+):", (MOBILE / "constants/documents.ts").read_text(encoding="utf-8").split("MESSAGES")[1].split("};")[0], re.M))
    unmapped = stored - messages
    assert not unmapped, f"error codes shown to users without a readable message: {sorted(unmapped)}"
