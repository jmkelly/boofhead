/* Bulk free arena for the C twins. It follows the same policy as the Boofhead
   runtime: bump within 64 KiB chunks, free every chunk at region exit. The
   region twins use it so they compare implementations, not allocation
   strategies. */
#ifndef BENCH_ARENA_H
#define BENCH_ARENA_H

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define BENCH_CHUNK ((size_t)65536)

typedef struct bench_chunk {
    struct bench_chunk *prev;
    unsigned char *cursor;
    unsigned char *limit;
    unsigned char data[];
} bench_chunk;

typedef struct bench_region {
    struct bench_region *parent;
    bench_chunk *chunks;
} bench_region;

static bench_region bench_program;
static bench_region *bench_current = &bench_program;

static void *bench_alloc(uint64_t size, uint64_t align) {
    bench_region *r = bench_current;
    bench_chunk *c = r->chunks;
    uint64_t need = size ? size : 1;
    uintptr_t addr;
    unsigned char *start;

    if (align < 1) align = 1;
    if (need > UINT64_MAX - align) {
        fputs("bench: out of memory\n", stderr);
        exit(101);
    }
    if (!c || (uint64_t)(c->limit - c->cursor) < need + align) {
        size_t chunk = BENCH_CHUNK;
        if (need + align > chunk) chunk = (size_t)(need + align);
        c = (bench_chunk *)malloc(sizeof(*c) + chunk);
        if (!c) {
            fputs("bench: out of memory\n", stderr);
            exit(101);
        }
        c->prev = r->chunks;
        c->cursor = c->data;
        c->limit = c->data + chunk;
        r->chunks = c;
    }
    addr = (uintptr_t)c->cursor;
    addr = (addr + align - 1) & ~(uintptr_t)(align - 1);
    start = (unsigned char *)addr;
    c->cursor = start + size;
    return start;
}

static inline void bench_region_enter(void) {
    bench_region *r = (bench_region *)malloc(sizeof(*r));
    if (!r) {
        fputs("bench: out of memory\n", stderr);
        exit(101);
    }
    r->parent = bench_current;
    r->chunks = NULL;
    bench_current = r;
}

static inline void bench_region_exit(void) {
    bench_region *r = bench_current;
    bench_chunk *c;
    if (!r || r == &bench_program) return;
    while ((c = r->chunks) != NULL) {
        r->chunks = c->prev;
        free(c);
    }
    bench_current = r->parent;
    free(r);
}

#endif
