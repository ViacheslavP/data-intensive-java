---
name: java-perf
description: CRITICAL: Invoke BEFORE writing or optimizing ANY high-throughput Java or Kotlin data-intensive workload — file parsing, database/JDBC bulk reads & writes, ETL pipelines, streaming analytics, or aggregations (including 1BRC). Provides universal JVM performance transfer rules (streaming/batching, disjoint-range parallel partitioning, zero-alloc primitives) plus JDK 21-25 FFM monomorphism, 3-way ILP, L2-packed maps, SWAR/SIMD, branchless parsing, and JFR verification.
---

# Data-Intensive Java & Kotlin Performance Playbook

Auto-detect language from file extension (`.java` or `.kt`/`.kts`) and emit idiomatic code in the same language.

## 0. Universal First-Principles Rules (Apply to ANY Data-Intensive Workload: Files, JDBC/SQL, ETL, Streams)

1. **Stream or Batch — Never Buffer Whole Datasets or Round-Trip Row-by-Row**:
   - *Reads*: Stream with bounded memory (`FileChannel.map` for local files; forward-only streaming cursors / `setFetchSize` or server-side pushdown aggregation for JDBC/remote sources — never `List<Row>` buffering).
   - *Writes*: Disable per-row auto-commit, reuse a single parameterized statement, and batch writes (`addBatch`/`executeBatch` or multi-row bulk payloads) in tuned chunks (`1K–5K` rows) with periodic commits.
2. **Disjoint-Range Parallel Partitioning + Per-Thread Resource Isolation**:
   - For inputs with `>= 10_000` rows (or `>= 1 MB`), partition the key/ID/byte range into **disjoint slices** across worker threads (`kotlin.concurrent.thread {}` in Kotlin; e.g., `Math.min(4, availableProcessors())` workers for JDBC/DB pools, `availableProcessors()` for local files). Give each worker its **own dedicated connection/cursor/local accumulator** — **zero shared mutable state**, never `ConcurrentHashMap` or `synchronized` in hot loops — and merge once after `join()`.
3. **Zero-Allocation Primitive Hot Paths**:
   - Read and bind typed primitives directly by positional index (`long`/`int`, fixed-point scaled integers) instead of column-name lookups, `Double.parseDouble`, `String.format`, per-row DTOs, or boxed `List<Long>` collections.
4. **Domain-Fit Guardrail**: Apply FFM `FileChannel.map`, SWAR, and branchless byte parsers *only* to raw byte/file buffers — never force file-I/O primitives onto JDBC or network APIs.

---

## Raw File & Byte-Stream Hot-Loop Architecture (JDK 21–25)

When processing local files or raw byte streams, apply **all five layers together**:

### 1. JDK 21–25 FFM & C2 Monomorphism (CRITICAL)

- **JDK 22–25**: FFM (`Arena`, `MemorySegment`, `ValueLayout`) is **finalized** — do **not** use `--enable-preview`. Avoid `sun.misc.Unsafe`.
- **Single >2 GB mapping with `Arena.global()`**: `FileChannel.map(MapMode.READ_ONLY, 0L, fc.size(), Arena.global())` accepts a `long` size (never split into 2 GB chunks) and eliminates `ScopedMemoryAccess` liveness checks in C2. Reserve `Arena.ofShared()` for long-lived servers needing deterministic unmap.
- **CRITICAL — Keep `processLine` 100% Monomorphic (`MappedMemorySegmentImpl` ONLY!)**:
  - **NEVER** pass `MemorySegment.ofArray(...)` (`HeapMemorySegmentImpl`) or `Arena.allocate(...)` into the same `processLine(Table, MemorySegment, long)` method used for `FileChannel.map`! Mixing segment types makes `MemorySegment` **bimorphic** in C2 and triggers `checkBounds` / `ScopedMemoryAccess` on every load (~15–20% slowdown).
  - Always handle EOF tail bytes in a **separate `processTailScalar(...)` method**!
- Declare `private static final ValueLayout.OfLong LONG_LE = ValueLayout.JAVA_LONG_UNALIGNED.withOrder(ByteOrder.LITTLE_ENDIAN);` and `BYTE = ValueLayout.JAVA_BYTE;`.
- **Small-input fast path**: When `fileSize < 1 MB`, use `1` thread.

### 2. Thread-Per-Core + Mandatory 3-Way Multi-Cursor ILP

- Spawn `Runtime.getRuntime().availableProcessors()` platform threads, allocating each worker's `Table` inside its thread; merge directly into `TreeMap` once after `join()` (no intermediate `HashMap`).
- **Exact line-boundary alignment** (inspect `offset - 1` so records after `\n` are never skipped):
  ```java
  static long align(MemorySegment data, long off, long size) {
      if (off <= 0) return 0;
      if (off >= size) return size;
      long p = off - 1;
      while (p < size && data.get(BYTE, p++) != '\n') {}
      return p;
  }
  ```
- **MANDATORY 3-Way Multi-Cursor ILP inside every chunk** (hides L1/L2 hash-lookup latency with zero inner-loop branches):
  ```java
  long fastLimit = Math.min(end, size - 160);
  long pos = start;
  long span = fastLimit - start;
  if (span >= 4096) {
      long t1 = align(data, start + span / 3, size);
      long t2 = align(data, start + (span * 2) / 3, size);
      long p0 = start, p1 = t1, p2 = t2;
      while (p0 < t1 && p1 < t2 && p2 < fastLimit) {
          p0 = processLine(t, data, p0);
          p1 = processLine(t, data, p1);
          p2 = processLine(t, data, p2);
      }
      while (p0 < t1) p0 = processLine(t, data, p0);
      while (p1 < t2) p1 = processLine(t, data, p1);
      pos = p2;
  }
  while (pos < fastLimit) pos = processLine(t, data, pos);
  if (pos < end) processTailScalar(t, data, pos, end); // separate method -> keeps processLine monomorphic!
  ```

### 3. Cache-Line Packed L2-Resident Dense Map (<18 MB Total Alloc, 0 ms GC)

- **NEVER** allocate sparse `byte[CAPACITY * 128]` / `long[CAPACITY * 13]` arrays, `HashMap<String, ...>`, or jagged `long[][]` in hot loops; **DO NOT** scatter fields across 7 separate arrays.
- **PACK each dense entry into ONE 6-long (48-byte) cache line** inside `long[] entries` (`cap = 1024`, doubles on demand via `Arrays.copyOf`):
  - `int[] slots = new int[1 << 15]` (`128 KB/thread`, `0` = empty, `entryIdx + 1` = occupied)
  - `long[] entries = new long[cap * 6]` (`48 KB` initial; at `b = entry * 6`: `b+0: k0`, `b+1: k1`, `b+2: ((long) klen << 32) | koff`, `b+3: ((long) min << 32) | (max & 0xFFFFFFFFL)`, `b+4: sum`, `b+5: cnt`)
  - `byte[] keyPool = new byte[32 * 1024]` (bump-allocated raw key bytes, doubled on demand)

### 4. Unrolled 1-Word / 2-Word SWAR Fast Path (Zero C1 Boxing)

- Pure `long` SWAR avoids C1 `ByteVector` warmup boxing (~25–35 MB) while unrolling `<= 7B` and `8..15B` keys into 1–2 register loads:
  ```java
  long w0 = data.get(LONG_LE, pos);
  long x0 = w0 ^ 0x3B3B3B3B3B3B3B3BL;
  long m0 = (x0 - 0x0101010101010101L) & ~x0 & 0x8080808080808080L;
  long k0, k1, semi;
  int len;
  if (m0 != 0) {
      len = Long.numberOfTrailingZeros(m0) >>> 3;
      k0 = w0 & ((1L << (len << 3)) - 1); k1 = 0L; semi = pos + len;
  } else {
      long w1 = data.get(LONG_LE, pos + 8);
      long x1 = w1 ^ 0x3B3B3B3B3B3B3B3BL;
      long m1 = (x1 - 0x0101010101010101L) & ~x1 & 0x8080808080808080L;
      if (m1 != 0) {
          int r = Long.numberOfTrailingZeros(m1) >>> 3;
          k0 = w0; k1 = w1 & ((1L << (r << 3)) - 1); len = 8 + r; semi = pos + len;
      } else {
          long p = pos + 16;
          while (true) {
              long wp = data.get(LONG_LE, p);
              long xp = wp ^ 0x3B3B3B3B3B3B3B3BL;
              long mp = (xp - 0x0101010101010101L) & ~xp & 0x8080808080808080L;
              if (mp != 0) { semi = p + (Long.numberOfTrailingZeros(mp) >>> 3); break; }
              p += 8;
          }
          k0 = w0; k1 = w1; len = (int) (semi - pos);
      }
  }
  int bucket = (int) (((k0 ^ (k1 * 0x9E3779B97F4A7C15L)) * 0x517cc1b727220a95L) >>> (64 - 15));
  ```
- Compare `entries[b] == k0 && entries[b + 1] == k1 && (int)(entries[b + 2] >>> 32) == len` (check `keyPool` only when `len > 16`).

### 5. Mandatory Branchless Fixed-Point Parsing + Rounding + Kotlin & JFR

- **NEVER** use branchy `if (b == '-')` / `if (b != '.')` in `processLine` — always use branchless bit manipulation:
  ```java
  long word = data.get(LONG_LE, semi + 1);
  int dsp = Long.numberOfTrailingZeros(~word & 0x10101000L);
  long signed = (~word << 59) >> 63;
  long digits = ((word & ~(signed & 0xFFL)) << (28 - dsp)) & 0x0F000F0F00L;
  int temp = (int) (((((digits * 0x640a0001L) >>> 32) & 0x3FFL) ^ signed) - signed);
  return semi + 4 + (dsp >>> 3);
  ```
- **Rounding**: `Math.round(v * 10.0) / 10.0`, normalizing `-0.0` (`r == 0.0 ? 0.0 : r`).
- **Kotlin parity**: `.use {}`, `kotlin.concurrent.thread {}`, `shl`/`shr`/`ushr`/`xor`/`and`/`inv()`, `LongArray`/`IntArray`/`ByteArray`; avoid `data class`, `Int?`, `Pair`, and `groupBy` in hot loops.
- **JFR targets**: `0 ms` `jdk.GCPhasePause`, `< 18 MB` `jdk.ObjectAllocationSample`, zero `checkBounds` / `ScopedMemoryAccess` hotspots in `jdk.ExecutionSample`.
