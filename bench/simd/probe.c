/* Micro probes for the two SIMD candidates in SIMD.md.
 *
 *   cc -std=gnu11 -O2 -o /tmp/simd-probe bench/simd/probe.c && /tmp/simd-probe
 *
 * The buffer is the one bench/string_scan generates, so a row here can be compared
 * with the recorded Boofhead number for that benchmark. Build without -march: the point
 * is what the baseline x86-64 target can do, which is SSE2 and nothing wider.
 *
 * find: the four rungs of the ladder for boofhead_str_find, which today runs a memcmp at
 * every byte. The two byte filter is the candidate that needs no libc extension.
 *
 * classify: the bench/string_scan scan loop, scalar against SSE2, as a measure of what
 * a vectorised library call would buy over a Boofhead source loop.
 */
#include <emmintrin.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define BYTES (32u * 1024u * 1024u)
#define RUNS 7

static double now(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
}

static int cmp_double(const void *a, const void *b) {
    double x = *(const double *)a, y = *(const double *)b;
    return (x > y) - (x < y);
}

static double median(double *t) {
    qsort(t, RUNS, sizeof(double), cmp_double);
    return t[RUNS / 2];
}

static double mib_per_s(uint64_t bytes, double ms) {
    return (double)bytes / (ms * 1e-3) / (1024.0 * 1024.0);
}

/* The bench/string_scan generator, with no needle planted: a miss scan. */
static uint8_t *make_buffer(void) {
    uint8_t *b = malloc(BYTES);
    uint64_t x = UINT64_C(88172645463325252);
    for (uint64_t i = 0; i < BYTES; i++) {
        x ^= x << 13;
        x ^= x >> 7;
        x ^= x << 17;
        uint8_t v = (uint8_t)(x % 64);
        uint8_t c = (uint8_t)(97 + v % 26);
        if (v == 0) c = 32;
        if (i % 61 == 0) c = 10;
        b[i] = c;
    }
    return b;
}

typedef int (*find_fn)(const uint8_t *, uint64_t, const uint8_t *, uint64_t);

/* 1. What the runtime does today. */
static int find_naive(const uint8_t *s, uint64_t n, const uint8_t *nd, uint64_t m) {
    if (m > n) return 0;
    for (uint64_t i = 0; i + m <= n; i++) {
        if (memcmp(s + i, nd, m) == 0) return 1;
    }
    return 0;
}

/* 2. One line of C, and libc's memchr is already vectorised. */
static int find_memchr(const uint8_t *s, uint64_t n, const uint8_t *nd, uint64_t m) {
    while (n >= m) {
        const uint8_t *p = memchr(s, nd[0], n - m + 1);
        if (!p) return 0;
        if (memcmp(p, nd, m) == 0) return 1;
        n -= (uint64_t)(p - s) + 1;
        s = p + 1;
    }
    return 0;
}

/* 3. memmem, which is a GNU and BSD extension, not C11. */
static int find_memmem(const uint8_t *s, uint64_t n, const uint8_t *nd, uint64_t m) {
    return memmem(s, n, nd, m) != NULL;
}

/* 4. Keep the compare in the runtime: two bytes filter the block, memcmp settles it.
 * Every load is inside the buffer, so AddressSanitizer is satisfied at any length. */
static int find_sse2_filter(const uint8_t *s, uint64_t n, const uint8_t *nd, uint64_t m) {
    if (m > n) return 0;
    uint64_t i = 0, last = n - m;
    __m128i f0 = _mm_set1_epi8((char)nd[0]);
    __m128i f1 = _mm_set1_epi8((char)nd[1]);
    for (; i + 32 <= last + 1; i += 32) {
        __m128i a0 = _mm_loadu_si128((const __m128i *)(s + i));
        __m128i b0 = _mm_loadu_si128((const __m128i *)(s + i + 1));
        __m128i a1 = _mm_loadu_si128((const __m128i *)(s + i + 16));
        __m128i b1 = _mm_loadu_si128((const __m128i *)(s + i + 17));
        unsigned m0 = (unsigned)_mm_movemask_epi8(_mm_and_si128(_mm_cmpeq_epi8(a0, f0), _mm_cmpeq_epi8(b0, f1)));
        unsigned m1 = (unsigned)_mm_movemask_epi8(_mm_and_si128(_mm_cmpeq_epi8(a1, f0), _mm_cmpeq_epi8(b1, f1)));
        while (m0) {
            unsigned k = 0;
            while (!(m0 & (1u << k))) k++;
            if (memcmp(s + i + k, nd, m) == 0) return 1;
            m0 = m0 & (m0 - 1);
        }
        while (m1) {
            unsigned k = 0;
            while (!(m1 & (1u << k))) k++;
            if (memcmp(s + i + 16 + k, nd, m) == 0) return 1;
            m1 = m1 & (m1 - 1);
        }
    }
    for (; i <= last; i++) {
        if (s[i] == nd[0] && memcmp(s + i, nd, m) == 0) return 1;
    }
    return 0;
}

typedef struct { uint64_t total, letters, spaces, lines; } class_out;

static class_out classify_scalar(const uint8_t *s, uint64_t n) {
    class_out o = {0, 0, 0, 0};
    for (uint64_t i = 0; i < n; i++) {
        uint8_t c = s[i];
        o.total += c;
        if (c >= 97 && c <= 122) o.letters++;
        if (c == 32) o.spaces++;
        if (c == 10) o.lines++;
    }
    return o;
}

static class_out classify_sse2(const uint8_t *s, uint64_t n) {
    class_out o = {0, 0, 0, 0};
    __m128i zero = _mm_setzero_si128();
    __m128i lo = _mm_set1_epi8(97), hi = _mm_set1_epi8(122);
    __m128i sp = _mm_set1_epi8(32), nl = _mm_set1_epi8(10);
    __m128i acc = zero;
    uint64_t i = 0;
    for (; i + 16 <= n; i += 16) {
        __m128i v = _mm_loadu_si128((const __m128i *)(s + i));
        __m128i ge = _mm_cmpeq_epi8(_mm_max_epu8(v, lo), v);
        __m128i le = _mm_cmpeq_epi8(_mm_min_epu8(v, hi), v);
        acc = _mm_add_epi64(acc, _mm_sad_epu8(v, zero));
        o.letters += (uint64_t)__builtin_popcount((unsigned)_mm_movemask_epi8(_mm_and_si128(ge, le)));
        o.spaces += (uint64_t)__builtin_popcount((unsigned)_mm_movemask_epi8(_mm_cmpeq_epi8(v, sp)));
        o.lines += (uint64_t)__builtin_popcount((unsigned)_mm_movemask_epi8(_mm_cmpeq_epi8(v, nl)));
    }
    acc = _mm_add_epi64(acc, _mm_srli_si128(acc, 8));
    o.total = (uint64_t)_mm_cvtsi128_si64(acc);
    for (; i < n; i++) {
        uint8_t c = s[i];
        o.total += c;
        if (c >= 97 && c <= 122) o.letters++;
        if (c == 32) o.spaces++;
        if (c == 10) o.lines++;
    }
    return o;
}

int main(void) {
    static const uint8_t needle[8] = {'z', 'z', 'z', 'z', 'z', 'z', 'z', 'z'};
    uint8_t *buf = make_buffer();
    double t[RUNS];
    volatile int sink = 0;

    struct { const char *name; find_fn fn; } finders[] = {
        {"naive memcmp per byte", find_naive},
        {"memchr first byte", find_memchr},
        {"memmem", find_memmem},
        {"sse2 two byte filter", find_sse2_filter},
    };
    printf("find, %u MiB, 8 byte absent needle\n", BYTES / (1024 * 1024));
    for (size_t k = 0; k < sizeof finders / sizeof finders[0]; k++) {
        for (int r = 0; r < RUNS; r++) {
            double t0 = now();
            sink += finders[k].fn(buf, BYTES, needle, 8);
            t[r] = (now() - t0) * 1e3;
        }
        printf("  %-24s %7.1f ms  %6.0f MiB/s\n", finders[k].name, median(t),
               mib_per_s(BYTES, median(t)));
    }

    struct { const char *name; class_out (*fn)(const uint8_t *, uint64_t); } classes[] = {
        {"scalar", classify_scalar},
        {"sse2", classify_sse2},
    };
    printf("classify, %u MiB\n", BYTES / (1024 * 1024));
    class_out a = classify_scalar(buf, BYTES), b = classify_sse2(buf, BYTES);
    if (a.letters != b.letters || a.spaces != b.spaces || a.lines != b.lines || a.total != b.total) {
        printf("  classify mismatch, the two rows are not the same work\n");
        return 1;
    }
    for (size_t k = 0; k < sizeof classes / sizeof classes[0]; k++) {
        for (int r = 0; r < RUNS; r++) {
            double t0 = now();
            class_out o = classes[k].fn(buf, BYTES);
            sink += (int)o.total;
            t[r] = (now() - t0) * 1e3;
        }
        printf("  %-24s %7.1f ms  %6.0f MiB/s\n", classes[k].name, median(t),
               mib_per_s(BYTES, median(t)));
    }
    printf("isa at build: %s\n",
#if defined(__AVX2__)
           "avx2"
#elif defined(__AVX__)
           "avx"
#elif defined(__SSE2__)
           "sse2, the x86-64 baseline"
#else
           "none"
#endif
    );
    free(buf);
    return sink & 1;
}
