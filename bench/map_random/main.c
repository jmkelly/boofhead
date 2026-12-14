/* The Boofhead map runtime, mirrored in C: 64-entry sorted blocks with a block
   index, 32 bytes per node with the value at offset 16, and the comparator
   reached through a function pointer. Insertion moves at most one block, which is
   the property this pair measures against the sorted-array map_ops pair. */
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "../arena.h"

#define N 100000
#define SWEEPS 12
#define BLOCK 64

typedef struct {
    uint64_t key;
    uint64_t pad0;
    int64_t val;
    uint64_t pad1;
} node;

typedef struct {
    node **blocks;
    uint64_t *used;
    uint64_t nblocks;
    uint64_t capblocks;
    uint64_t len;
} map;

static int cmp_u64(const void *a, const void *b) {
    uint64_t x = *(const uint64_t *)a;
    uint64_t y = *(const uint64_t *)b;
    if (x < y) return -1;
    if (x > y) return 1;
    return 0;
}

static void map_reserve(map *m, uint64_t need) {
    uint64_t cap;
    node **blocks;
    uint64_t *used;
    if (m->capblocks >= need) return;
    cap = m->capblocks ? m->capblocks * 2 : 4;
    while (cap < need) cap *= 2;
    blocks = bench_alloc(cap * sizeof *blocks, 16);
    used = bench_alloc(cap * sizeof *used, 16);
    if (m->nblocks) {
        memcpy(blocks, m->blocks, m->nblocks * sizeof *blocks);
        memcpy(used, m->used, m->nblocks * sizeof *used);
    }
    m->blocks = blocks;
    m->used = used;
    m->capblocks = cap;
}

static node *block_new(void) {
    return bench_alloc(BLOCK * sizeof(node), 16);
}

static int locate(const map *m, uint64_t key,
                  int (*cmp)(const void *, const void *),
                  uint64_t *out_block, uint64_t *out_off) {
    uint64_t lo;
    uint64_t hi;
    uint64_t b;
    uint64_t used_b;
    if (m->nblocks == 0 || (m->nblocks == 1 && m->used[0] == 0)) {
        *out_block = 0;
        *out_off = 0;
        return 0;
    }
    b = m->nblocks - 1;
    used_b = m->used[b];
    if (cmp(&key, &m->blocks[b][used_b - 1]) > 0) {
        *out_block = b;
        *out_off = used_b;
        return 0;
    }
    lo = 0;
    hi = m->nblocks - 1;
    while (lo < hi) {
        uint64_t mid = lo + (hi - lo) / 2;
        uint64_t last = m->used[mid] - 1;
        if (cmp(&key, &m->blocks[mid][last]) <= 0) hi = mid;
        else lo = mid + 1;
    }
    b = lo;
    used_b = m->used[b];
    lo = 0;
    hi = used_b;
    while (lo < hi) {
        uint64_t mid = lo + (hi - lo) / 2;
        if (cmp(&key, &m->blocks[b][mid]) <= 0) hi = mid;
        else lo = mid + 1;
    }
    *out_block = b;
    *out_off = lo;
    return lo < used_b && cmp(&key, &m->blocks[b][lo]) == 0;
}

static void map_set(map *m, uint64_t key, int64_t val,
                    int (*cmp)(const void *, const void *)) {
    uint64_t b;
    uint64_t off;
    uint64_t used_b;
    if (m->nblocks == 0) {
        map_reserve(m, 1);
        m->blocks[0] = block_new();
        m->used[0] = 0;
        m->nblocks = 1;
    }
    if (locate(m, key, cmp, &b, &off)) {
        m->blocks[b][off].val = val;
        return;
    }
    used_b = m->used[b];
    if (used_b == BLOCK) {
        uint64_t half = BLOCK / 2;
        node *fresh = block_new();
        memcpy(fresh, &m->blocks[b][half], (BLOCK - half) * sizeof(node));
        map_reserve(m, m->nblocks + 1);
        memmove(&m->blocks[b + 2], &m->blocks[b + 1],
                (m->nblocks - b - 1) * sizeof *m->blocks);
        memmove(&m->used[b + 2], &m->used[b + 1],
                (m->nblocks - b - 1) * sizeof *m->used);
        m->blocks[b + 1] = fresh;
        m->used[b] = half;
        m->used[b + 1] = BLOCK - half;
        m->nblocks++;
        if (off >= half) {
            b++;
            off -= half;
        }
        used_b = m->used[b];
    }
    if (off < used_b) {
        memmove(&m->blocks[b][off + 1], &m->blocks[b][off],
                (used_b - off) * sizeof(node));
    }
    m->blocks[b][off].key = key;
    m->blocks[b][off].val = val;
    m->used[b] = used_b + 1;
    m->len++;
}

static int map_get(const map *m, uint64_t key, int64_t *out,
                   int (*cmp)(const void *, const void *)) {
    uint64_t b;
    uint64_t off;
    if (!locate(m, key, cmp, &b, &off)) return 0;
    *out = m->blocks[b][off].val;
    return 1;
}

static uint64_t next(uint64_t x) {
    return (x * 6364136223846793005ULL + 1442695040888963407ULL) >> 33;
}

int main(void) {
    map m = {0, 0, 0, 0, 0};
    uint64_t x = 12345;
    uint64_t i;
    int64_t acc = 0;
    uint64_t s;
    for (i = 0; i < N; i++) {
        x = next(x);
        map_set(&m, x, (int64_t)i * 3 - 7, cmp_u64);
    }
    for (s = 0; s < SWEEPS; s++) {
        uint64_t j;
        x = 999983;
        for (j = 0; j < N; j++) {
            int64_t v = 0;
            x = next(x);
            if (map_get(&m, x, &v, cmp_u64)) acc = acc + v;
            else acc = acc - 1;
        }
    }
    printf("%llu %lld\n", (unsigned long long)m.len, (long long)acc);
    return 0;
}
