#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

#define N 1048576ULL
#define REPS 20ULL
#define GRAIN 1024ULL
#define NCHUNKS (N / GRAIN)

static uint64_t block(const uint64_t *data, uint64_t lo, uint64_t hi) {
  uint64_t *tmp = malloc((size_t)GRAIN * sizeof(uint64_t));
  if (!tmp) {
    fputs("oom\n", stderr);
    exit(101);
  }
  uint64_t len = 0;
  for (uint64_t i = lo; i < hi; i++) tmp[len++] = data[i] * 3 + i;
  uint64_t s = 0;
  for (uint64_t k = 0; k < len; k++) {
    uint64_t x = tmp[k] ^ (k * 0x9e3779b97f4a7c15ULL);
    for (uint64_t h = 0; h < 8; h++) {
      x = (x ^ (x >> 30)) * 0xbf58476d1ce4e5b9ULL;
      x = (x ^ (x >> 27)) * 0x94d049bb133111ebULL;
      x = x ^ (x >> 31);
    }
    s += x;
  }
  free(tmp);
  return s;
}

int main(void) {
  uint64_t *v = malloc((size_t)N * sizeof(uint64_t));
  uint64_t *parts = malloc((size_t)NCHUNKS * sizeof(uint64_t));
  if (!v || !parts) {
    fputs("oom\n", stderr);
    return 101;
  }
  for (uint64_t i = 0; i < N; i++) v[i] = i * 0x9e3779b97f4a7c15ULL;
  uint64_t total = 0;
  for (uint64_t r = 0; r < REPS; r++) {
#pragma omp parallel for schedule(static)
    for (uint64_t j = 0; j < NCHUNKS; j++) {
      uint64_t lo = j * GRAIN;
      parts[j] = block(v, lo, lo + GRAIN);
    }
    uint64_t s = 0;
    for (uint64_t j = 0; j < NCHUNKS; j++) s += parts[j];
    total += s;
  }
  printf("check=%llu\n", (unsigned long long)total);
  free(v);
  free(parts);
  return 0;
}
