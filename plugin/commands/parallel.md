---
description: Apply thread-per-core parallel processing with exact line-boundary alignment, work-stealing, and 2-way multi-cursor ILP for Java and Kotlin.
---

Apply thread-per-core parallel processing with work-stealing to the target code. Target: $ARGUMENTS

Detect the language from the file extension (`.java` or `.kt`/`.kts`) and emit code in the same language.

## What to do

1. Read the target file(s)
2. Identify the main processing loop and shared state
3. Apply the 1BRC parallelization pattern: thread-per-core + per-thread local state + work-stealing + final merge

## The technique

### Pattern 1: Thread-per-core with per-thread state (standard)

> **Important**: In performance-critical hot loops, replace `HashMap<String, Stats>` below with a flat primitive/off-heap table via `/custom-hashmap` and `/off-heap` to eliminate heap allocations and pointer chasing. Also skip spawning multiple threads when `fileSize < 1 MB` to avoid thread/allocation startup overhead on small inputs.

```java
int cores = fileSize < (1L << 20) ? 1 : Runtime.getRuntime().availableProcessors();
Thread[] threads = new Thread[cores];
LocalTable[] localTables = new LocalTable[cores]; // or HashMap<String, Stats> for cold paths

for (int t = 0; t < cores; t++) {
    final int threadIdx = t;
    threads[t] = new Thread(() -> {
        LocalTable local = new LocalTable(); // allocate on worker thread for NUMA locality
        localTables[threadIdx] = local;
        // Process assigned chunk using local table — ZERO synchronization
        processChunk(data, startOffset, endOffset, local);
    });
    threads[t].start();
}
for (Thread t : threads) t.join();

// Merge (trivial for bounded key cardinality)
Map<String, Stats> merged = new TreeMap<>();
for (var local : localTables) {
    local.mergeInto(merged);
}
```

### Safe line-boundary alignment (prevents off-by-one skipped records)

Always inspect `offset - 1` before skipping forward — if `data[offset - 1]` is already `'\n'`, then `offset` is already the start of a new line (and the previous chunk stopped right before `offset`):

```java
static long alignToLineStart(MemorySegment data, long offset, long limit) {
    if (offset == 0) return 0;
    long p = offset - 1;
    while (p < limit && data.get(ValueLayout.JAVA_BYTE, p++) != '\n') {}
    return p;
}
```

### Pattern 2: Work-stealing with atomic cursor (advanced)

Instead of pre-splitting data equally (which may be unbalanced):

```java
AtomicLong cursor = new AtomicLong(0);
long fileSize = data.byteSize();
long SEGMENT_SIZE = 2L * 1024 * 1024; // 2MB segments

// Each thread (use /custom-hashmap LocalTable instead of HashMap<String, Stats> in hot loops):
Runnable worker = () -> {
    LocalTable local = new LocalTable();
    while (true) {
        long rawStart = cursor.getAndAdd(SEGMENT_SIZE);
        if (rawStart >= fileSize) break;
        long rawEnd = Math.min(rawStart + SEGMENT_SIZE, fileSize);
        long start = alignToLineStart(data, rawStart, fileSize);
        long end = (rawEnd >= fileSize) ? fileSize : alignToLineStart(data, rawEnd, fileSize);
        if (start < end) {
            processSegment(data, start, end, local);
        }
    }
    // Store local table for final merge
};
```

Key advantage: faster threads automatically consume more segments. One atomic op per 2MB — negligible overhead.

### Pattern 3: 3-Way Multi-Cursor Instruction-Level Parallelism (expert)

Split each worker's chunk into 3 independent sub-ranges (`p0`, `p1`, `p2`) and advance all three per loop iteration with zero extra branches inside the hot loop. This saturates out-of-order load/AGU ports and hides L1/L2 cache-miss latency on hash-table lookups:

```java
long fastLimit = Math.min(end, size - MAIN_LOOP_MIN_WIDTH);
long pos = start;
long span = fastLimit - start;
if (span >= 4096) {
    long t1 = alignToLineStart(data, start + span / 3, size);
    long t2 = alignToLineStart(data, start + (span * 2) / 3, size);
    long p0 = start, p1 = t1, p2 = t2;
    while (p0 < t1 && p1 < t2 && p2 < fastLimit) {
        p0 = processOneRecordFast(local, data, p0);
        p1 = processOneRecordFast(local, data, p1);
        p2 = processOneRecordFast(local, data, p2);
    }
    while (p0 < t1) p0 = processOneRecordFast(local, data, p0);
    while (p1 < t2) p1 = processOneRecordFast(local, data, p1);
    pos = p2;
}
while (pos < fastLimit) pos = processOneRecordFast(local, data, pos);
if (pos < end) processTailScalar(local, data, pos, end); // separate method keeps hot path monomorphic
```

### Kotlin: thread-per-core with per-thread state

```kotlin
val cores = Runtime.getRuntime().availableProcessors()
val localMaps = Array(cores) { HashMap<String, Stats>() }

val threads = Array(cores) { t ->
    thread {
        val local = localMaps[t]
        // Process assigned chunk — ZERO synchronization
        processChunk(local, startOffset, endOffset)
    }
}
threads.forEach { it.join() }

// Merge
val merged = TreeMap<String, Stats>()
for (local in localMaps) {
    local.forEach { (k, v) -> merged.merge(k, v, Stats::combine) }
}
```

### Kotlin: work-stealing with atomic cursor

```kotlin
val cursor = AtomicLong(0)
val segmentSize = 2 * 1024 * 1024L

val threads = Array(cores) {
    thread {
        val local = HashMap<String, Stats>()
        while (true) {
            val start = cursor.getAndAdd(segmentSize)
            if (start >= fileSize) break
            val end = minOf(start + segmentSize, fileSize)
            processSegment(data, start, end, local)
        }
    }
}
```

**Kotlin note**: Do NOT use `coroutineScope`/`Dispatchers.Default` for this pattern. Coroutines add scheduling overhead and make per-thread-pinned state harder. Use `kotlin.concurrent.thread {}` for direct platform threads. Coroutines are great for I/O-bound work, but for CPU-bound data processing with per-thread state, raw threads win.

## Critical rules

- **Never** use `ConcurrentHashMap` (or Kotlin `ConcurrentHashMap`) in the hot loop — lock contention kills performance
- Each thread must have its own local state (HashMap, array, whatever)
- Merge happens **once** after all threads finish — trivial cost for bounded key sets
- Always align chunk boundaries to line boundaries (don't split mid-record)
- **Kotlin-specific**: Avoid `synchronized {}`, `Mutex`, or `Channel` in the hot path

## When NOT to apply

- I/O-bound workloads (parallelism won't help if disk is the bottleneck)
- Unbounded key cardinality (merge cost becomes significant)
- Code that's already fast enough single-threaded

## Reference

See `src/main/java/com/example/T02_ParallelProcessing.java` and `docs/02-parallel-processing.md`.

Apply the transformation, choosing the appropriate pattern based on the code structure. Show the complete modified code.
