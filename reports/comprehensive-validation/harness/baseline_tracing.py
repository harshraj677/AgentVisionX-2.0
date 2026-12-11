"""Baseline: the application's execution recorder against the OpenTelemetry SDK and against no tracing, on one identical
synthetic workflow (same stages, two log lines and a token record each), same machine, same process.
Usage: python baseline_tracing.py <folder holding opentelemetry-sdk installed with pip --target>"""
import json
import platform
import statistics
import sys
import tempfile
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[3] / "backend"
sys.path.insert(0, str(BACKEND))
sys.path.append(sys.argv[1])

from opentelemetry.sdk.trace import TracerProvider  # noqa: E402
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor, SpanExporter, SpanExportResult  # noqa: E402
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter  # noqa: E402

from app.executions.trace import ExecutionRecorder, NullTrace  # noqa: E402
from app.history.store import HistoryStore  # noqa: E402
from app.schemas.chat import Usage  # noqa: E402

RUNS = 200
NODES = [n.id for n in ExecutionRecorder("chat").state.nodes]
USAGE = Usage(input_tokens=100, output_tokens=40, total_tokens=140, source="provider")


def drive_recorder(recorder):
    recorder.start()
    recorder.approve_query("synthetic question")
    for node in NODES:
        with recorder.stage(node) as run:
            recorder.log("INFO", "step one", node)
            recorder.log("INFO", "step two", node)
            run.usage = USAGE
    recorder.complete({"answer": "synthetic"})


def drive_none(_):
    trace = NullTrace()
    for node in NODES:
        with trace.stage(node) as run:
            trace.log("INFO", "step one", node)
            trace.log("INFO", "step two", node)
            run.usage = USAGE


def drive_otel(tracer):
    with tracer.start_as_current_span("execution"):
        for node in NODES:
            with tracer.start_as_current_span(node) as span:
                span.add_event("step one")
                span.add_event("step two")
                span.set_attribute("gen_ai.usage.input_tokens", 100)
                span.set_attribute("gen_ai.usage.output_tokens", 40)


def timed(fn, make):
    for i in range(20):
        fn(make(i - 20))  # warm-up
    samples = []
    for i in range(RUNS):
        argument = make(i)
        started = time.perf_counter()
        fn(argument)
        samples.append((time.perf_counter() - started) * 1000)
    ordered = sorted(samples)
    return {"median_ms": round(statistics.median(samples), 3), "mean_ms": round(statistics.mean(samples), 3),
            "p95_ms": round(ordered[int(0.95 * RUNS) - 1], 3)}


def history_recorder(shipped_before_fix: bool):
    store = HistoryStore(str(Path(tempfile.mkdtemp(prefix="avx_base_")) / "h.db"))
    db = store._connect()
    if shipped_before_fix:
        db.execute("PRAGMA journal_mode=DELETE")
        db.execute("PRAGMA synchronous=FULL")

    def make(i):
        holder = {}
        recorder = ExecutionRecorder("chat", publish=lambda e: store.record(e, holder["r"].snapshot))
        holder["r"] = recorder
        store.start(recorder.execution_id, None, "chat", "api", {})
        return recorder

    return make


def tracer_with(processor):
    provider = TracerProvider()
    provider.add_span_processor(processor)
    return provider.get_tracer("audit")


events: list = []
memory = InMemorySpanExporter()
simple = tracer_with(SimpleSpanProcessor(memory))
batch_memory = InMemorySpanExporter()
batch = tracer_with(BatchSpanProcessor(batch_memory))

results = {
    "no_tracing": timed(drive_none, lambda i: None),
    "recorder_in_memory": timed(drive_recorder, lambda i: ExecutionRecorder("chat", publish=events.append)),
    "recorder_plus_history_after_fix": timed(drive_recorder, history_recorder(False)),
    "recorder_plus_history_before_fix": timed(drive_recorder, history_recorder(True)),
    "opentelemetry_simple_processor_in_memory": timed(drive_otel, lambda i: simple),
    "opentelemetry_batch_processor_in_memory": timed(drive_otel, lambda i: batch),
}


# ---- capability probes ----
class Collect(SpanExporter):
    def __init__(self):
        self.count = 0

    def export(self, spans):
        time.sleep(0.005)  # a slow collector
        self.count += len(spans)
        return SpanExportResult.SUCCESS


slow = Collect()
processor = BatchSpanProcessor(slow)
burst = tracer_with(processor)
for _ in range(2000):
    drive_otel(burst)
processor.force_flush(120_000)
live = InMemorySpanExporter()
open_tracer = tracer_with(SimpleSpanProcessor(live))
with open_tracer.start_as_current_span("running"):
    seen_while_running = len(live.get_finished_spans())
one = []
drive_recorder(ExecutionRecorder("chat", publish=one.append))

report = {
    "date": time.strftime("%Y-%m-%d"), "runs_per_variant": RUNS, "stages_per_run": len(NODES),
    "environment": {"python": platform.python_version(), "os": platform.platform(),
                    "opentelemetry_sdk": __import__("opentelemetry.sdk.version", fromlist=["x"]).__version__},
    "per_run": results,
    "recorder_events_per_run": len(one),
    "recorder_sequence_contiguous": [e.seq for e in one] == list(range(1, len(one) + 1)),
    "otel_spans_per_run": len(NODES) + 1,
    "otel_burst_default_batch_processor_slow_exporter": {"spans_created": 2000 * (len(NODES) + 1), "spans_exported": slow.count},
    "otel_spans_visible_while_span_open": seen_while_running,
}
(Path(__file__).resolve().parents[1] / "evidence" / "baseline_tracing.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
print(json.dumps(report, indent=1))
