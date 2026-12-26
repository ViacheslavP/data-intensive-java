---
description: Replace BufferedReader/Files.lines/useLines file I/O with zero-copy Foreign Memory API FileChannel.map (Arena.global or Arena.ofShared, supporting >2 GB directly).
---

Transform file I/O in the target code to use memory-mapped I/O for maximum throughput. Target: $ARGUMENTS

Detect the language from the file extension (`.java` or `.kt`/`.kts`) and emit code in the same language.

## What to do

1. Read the target file(s)
2. Find all file reading code:
   - **Java**: `BufferedReader`, `Files.lines()`, `Scanner`, `InputStream`, `Files.readAllLines()`
   - **Kotlin**: `.useLines {}`, `.readLines()`, `.readText()`, `.bufferedReader()`, `.forEachLine {}`
3. Replace with memory-mapped I/O using the Foreign Memory API (Java/Kotlin 21+)

## The technique

Memory-mapped files map a file directly into virtual address space. Zero copies, zero String allocations, zero GC pressure.

### Core pattern (FFM — finalized in JDK 22+, preview in JDK 21)

```java
// For batch / CLI process-lifetime read-only files: Arena.global() eliminates
// ScopedMemoryAccess liveness checks in the hot loop (fastest C2 codegen).
try (FileChannel fc = FileChannel.open(path, StandardOpenOption.READ)) {
    MemorySegment data = fc.map(FileChannel.MapMode.READ_ONLY, 0, fc.size(), Arena.global());
    // Access raw bytes: data.get(ValueLayout.JAVA_BYTE, offset)
    // Access 8 bytes at once: data.get(ValueLayout.JAVA_LONG_UNALIGNED, offset)
}
```

### Arena selection

- `Arena.global()` — **fastest for batch / CLI read-only mappings**: uses `GlobalSession` with **zero `ScopedMemoryAccess` liveness checks** in hot loops (C2 emits bare `mov` loads).
- `Arena.ofShared()` — multi-thread access in long-running services where deterministic unmapping on `close()` is required (note: adds `ScopedMemoryAccess` checks visible in JFR).
- `Arena.ofConfined()` — single-thread deterministic lifecycle with try-with-resources.

### Key transformations

**Java — BufferedReader line-by-line → byte scanning:**
```java
// BEFORE
try (var reader = Files.newBufferedReader(path)) {
    String line;
    while ((line = reader.readLine()) != null) {
        String[] parts = line.split(";");
        process(parts[0], Double.parseDouble(parts[1]));
    }
}

// AFTER
try (FileChannel fc = FileChannel.open(path, StandardOpenOption.READ);
     Arena arena = Arena.ofConfined()) {
    MemorySegment data = fc.map(FileChannel.MapMode.READ_ONLY, 0, fc.size(), arena);
    long offset = 0;
    long end = data.byteSize();
    while (offset < end) {
        // Find delimiter and newline by scanning raw bytes
        // Parse directly from bytes — no String allocation
    }
}
```

**Kotlin — idiomatic file reading → byte scanning:**
```kotlin
// BEFORE
File("data.csv").useLines { lines ->
    lines.forEach { line ->
        val (name, temp) = line.split(";")
        process(name, temp.toDouble())
    }
}

// AFTER
FileChannel.open(path, StandardOpenOption.READ).use { fc ->
    Arena.ofConfined().use { arena ->
        val data = fc.map(FileChannel.MapMode.READ_ONLY, 0, fc.size(), arena)
        var offset = 0L
        val end = data.byteSize()
        while (offset < end) {
            // Find delimiter and newline by scanning raw bytes
            // Parse directly from bytes — no String allocation
        }
    }
}
```

**Kotlin note**: `.use {}` replaces try-with-resources. `Arena` and `MemorySegment` work identically — they're JDK APIs.

**Large files (>2 GB) work directly in a single mapping**: Unlike legacy `ByteBuffer` `FileChannel.map(MapMode, long, long)` (limited to `Integer.MAX_VALUE`), FFM `FileChannel.map(MapMode, long, long, Arena)` accepts a **`long` size** and maps files >2 GB (e.g., 13 GB+) into a single contiguous `MemorySegment` — do **not** split into 2 GB chunks!
```java
MemorySegment data = fc.map(FileChannel.MapMode.READ_ONLY, 0L, fc.size(), Arena.global());
```
Note: Always guard multi-byte (`JAVA_LONG_UNALIGNED` / `ByteVector`) reads near `data.byteSize()` using a **separate scalar tail method** — **never** pass `MemorySegment.ofArray(...)` (`HeapMemorySegmentImpl`) into the same hot `processLine(..., MemorySegment)` method that processes `FileChannel.map` (`MappedMemorySegmentImpl`), as doing so turns `MemorySegment` bimorphic in C2 and triggers `checkBounds` / `ScopedMemoryAccess` overhead on every load.

## When NOT to apply

- Files smaller than ~100MB (BufferedReader is fine)
- When character encoding conversion is needed (mmap gives raw bytes)
- Files that are modified during reading

## Reference

See `src/main/java/com/example/T01_MemoryMappedIO.java` and `docs/01-memory-mapped-io.md` for working examples.

Apply the transformation, preserving the existing processing logic. Show the complete modified code.
