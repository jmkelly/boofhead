#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "../arena.h"

#define BYTES (16 * 1024 * 1024)
#define NEEDLE_LEN 6

typedef struct {
    unsigned char *data;
    uint64_t len;
    uint64_t cap;
} buf;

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

int main(void) {
    static const unsigned char needle[NEEDLE_LEN] = {'n', 'e', 'e', 'd', 'l', 'e'};
    buf b = {0, 0, 0};
    uint64_t x = UINT64_C(88172645463325252);
    uint64_t i;
    uint64_t total = 0;
    uint64_t letters = 0;
    uint64_t spaces = 0;
    uint64_t lines = 0;
    uint64_t hits = 0;
    uint64_t at = 0;
    unsigned char *s;

    for (i = 0; i < BYTES; i++) {
        unsigned char v;
        unsigned char c;
        x ^= x << 13;
        x ^= x >> 7;
        x ^= x << 17;
        v = (unsigned char)(x % 64);
        c = (unsigned char)(97 + v % 26);
        if (v == 0) c = 32;
        if (i % 61 == 0) c = 10;
        if (i % 4096 < NEEDLE_LEN) c = needle[i % 4096];
        buf_push(&b, c);
    }

    s = (unsigned char *)bench_alloc(b.len, 1);
    memcpy(s, b.data, b.len);

    for (i = 0; i < b.len; i++) {
        unsigned char c = s[i];
        total += c;
        if (c >= 97 && c <= 122) letters++;
        if (c == 32) spaces++;
        if (c == 10) lines++;
    }

    for (;;) {
        uint64_t limit;
        int found = 0;
        if (NEEDLE_LEN > b.len - at) break;
        limit = b.len - at - NEEDLE_LEN;
        for (i = 0; i <= limit; i++) {
            if (memcmp(b.data + at + i, needle, NEEDLE_LEN) == 0) {
                hits++;
                at += i + 1;
                found = 1;
                break;
            }
        }
        if (!found) break;
    }

    printf("string_scan bytes=%d total=%llu letters=%llu spaces=%llu "
           "lines=%llu hits=%llu\n",
           BYTES, (unsigned long long)total, (unsigned long long)letters,
           (unsigned long long)spaces, (unsigned long long)lines,
           (unsigned long long)hits);
    return 0;
}
