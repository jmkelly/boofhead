/* S2 probe: the SSE2 two byte filter against an AVX2 clone behind dispatch.
 *
 *   cc -std=gnu11 -O2 -o /tmp/simd-avx2 bench/simd/avx2.c
 *   /tmp/simd-avx2
 *   qemu-x86_64-static -cpu Haswell-noTSX /tmp/simd-avx2
 *
 * The buffer is the one bench/string_scan and bench/simd/probe.c generate, with
 * no needle planted: 32 MiB, the same 8 byte absent needle. The AVX2 clone is
 * compiled with a target attribute, not -march, and the wrapper chooses it only
 * when __builtin_cpu_supports("avx2") says so. Both filters keep every load
 * inside the buffer and settle candidates with memcmp.
 */
#include <immintrin.h>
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

static int find_sse2_filter(const uint8_t *s, uint64_t n, const uint8_t *nd,
                            uint64_t m) {
    if (m > n) return 0;
    uint64_t i = 0, last = n - m;
    __m128i f0 = _mm_set1_epi8((char)nd[0]);
    __m128i f1 = _mm_set1_epi8((char)nd[1]);
    for (; i + 32 <= last + 1; i += 32) {
        __m128i a0 = _mm_loadu_si128((const __m128i *)(s + i));
        __m128i b0 = _mm_loadu_si128((const __m128i *)(s + i + 1));
        __m128i a1 = _mm_loadu_si128((const __m128i *)(s + i + 16));
        __m128i b1 = _mm_loadu_si128((const __m128i *)(s + i + 17));
        unsigned m0 = (unsigned)_mm_movemask_epi8(
            _mm_and_si128(_mm_cmpeq_epi8(a0, f0), _mm_cmpeq_epi8(b0, f1)));
        unsigned m1 = (unsigned)_mm_movemask_epi8(
            _mm_and_si128(_mm_cmpeq_epi8(a1, f0), _mm_cmpeq_epi8(b1, f1)));
        while (m0) {
            unsigned k = (unsigned)__builtin_ctz(m0);
            if (memcmp(s + i + k, nd, (size_t)m) == 0) return 1;
            m0 &= m0 - 1;
        }
        while (m1) {
            unsigned k = (unsigned)__builtin_ctz(m1);
            if (memcmp(s + i + 16 + k, nd, (size_t)m) == 0) return 1;
            m1 &= m1 - 1;
        }
    }
    for (; i <= last; i++) {
        if (s[i] == nd[0] && memcmp(s + i, nd, (size_t)m) == 0) return 1;
    }
    return 0;
}

__attribute__((target("avx2")))
static int find_avx2_filter(const uint8_t *s, uint64_t n, const uint8_t *nd,
                            uint64_t m) {
    if (m > n) return 0;
    uint64_t i = 0, last = n - m;
    __m256i f0 = _mm256_set1_epi8((char)nd[0]);
    __m256i f1 = _mm256_set1_epi8((char)nd[1]);
    for (; i + 32 <= last + 1; i += 32) {
        __m256i a = _mm256_loadu_si256((const __m256i *)(s + i));
        __m256i b = _mm256_loadu_si256((const __m256i *)(s + i + 1));
        unsigned mask = (unsigned)_mm256_movemask_epi8(
            _mm256_and_si256(_mm256_cmpeq_epi8(a, f0), _mm256_cmpeq_epi8(b, f1)));
        while (mask) {
            unsigned k = (unsigned)__builtin_ctz(mask);
            if (memcmp(s + i + k, nd, (size_t)m) == 0) return 1;
            mask &= mask - 1;
        }
    }
    for (; i <= last; i++) {
        if (s[i] == nd[0] && memcmp(s + i, nd, (size_t)m) == 0) return 1;
    }
    return 0;
}

static int find_dispatched(const uint8_t *s, uint64_t n, const uint8_t *nd,
                           uint64_t m) {
    if (__builtin_cpu_supports("avx2")) return find_avx2_filter(s, n, nd, m);
    return find_sse2_filter(s, n, nd, m);
}

static int check_agreement(void) {
    static const char hay[] = "the quick brown fox jumps over the lazy dog";
    static const char needle[] = "lazy";
    if (find_sse2_filter((const uint8_t *)hay, sizeof hay - 1,
                         (const uint8_t *)needle, sizeof needle - 1) != 1) return 0;
    if (find_dispatched((const uint8_t *)hay, sizeof hay - 1,
                        (const uint8_t *)needle, sizeof needle - 1) != 1) return 0;
    if (find_sse2_filter((const uint8_t *)hay, sizeof hay - 1,
                         (const uint8_t *)"zzzz", 4) != 0) return 0;
    if (find_dispatched((const uint8_t *)hay, sizeof hay - 1,
                        (const uint8_t *)"zzzz", 4) != 0) return 0;
    return 1;
}

int main(void) {
    static const uint8_t needle[8] = {'z', 'z', 'z', 'z', 'z', 'z', 'z', 'z'};
    uint8_t *buf = make_buffer();
    double t[RUNS];
    volatile int sink = 0;

    if (!check_agreement()) {
        fprintf(stderr, "sse2 and dispatched filters disagree\n");
        return 1;
    }

    struct { const char *name; find_fn fn; } finders[] = {
        {"sse2 filter", find_sse2_filter},
        {"avx2 dispatched", find_dispatched},
    };
    printf("find, %u MiB, 8 byte absent needle, avx2 dispatch %s\n",
           BYTES / (1024 * 1024),
           __builtin_cpu_supports("avx2") ? "yes" : "no");
    for (size_t k = 0; k < sizeof finders / sizeof finders[0]; k++) {
        for (int r = 0; r < RUNS; r++) {
            double t0 = now();
            sink += finders[k].fn(buf, BYTES, needle, 8);
            t[r] = (now() - t0) * 1e3;
        }
        double med = median(t), best = t[0];
        for (int r = 1; r < RUNS; r++) {
            if (t[r] < best) best = t[r];
        }
        printf("  %-18s %7.1f ms  %6.0f MiB/s  best %6.1f ms  spread %3.0f%%\n",
               finders[k].name, med, mib_per_s(BYTES, med), best,
               (t[RUNS - 1] - best) / med * 100);
    }
    free(buf);
    return sink & 1;
}
