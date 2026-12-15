#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

#define N 1048576ULL
#define REPS 8ULL

static uint64_t mix(uint64_t ctx, uint64_t i, uint64_t x) {
  uint64_t v = x ^ (i * 0x9e3779b97f4a7c15ULL) ^ ctx;
  for (uint64_t k = 0; k < 32; k++) {
    v = (v ^ (v >> 30)) * 0xbf58476d1ce4e5b9ULL;
    v = (v ^ (v >> 27)) * 0x94d049bb133111ebULL;
    v = v ^ (v >> 31);
  }
  return v;
}

int main(void) {
  uint64_t *v = malloc((size_t)N * sizeof(uint64_t));
  uint64_t *out = malloc((size_t)N * sizeof(uint64_t));
  if (!v || !out) {
    fputs("oom\n", stderr);
    return 101;
  }
  for (uint64_t i = 0; i < N; i++) v[i] = i * 0x9e3779b97f4a7c15ULL;
  uint64_t sum = 0;
  for (uint64_t r = 0; r < REPS; r++) {
#pragma omp parallel for schedule(static)
    for (uint64_t i = 0; i < N; i++) out[i] = mix(0x123456789abcdef0ULL, i, v[i]);
    sum += out[0] + out[N - 1];
  }
  printf("check=%llu\n", (unsigned long long)sum);
  free(v);
  free(out);
  return 0;
}
