#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

#define N 8388608ULL
#define REPS 40ULL
#define GRAIN 262144ULL
#define NCHUNKS (N / GRAIN)

int main(void) {
  double *v = malloc((size_t)N * sizeof(double));
  double *parts = malloc((size_t)NCHUNKS * sizeof(double));
  if (!v || !parts) {
    fputs("oom\n", stderr);
    return 101;
  }
  for (uint64_t i = 0; i < N; i++) {
    v[i] = (double)(i & 1023ULL) * 0.001 - 0.5;
  }
  double total = 0.0;
  for (uint64_t r = 0; r < REPS; r++) {
#pragma omp parallel for schedule(static)
    for (uint64_t j = 0; j < NCHUNKS; j++) {
      uint64_t lo = j * GRAIN;
      uint64_t hi = lo + GRAIN;
      double s = 0.0;
      for (uint64_t i = lo; i < hi; i++) s += v[i];
      parts[j] = s;
    }
    double s = 0.0;
    for (uint64_t j = 0; j < NCHUNKS; j++) s += parts[j];
    total += s;
  }
  int64_t check = (int64_t)(total * 1000.0);
  printf("check=%lld\n", (long long)check);
  free(v);
  free(parts);
  return 0;
}
