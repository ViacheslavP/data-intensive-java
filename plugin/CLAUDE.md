# Data-Intensive Java — Performance Plugin (`java-perf@1.4.1`)

Low-level performance optimization skills for data-intensive Java and Kotlin applications, extracted from the [One Billion Row Challenge](https://github.com/gunnarmorling/1brc) and generalized for CSV, log, binary-protocol, and streaming aggregation pipelines.

All commands auto-detect the language from the file extension (`.java` or `.kt`/`.kts`) and emit code in the same language.

## Auto-Triggered Skill

Claude Code loads `skills/java-perf/SKILL.md` automatically on data-intensive JVM tasks. Always compose the techniques end-to-end (mmap + thread-per-core with 2-way ILP + Vector API/SWAR + branchless parsing + flat open-addressing map + zero-alloc hot loop) and protect EOF tails (`<8B`/`<32B`).

## Slash Commands

| Command | Technique |
|---------|-----------|
| `/optimize` | Analyze code and recommend impact-ranked optimizations |
| `/memory-mapped-io` | Replace BufferedReader/Files.lines with FFM `FileChannel.map` (`Arena.global()` / `Arena.ofShared()`) |
| `/parallel` | Thread-per-core parallelism, safe line alignment, work-stealing, and 2-way multi-cursor ILP |
| `/branchless-parse` | Branchless fixed-point bit manipulation with safe EOF scalar tail & exact rounding |
| `/custom-hashmap` | Flat open-addressing custom map (zero pointer chasing, O(1) FxHash, >=3x sizing) |
| `/byte-scan` | Bulk byte scanning — 256-bit Vector API combined scan+compare (JDK 21–25) or SWAR (8B/op) |
| `/off-heap` | Off-heap / primitive-only hot loops to eliminate GC pressure |
| `/benchmark` | JMH, `kotlinx-benchmark`, `hyperfine`, `perf stat`, and JFR profiling |

## Requirements & JDK 21–25 Notes

- **JDK 22–25**: Foreign Function & Memory API (`java.lang.foreign.*`) is **finalized in JDK 22** — do **not** use `--enable-preview` on JDK 22–25 (combining `--release 21 --enable-preview` fails on JDK 25). Pass `--enable-native-access=ALL-UNNAMED` when needed.
- **JDK 21**: Requires `--enable-preview` for FFM.
- **Vector API (`jdk.incubator.vector.*`)**: Requires `--add-modules jdk.incubator.vector` on JDK 21–25.
- **Maven 3.8+** (or isolated `javac --release 25 --add-modules jdk.incubator.vector` for single-file benchmarks).

## Reference Examples

Each technique has a runnable example in `src/main/java/com/example/` (`T01`–`T08`) and documentation in `docs/`.
