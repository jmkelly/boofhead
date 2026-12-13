#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "../arena.h"

#define ITERS 2000000

typedef struct {
    unsigned char *data;
    uint64_t len;
    uint64_t cap;
} buf;

typedef struct {
    uint64_t *data;
    uint64_t len;
    uint64_t cap;
} vec;

static void buf_push(buf *b, unsigned char x) {
    if (b->len == b->cap) {
        uint64_t cap = b->cap ? b->cap * 2 : 64;
        unsigned char *p = (unsigned char *)bench_alloc(cap, 16);
        if (b->len) memcpy(p, b->data, b->len);
        b->data = p;
        b->cap = cap;
    }
    b->data[b->len++] = x;
}

static void buf_push_str(buf *b, const char *s) {
    while (*s) buf_push(b, (unsigned char)*s++);
}

static void vec_reserve(vec *v, uint64_t cap) {
    uint64_t *p;
    if (cap <= v->cap) return;
    p = (uint64_t *)bench_alloc(cap * sizeof(*p), 16);
    if (v->len) memcpy(p, v->data, v->len * sizeof(*p));
    v->data = p;
    v->cap = cap;
}

static void vec_push(vec *v, uint64_t x) {
    if (v->len == v->cap) vec_reserve(v, v->cap ? v->cap * 2 : 8);
    v->data[v->len++] = x;
}

int main(void) {
    uint64_t acc = 0;
    uint64_t i;
    for (i = 0; i < ITERS; i++) {
        buf b = {0, 0, 0};
        vec v = {0, 0, 0};
        bench_region_enter();
        buf_push(&b, (unsigned char)(i & 255));
        buf_push_str(&b, "abc");
        vec_reserve(&v, 4);
        vec_push(&v, i);
        vec_push(&v, i + 1);
        vec_push(&v, i + 2);
        acc += b.len + v.len + v.data[2];
        bench_region_exit();
    }
    printf("small_regions acc=%llu iters=%d\n", (unsigned long long)acc, ITERS);
    return 0;
}
