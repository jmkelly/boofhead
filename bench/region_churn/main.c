#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "../arena.h"

#define ROUNDS 20
#define N 2000000

typedef struct {
    int64_t *data;
    uint64_t len;
    uint64_t cap;
} vec;

static void vec_reserve(vec *v, uint64_t cap) {
    int64_t *p;
    if (cap <= v->cap) return;
    p = (int64_t *)bench_alloc(cap * sizeof(*p), 16);
    if (v->len) memcpy(p, v->data, v->len * sizeof(*p));
    v->data = p;
    v->cap = cap;
}

static void vec_push(vec *v, int64_t x) {
    if (v->len == v->cap) vec_reserve(v, v->cap ? v->cap * 2 : 8);
    v->data[v->len++] = x;
}

static void fill(vec *v, uint64_t k) {
    uint64_t i;
    vec_reserve(v, 1024);
    for (i = 0; i < N; i++) vec_push(v, (int64_t)(i * 3 + k));
}

static int64_t sum(const int64_t *p, uint64_t n) {
    int64_t total = 0;
    uint64_t i;
    for (i = 0; i < n; i++) total += p[i];
    return total;
}

int main(void) {
    int64_t total = 0;
    uint64_t r;
    for (r = 0; r < ROUNDS; r++) {
        vec v = {0, 0, 0};
        bench_region_enter();
        fill(&v, r);
        total += sum(v.data, v.len);
        bench_region_exit();
    }
    printf("region_churn total=%lld rounds=%d n=%d\n", (long long)total,
           ROUNDS, N);
    return 0;
}
