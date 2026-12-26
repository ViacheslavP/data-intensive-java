---
name: java-perf
description: REQUIRED before writing or optimizing any high-performance Java or Kotlin file-parsing, CSV/log aggregation, streaming analytics, or 1BRC code. MUST be invoked first to apply verified JDK 21-25 patterns (Arena.global FFM mmap, unrolled SWAR / ByteVector SIMD, 2-way multi-cursor ILP, L2-resident dense open-addressing maps, branchless fixed-point parsing with safe EOF tail, and zero-GC JFR tuning).
---

# Data-Intensive Java & Kotlin Performance Playbook

Apply **all five layers together** when implementing or optimizing throughput-critical Java (`.java`) or Kotlin (`.kt`/`.kts`) pipelines. Auto-detect language from file extension and emit idiomatic code in the same language.

## 1. JDK 21–25 & Zero-Overhead Memory-Mapped I/O

- **JDK 22–25**: FFM (`Arena`, `MemorySegment`, `ValueLayout`) is **finalized** — do **not** rely on `--enable-preview`. Avoid `sun.misc.Unsafe`.
- **Single >2 GB mapping**: `FileChannel.map(MapMode.READ_ONLY, 0L, fc.size(), Arena.global())` accepts a `long` size — never split into 2 GB chunks.
- **Use `Arena.global()`** for batch/CLI read-only files to eliminate `ScopedMemoryAccess` liveness checks in C2 (reserve `Arena.ofShared()` for long-lived servers).
- **Small-input fast path**: When `fileSize < 1 MB`, use `1` thread to skip thread-spawn and table-zeroing overhead.
- Declare `ValueLayout.OfLong` (`JAVA_LONG_UNALIGNED.withOrder(ByteOrder.LITTLE_ENDIAN)`) and `ValueLayout.OfByte` as `private static final` constants.

## 2. Thread-Per-Core + Mandatory 2-Way Multi-Cursor ILP

- Spawn `Runtime.getRuntime().availableProcessors()` platform threads (`kotlin.concurrent.thread {}` in Kotlin — never coroutines or `ConcurrentHashMap` in hot loops). Allocate each worker's local table **inside** its thread; merge once after `join()`.
- **Exact line-boundary alignment** (inspect `offset - 1` so records after `\n` are never skipped):
  ```java
  static long alignToLineStart(MemorySegment data, long offset, long limit) {
      if (offset == 0) return 0;
      long p = offset - 1;
      while (p < limit && data.get(ValueLayout.JAVA_BYTE, p++) != '\n') {}
      return p;
  }
  ```
- **ALWAYS use 2-way multi-cursor ILP inside each worker**: Split `[start, end)` at `mid` into two independent cursors (`pos0` in `[start, mid)` and `pos1` in `[mid, end)`) and advance both per loop iteration to hide L1/L2 cache-miss latency:
  ```java
  long mid = start + ((end - start) >>> 1);
  long pos0 = alignToLineStart(data, start, mid);
  long lim0 = Math.min(mid, end);
  long pos1 = alignToLineStart(data, mid, end);
  long safeEnd = end - 160; // safe margin for multi-byte loads near EOF
  while (true) {
      boolean done0 = (pos0 >= lim0);
      if (!done0) pos0 = processFast(table, data, pos0);
      if (pos1 < safeEnd) pos1 = processFast(table, data, pos1);
      else if (done0) break;
  }
  while (pos1 < end) pos1 = processScalarTail(table, data, pos1, end);
  ```

## 3. L2-Resident Dense Open-Addressing Map (Zero-GC, <15 MB JFR Alloc)

- **NEVER** allocate sparse `new byte[CAPACITY * 128]` or `new long[CAPACITY * 13]` per thread (wastes 34–128 MB, blows L2 cache, spikes JFR allocations), and **NEVER** use `HashMap<String, ...>` or jagged `long[][]` in hot loops.
- **ALWAYS** use a tiny **sparse slot index** (`int[] slots = new int[1 << 15]` = `128 KB/thread`, `0` = empty, `idx + 1` = dense entry index) backed by **dense dynamically-grown arrays** (`cap = 1024`, doubling via `Arrays.copyOf` only if unique keys exceed `cap`):
  - `long[] keyW0, keyW1` (inline bytes `0..7` and `8..15` — zero extra memory chase for `<=16B` keys!)
  - `int[] keyLen, keyOff, min, max, cnt`, `long[] sum`
  - `byte[] keyPool = new byte[32 * 1024]` (bump-allocated raw key bytes, doubled on demand — used for `>16B` key comparison and final UTF-8 decoding)
  - Total memory across 8 threads at ~413 keys is **< 3 MB** (100% L2-cache-resident, `0.0 ms` GC!).

## 4. Unrolled 1-Word / 2-Word SWAR Fast Path (Zero C1 Boxing!)

- **Why SWAR beats `ByteVector` under default Tiered Compilation for short keys (`<= 16B`)**: On JDK 21–25 without `-XX:-TieredCompilation`, concurrent worker threads running `ByteVector` cold box ~25–35 MB of `Byte256Vector`/`boolean[32]` masks during C1 warmup. Pure `long` SWAR never boxes (`0 ms` GC, `< 15 MB` JFR alloc) and unrolls `<= 8B` and `9..16B` keys into **1–2 register comparisons**!
- *(Use 256-bit `ByteVector.SPECIES_256` combined scan+compare when average keys exceed 16–32 bytes or `-XX:-TieredCompilation` is active; always guard `<32B` EOF tails and `>=32B` keys.)*
- **Unrolled SWAR `processFast(Table t, MemorySegment data, long offset)`**:
  ```java
  long w0 = data.get(LONG_LE, offset);
  long m0 = findSemicolonSwar(w0); // x = w ^ 0x3B3B3B3B3B3B3B3BL; (x - 0x0101010101010101L) & ~x & 0x8080808080808080L
  if (m0 != 0) {
      // Fast path 1: key <= 7 bytes (1 register compare!)
      int klen = Long.numberOfTrailingZeros(m0) >>> 3;
      long masked0 = w0 & ((1L << (klen << 3)) - 1);
      int bucket = ((int) ((masked0 * 0x517cc1b727220a95L) >>> 17)) & MASK;
      int entry = t.lookup1Word(bucket, masked0, klen, data, offset);
      return parseBranchless(t, entry, data, offset + klen + 1);
  }
  long w1 = data.get(LONG_LE, offset + 8);
  long m1 = findSemicolonSwar(w1);
  if (m1 != 0) {
      // Fast path 2: key 8..15 bytes (2 register compares!)
      int klen1 = Long.numberOfTrailingZeros(m1) >>> 3;
      long masked1 = w1 & ((1L << (klen1 << 3)) - 1);
      int klen = 8 + klen1;
      int bucket = ((int) (((w0 ^ masked1) * 0x517cc1b727220a95L) >>> 17)) & MASK;
      int entry = t.lookup2Word(bucket, w0, masked1, klen, data, offset);
      return parseBranchless(t, entry, data, offset + klen + 1);
  }
  // Long key >= 16 bytes: continue SWAR scan and compare against keyPool
  return processLongKey(t, data, offset, w0, w1);
  ```

## 5. Mandatory Branchless Fixed-Point Parsing + Safe EOF Tail + Rounding

- **NEVER** use branchy char-by-char parsing (`if (b == '-')` / `if (b != '.')`) in the fast loop — ALWAYS use the branchless bit-manipulation parser:
  ```java
  static long parseBranchless(Table t, int entry, MemorySegment data, long offset) {
      long word = data.get(LONG_LE, offset);
      int dsp = Long.numberOfTrailingZeros(~word & 0x10101000L);
      long signed = (~word << 59) >> 63;
      long digits = ((word & ~(signed & 0xFFL)) << (28 - dsp)) & 0x0F000F0F00L;
      int temp = (int) (((((digits * 0x640a0001L) >>> 32) & 0x3FFL) ^ signed) - signed);
      if (temp < t.min[entry]) t.min[entry] = temp;
      if (temp > t.max[entry]) t.max[entry] = temp;
      t.sum[entry] += temp;
      t.cnt[entry]++;
      return offset + (dsp >>> 3) + 3;
  }
  ```
- **EOF safety**: Process the final `< 160` bytes (and tiny files like `a;1.0\n`) with a simple byte-by-byte scalar loop.
- **Exact rounding**: Format fixed-point means with `Math.round(v * 10.0) / 10.0` and normalize `-0.0` (`r == 0.0 ? 0.0 : r`).

## 6. Kotlin Parity & JFR Verification

- **Kotlin**: Use `.use {}`, `kotlin.concurrent.thread {}`, `shl`/`shr`/`ushr`/`xor`/`and`/`inv()`, primitive arrays (`IntArray`, `LongArray`, `ByteArray`); avoid `data class`, `Int?`/`Long?`, `Pair`, and `groupBy` in hot loops.
- **JFR targets**: `0 ms` `jdk.GCPhasePause`, `< 15 MB` `jdk.ObjectAllocationSample`, zero `ScopedMemoryAccess` / `HashMap` frames in `jdk.ExecutionSample`, `0` `jdk.JavaMonitorEnter` blocks.
