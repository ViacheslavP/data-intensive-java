---
description: Replace HashMap or jagged arrays in hot loops with a flat open-addressing custom hash map (O(1) FxHash, inline/flat byte[] keys, >=3x capacity sizing).
---

Replace HashMap with a custom open-addressing hash map optimized for the target code's access pattern. Target: $ARGUMENTS

Detect the language from the file extension (`.java` or `.kt`/`.kts`) and emit code in the same language.

## What to do

1. Read the target file(s)
2. Find HashMap usage in hot paths:
   - **Java**: `HashMap<String, ...>`, `Map.of()`, `computeIfAbsent` in aggregation loops
   - **Kotlin**: `mutableMapOf()`, `HashMap()`, `groupBy {}`, `groupingBy {}`, `getOrPut {}` in hot paths
3. Determine key characteristics: max key length, key cardinality, key type (String vs bytes)
4. Build a custom open-addressing map with inline key storage

## The technique

### Why HashMap (and jagged `long[][]` tables) are slow in hot loops

- **Entry objects**: Each entry = object header (16B) + key pointer + value pointer + hash + next pointer
- **Pointer chasing**: Bucket → Entry → Key → equals → Value = 2-3 cache misses per lookup. Even a custom `long[][] keys` array causes an extra heap object dereference per lookup!
- **String keys**: Each String = object header + char[] pointer + hash field + length
- **GC pressure**: Millions of Entry objects and String keys

### Open-addressing with L2-resident compact indirection (zero wasted key stride)

> **Avoid sparse multi-megabyte tables**: Allocating `new byte[CAPACITY * 128]` or `new long[CAPACITY * 13]` per thread wastes 3.5–8 MB × N threads (30–64 MB of 99%-empty memory), blows private L2 caches, wastes startup time zero-filling pages, and spikes JFR `ObjectAllocationSample` bytes.

Instead, separate the **sparse hash index** (`int[CAPACITY]`, only 128 KB per thread!) from **dense parallel entry arrays** (grown dynamically from `1024` only as unique keys appear) plus inline `long[] keyW0, keyW1` for `<= 16`-byte keys:

```java
class CompactOpenAddressMap {
    // Size >= 3x max unique keys (e.g. 1 << 15 = 32,768 for 10,000 keys -> 0.305 load factor)
    static final int CAPACITY = 1 << 15;
    static final int MASK = CAPACITY - 1;

    // Sparse index table: 128 KB/thread (0 = empty, value = entryIndex + 1) -> stays in L2 cache!
    final int[] slots = new int[CAPACITY];

    // Dense entry arrays: start small (1024 entries = ~160 KB total), double on demand
    int size = 0;
    int entryCap = 1024;
    byte[] keyData = new byte[entryCap * 128]; // dense 128B-aligned keys (128 KB initial, AVX2 ByteVector.fromArray ready!)
    int[] keyLen = new int[entryCap];
    int[] mins = new int[entryCap];
    int[] maxs = new int[entryCap];
    int[] counts = new int[entryCap];
    long[] sums = new long[entryCap];
}
```

### Fast O(1) hash functions (no per-byte hashing loop)

**O(1) Head+Tail FxHash** (hashes first 4 bytes + last 4 bytes — avoids looping over the full key):
```java
static int hashKey(MemorySegment data, long offset, int keyLen) {
    int x, y;
    if (keyLen >= Integer.BYTES) {
        x = data.get(ValueLayout.JAVA_INT_UNALIGNED, offset);
        y = data.get(ValueLayout.JAVA_INT_UNALIGNED, offset + keyLen - Integer.BYTES);
    } else {
        x = data.get(ValueLayout.JAVA_BYTE, offset);
        y = data.get(ValueLayout.JAVA_BYTE, offset + keyLen - 1);
    }
    return (Integer.rotateLeft(x * 0x9E3779B9, 5) ^ y) * 0x9E3779B9;
}
```

**mtopolnik's hash** (used by jerrinot):
```java
static int hash(long word) {
    return (int)(word * 0x517cc1b727220a95L) >>> 17;
}
```

### Dual-map strategy (jerrinot)

For mixed key lengths:

```java
// Fast map: keys ≤ 15 bytes — store inline as 2 longs
// Lookup = 2 long comparisons (no byte-by-byte)
if (keyLen <= 15) {
    int idx = hash & FAST_MASK;
    while (true) {
        if (fastMap[idx].word1 == keyWord1 && fastMap[idx].word2 == keyWord2) {
            return fastMap[idx]; // HIT — 2 comparisons
        }
        idx = (idx + 1) & FAST_MASK;
    }
}

// Slow map: keys > 15 bytes — byte array comparison
```

~75% of typical station/city names fit in the fast map.

### Inline key comparison with long words (guard EOF!)

```java
// ONLY in the safe fast-loop region where keyOffset + 16 <= fileSize!
// Use scalar byte comparison in the EOF tail loop to avoid IndexOutOfBoundsException.
long word1 = data.get(ValueLayout.JAVA_LONG_UNALIGNED, keyOffset);
long word2 = data.get(ValueLayout.JAVA_LONG_UNALIGNED, keyOffset + 8);
// Mask to actual key length
word1 &= MASK_TABLE_1[keyLen];
word2 &= MASK_TABLE_2[keyLen];
// Compare: 2 long ops instead of byte-by-byte
if (slot.word1 == word1 && slot.word2 == word2) { /* match */ }
```

## Sizing the table

- Capacity should be **3–4x** the max expected unique keys (e.g., `1 << 15` = `32,768` or `1 << 16` = `65,536` for up to `10,000` unique keys -> load factor `0.305` / `0.153`)
- Must be power of 2 (for mask-based modulo)
- Load factor > 0.5–0.7 sharply degrades linear probing performance (and overflow causes infinite loops if full)

### Kotlin: custom open-addressing map

```kotlin
class OpenAddressMap(private val capacityBits: Int = 14) {
    private val capacity = 1 shl capacityBits
    private val mask = capacity - 1
    private val keys = arrayOfNulls<ByteArray>(capacity)
    private val counts = IntArray(capacity)
    private val mins = IntArray(capacity) { Int.MAX_VALUE }
    private val maxs = IntArray(capacity) { Int.MIN_VALUE }
    private val sums = LongArray(capacity)

    fun putOrUpdate(key: ByteArray, keyLen: Int, value: Int) {
        var idx = fxHash(key, keyLen) and mask
        while (true) {
            val stored = keys[idx]
            if (stored == null) {
                keys[idx] = key.copyOf(keyLen)
                counts[idx] = 1
                mins[idx] = value; maxs[idx] = value; sums[idx] = value.toLong()
                return
            }
            if (stored.size == keyLen && stored.contentEquals(key.sliceArray(0 until keyLen))) {
                counts[idx]++
                if (value < mins[idx]) mins[idx] = value
                if (value > maxs[idx]) maxs[idx] = value
                sums[idx] += value
                return
            }
            idx = (idx + 1) and mask
        }
    }
}
```

**Kotlin note**: For maximum performance, use the same flat-array/MemorySegment approach as Java. The class above is a readable middle ground. For the absolute fastest path, Kotlin and Java emit identical bytecode — write it the same way using `MemorySegment` and offset arithmetic.

## When to apply

- Bounded key cardinality (you know the max number of unique keys)
- Hot-path aggregation loops (millions of lookups)
- Keys are byte sequences (can avoid String allocation)
- HashMap shows up in profiler as hot spot
- **Kotlin-specific**: `groupBy`/`groupingBy` creating intermediate collections in tight loops

## When NOT to apply

- Unbounded or very high key cardinality
- Non-hot-path code where HashMap/`mutableMapOf()` is fine
- When the map needs to support deletion (open-addressing deletion is complex)

## Reference

See `src/main/java/com/example/T04_CustomHashMap.java` and `docs/04-custom-hashmaps.md`.

Build the custom map tailored to the specific key/value types and access patterns in the target code. Show the complete implementation.
