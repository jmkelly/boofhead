#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

#define N 3000000
#define PASSES 32

typedef struct {
    int64_t x;
    int64_t y;
} P;

int main(void) {
    P *v = (P *)malloc((size_t)N * sizeof(*v));
    int64_t acc = 0;
    uint64_t i;
    uint64_t p;

    if (!v) {
        fputs("bench: out of memory\n", stderr);
        return 101;
    }
    for (i = 0; i < N; i++) {
        v[i].x = (int64_t)i;
        v[i].y = (int64_t)((i * UINT64_C(2654435761)) % 1000003);
    }
    for (p = 0; p < PASSES; p++) {
        uint64_t k = 0;
        if (p % 2 == 0) {
            while (k < N) {
                acc += v[k].x;
                k += 1;
            }
        } else {
            while (k < N) {
                acc += v[k].y;
                k += 13;
            }
        }
    }
    free(v);
    printf("array_access acc=%lld n=%d passes=%d\n", (long long)acc, N, PASSES);
    return 0;
}
