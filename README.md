# Data-Intensive Java (`java-perf@1.4.1`)

Dual-platform **Claude Code** and **Antigravity (`agy`)** plugin with low-level performance optimization skills for data-intensive Java and Kotlin workloads (file parsing, database/JDBC bulk reads & writes, ETL pipelines, streaming analytics, and [1BRC](https://github.com/gunnarmorling/1brc)-class aggregations).

## Installation

### Claude Code

Inside a Claude Code session:
```text
/plugin marketplace add ViacheslavP/data-intensive-java
/plugin install java-perf@data-intensive-java
```

Or from the terminal CLI:
```bash
claude plugin install java-perf --marketplace ViacheslavP/data-intensive-java
```

Or load directly from a local clone for a single session:
```bash
git clone https://github.com/ViacheslavP/data-intensive-java.git
claude --plugin-dir ./data-intensive-java/plugin
```

> **How it activates in Claude Code**: A scoped `UserPromptSubmit` hook (`plugin/hooks/hooks.json`) detects data-intensive Java/Kotlin performance prompts (zero output on unrelated prompts) and directs Claude to load `plugin/skills/java-perf/SKILL.md`. All 8 slash commands are also available explicitly.

### Antigravity (`agy`)

Install globally from a local clone:
```bash
git clone https://github.com/ViacheslavP/data-intensive-java.git
agy plugin install ./data-intensive-java/plugin
```

Or mount per-project (auto-discovered inside any workspace):
```bash
mkdir -p .agents/plugins
cp -r ./data-intensive-java/plugin .agents/plugins/java-perf
```

Or import directly if you already installed it in Claude Code:
```bash
agy plugin import claude
```

> **How it activates in Antigravity**: Uses `.antigravity-plugin/plugin.json`, `plugin/rules/AGENTS.md`, and `plugin/skills/java-perf/SKILL.md`.

### Other Models / Custom Harnesses (DeepSeek, OpenAI, etc.)

Include [`plugin/skills/java-perf/SKILL.md`](plugin/skills/java-perf/SKILL.md) in your system prompt or workspace instructions (`AGENTS.md` / `GEMINI.md` / `CLAUDE.md`).

### Verify Installation / Manifests

```bash
claude plugin validate ./plugin
claude plugin validate ./.claude-plugin/marketplace.json
agy plugin validate ./plugin
```

## What's Included

### Auto-Triggered Playbook (`plugin/skills/java-perf/SKILL.md`)

- **Universal data-intensive transfer rules** (for files, JDBC/SQL bulk I/O, ETL, and streams): streaming/batching instead of full buffering or row-by-row round-trips, disjoint-range parallel partitioning with per-thread resource isolation (zero `ConcurrentHashMap` in hot loops), zero-allocation primitive hot paths, and a domain-fit guardrail preventing file-only tricks from leaking into JDBC/network APIs.
- **Raw file & byte-stream architecture (JDK 21–25)**: finalized FFM `FileChannel.map` (`long` >2 GB, `Arena.global()`), C2 monomorphism (separate `processTailScalar` so `MappedMemorySegmentImpl` never mixes with `HeapMemorySegmentImpl`), 3-way multi-cursor ILP, cache-line packed L2-resident dense open-addressing maps, unrolled 1-word/2-word SWAR & 256-bit `ByteVector` SIMD, branchless fixed-point parsing with safe EOF tail & exact rounding, Kotlin parity, and JFR verification.

### Slash Commands (`plugin/commands/*.md`)

| Command | Technique |
|---------|-----------|
| `/optimize` | Analyze code and recommend impact-ranked optimizations |
| `/memory-mapped-io` | Zero-copy FFM `FileChannel.map` (`Arena.global()` / `Arena.ofShared()`, >2 GB) |
| `/parallel` | Thread-per-core parallelism, exact line alignment, work-stealing, 3-way ILP |
| `/branchless-parse` | Branchless fixed-point parsing with safe EOF scalar tail & rounding |
| `/custom-hashmap` | L2-resident dense open-addressing map (O(1) FxHash, >=3x sizing) |
| `/byte-scan` | Unrolled SWAR (8B/op) or 256-bit Vector API SIMD combined scan+compare |
| `/off-heap` | Foreign Memory API & zero-GC primitive hot-loop patterns |
| `/benchmark` | JMH, `kotlinx-benchmark`, `hyperfine`, `perf stat`, and JFR profiling |

Pass a file path as argument: `/optimize src/main/java/com/example/Processor.java`

## Requirements

- **JDK 22–25** (recommended — FFM finalized, no `--enable-preview` needed; `--add-modules jdk.incubator.vector` if using Vector API) or **JDK 21** (`--enable-preview` for FFM).
- **Python 3** (standard library only, used by Claude Code's `UserPromptSubmit` hook).

## Disclaimer

This skillset was developed and iteratively improved with LLM evaluations (Claude & Antigravity) against 1BRC (`100M` rows, JFR) and unhinted MySQL JDBC bulk read/write benchmarks. Always verify critical optimizations and benchmark on your own workload before deploying to production.

## Attribution

Techniques derived from the [1BRC project](https://github.com/gunnarmorling/1brc) by Gunnar Morling and contributors (Apache 2.0).
