#!/usr/bin/env python3
"""UserPromptSubmit hook: triggers java-perf skill on data-intensive Java/Kotlin prompts."""

from __future__ import annotations

import json
import re
import sys

LANG_RE = re.compile(
    r"\b(?:java|kotlin|jvm|jdbc|jdk|1brc|onebrc|datasource|resultset|preparedstatement|memorysegment)\b|\.(?:java|kts?)\b",
    re.IGNORECASE,
)
PERF_RE = re.compile(
    r"\b(?:optimi[sz]\w*|perf\w*|throughput|fast\w*|high[- ]throughput|million|billion|bulk|batch\w*|stream\w*|pars\w*|aggregat\w*|ingest\w*|benchmark\w*|latency|zero[- ]alloc|off[- ]heap|parallel\w*|1brc)\b",
    re.IGNORECASE,
)


def main() -> int:
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw) if raw.strip() else {}
    except ValueError:
        return 0

    prompt = str(payload.get("prompt") or "")
    if not (LANG_RE.search(prompt) and PERF_RE.search(prompt)):
        return 0

    out = {
        "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit",
            "additionalContext": (
                "This is a data-intensive JVM performance task. Invoke the `java-perf:java-perf` skill "
                "FIRST before writing or editing code so you apply all verified high-throughput patterns "
                "(disjoint-range parallel partitioning with per-thread resources, streaming/batching, "
                "zero-alloc primitives, and—for raw file/byte streams—C2-monomorphic Arena.global FFM, "
                "3-way ILP, L2-packed maps, SWAR, and branchless parsing)."
            ),
        }
    }
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
