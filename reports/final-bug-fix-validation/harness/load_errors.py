"""Repeats the heaviest load case (history on disk, 20 concurrent) and records why any run did not complete.
Reuses the audit's load harness. Usage: python load_errors.py <output.json> [rounds]"""
import asyncio
import collections
import json
import os
import sys
import tempfile
import traceback
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[2] / "comprehensive-validation" / "harness" / "live_server_tests.py"
module = {"__file__": str(HARNESS), "__name__": "load"}
exec(compile(HARNESS.read_text(encoding="utf-8").replace("asyncio.run(main())", ""), str(HARNESS), "exec"), module)


async def main():
    rounds = int(sys.argv[2]) if len(sys.argv) > 2 else 3
    server = module["Server"](tempfile.mkdtemp(prefix="avx_load_"))
    results = []
    try:
        async with module["httpx"].AsyncClient(base_url=module["BASE"], timeout=60) as client:
            gate = asyncio.Semaphore(20)

            async def one():
                async with gate:
                    try:
                        run = await module["one_run"](client)
                        return "completed" if run["ok"] and run["complete"] else f"ok={run['ok']} complete={run['complete']}"
                    except Exception as exc:
                        where = traceback.extract_tb(exc.__traceback__)[-1]
                        return f"{type(exc).__name__} at {Path(where.filename).name}:{where.lineno}"

            for _ in range(rounds):
                results += await asyncio.gather(*(one() for _ in range(100)))
    finally:
        server.kill()
    summary = {"runs": len(results), "outcomes": collections.Counter(results)}
    Path(sys.argv[1]).write_text(json.dumps(summary, indent=1), encoding="utf-8")
    print(summary)


asyncio.run(main())
