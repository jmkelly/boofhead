#include <stdint.h>
#include <stdio.h>

#define OUTER 40000000
#define INNER 2000000

int main(void) {
    int64_t acc = 0;
    int64_t div = 0;
    uint64_t i;
    uint64_t j;

    for (i = 0; i < OUTER; i++) {
        int64_t a = (int64_t)i;
        acc += (a * 7) % 101;
        acc += (a * 13) % 89;
    }
    for (j = 0; j < INNER; j++) {
        int64_t b = (int64_t)j + 1;
        div += (1000000000 / b) % 7;
    }
    printf("arith acc=%lld div=%lld outer=%d\n", (long long)acc, (long long)div,
           OUTER);
    return 0;
}
