#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "../arena.h"

#define N 100000
#define SWEEPS 12

/* 32 bytes per node with the value at offset 16, the layout the Boofhead map
   runtime uses, so both sides move the same bytes per insert. */
typedef struct {
    uint64_t key;
    uint64_t pad0;
    int64_t val;
    uint64_t pad1;
} node;

typedef struct {
    node *nodes;
    uint64_t len;
    uint64_t cap;
} map;

static int cmp_u64(const void *a, const void *b) {
    uint64_t x = *(const uint64_t *)a;
    uint64_t y = *(const uint64_t *)b;
    if (x < y) return -1;
    if (x > y) return 1;
    return 0;
}

static uint64_t lower(const map *m, uint64_t key,
                      int (*cmp)(const void *, const void *)) {
    uint64_t lo = 0;
    uint64_t hi = m->len;
    while (lo < hi) {
        uint64_t mid = lo + (hi - lo) / 2;
        int r = cmp(&key, &m->nodes[mid]);
        if (r < 0) {
            hi = mid;
        } else if (r > 0) {
            lo = mid + 1;
        } else {
            return mid;
        }
    }
    return lo;
}

static void map_set(map *m, uint64_t key, int64_t val,
                    int (*cmp)(const void *, const void *)) {
    uint64_t pos;
    if (m->len == m->cap) {
        uint64_t cap = m->cap ? m->cap * 2 : 8;
        node *p = (node *)bench_alloc(cap * sizeof(*p), 16);
        if (m->len) memcpy(p, m->nodes, m->len * sizeof(*p));
        m->nodes = p;
        m->cap = cap;
    }
    pos = lower(m, key, cmp);
    if (pos < m->len && cmp(&key, &m->nodes[pos].key) == 0) {
        m->nodes[pos].val = val;
        return;
    }
    if (pos < m->len) {
        memmove(&m->nodes[pos + 1], &m->nodes[pos],
                (size_t)((m->len - pos) * sizeof(*m->nodes)));
    }
    m->nodes[pos].key = key;
    m->nodes[pos].val = val;
    m->len++;
}

static int map_get(const map *m, uint64_t key, int64_t *out,
                   int (*cmp)(const void *, const void *)) {
    uint64_t pos = lower(m, key, cmp);
    if (pos >= m->len || cmp(&key, &m->nodes[pos].key) != 0) return 0;
    *out = m->nodes[pos].val;
    return 1;
}

static uint64_t next(uint64_t x) {
    return (x * UINT64_C(6364136223846793005) +
            UINT64_C(1442695040888963407)) >> 33;
}

int main(void) {
    map m = {0, 0, 0};
    int64_t acc = 0;
    uint64_t i;
    uint64_t s;
    for (i = 0; i < N; i++) map_set(&m, i, (int64_t)(i * 3) - 7, cmp_u64);
    for (s = 0; s < SWEEPS; s++) {
        uint64_t j;
        uint64_t x = 12345;
        for (j = 0; j < N; j++) {
            int64_t v;
            x = next(x);
            if (map_get(&m, x % N, &v, cmp_u64)) {
                acc += v;
            } else {
                acc -= 1;
            }
        }
    }
    printf("map_ops len=%llu acc=%lld n=%d sweeps=%d\n",
           (unsigned long long)m.len, (long long)acc, N, SWEEPS);
    return 0;
}
