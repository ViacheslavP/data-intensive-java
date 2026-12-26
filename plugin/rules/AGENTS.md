---
description: Data-intensive Java and Kotlin performance rules — activates java-perf skill on throughput-critical JVM tasks.
---

# Data-Intensive Java & Kotlin Performance Rules (`java-perf`)

Whenever the user asks to write or optimize high-throughput Java (`.java`) or Kotlin (`.kt`/`.kts`) code — including file parsing, CSV/log processing, database/JDBC bulk reads & writes, ETL pipelines, streaming analytics, or 1BRC-class aggregations — **ALWAYS read and apply the `java-perf` skill (`skills/java-perf/SKILL.md`) BEFORE writing code**.

Apply these four universal rules on every data-intensive JVM workload (and never apply file-only FFM/SWAR tricks to JDBC/network APIs):
1. **Stream or Batch**: Never buffer full datasets into `List<Row>` or execute per-row SQL/RPCs. Stream reads with bounded memory (mmap for local files; forward-only streaming cursors / `setFetchSize` or server-side pushdown for JDBC); batch bulk writes in `1K–5K` chunks inside explicit transactions (`setAutoCommit(false)` + periodic `commit()`).
2. **Disjoint-Range Parallel Partitioning**: For inputs with `>= 10_000` rows or `>= 1 MB`, split the key/ID/byte range into disjoint slices across platform threads (`kotlin.concurrent.thread {}` in Kotlin) with **per-thread dedicated connections/buffers/maps** — zero shared mutable state, never `ConcurrentHashMap` in hot loops — and merge once after `join()`.
3. **Zero-Allocation Primitives**: Read/bind typed primitives by positional index (`long`/`int`, scaled fixed-point integers) rather than `Double.parseDouble`, `String.format`, column-name lookups, or per-row DTO/boxed `List` allocations.
4. **Raw Byte / File Streams (JDK 21–25)**: Follow `skills/java-perf/SKILL.md` in full — `Arena.global()` single `long` mapping, C2-monomorphic hot loop (separate `processTailScalar`, never mix `MemorySegment.ofArray` with mapped segments), 3-way multi-cursor ILP, cache-line packed `long[] entries` (`cap=1024`, `int[1<<15]` slots), unrolled 1-word/2-word SWAR, and branchless fixed-point parsing.
