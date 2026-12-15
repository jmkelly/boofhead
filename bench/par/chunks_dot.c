#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

#define N 2097152ULL
#define REPS 100ULL
#define GRAIN 131072ULL
#define NCHUNKS (N / GRAIN)

int main(void) {
  double *a = malloc((size_t)N * sizeof(double));
  double *b = malloc((size_t)N * sizeof(double));
  double *parts = malloc((size_t)NCHUNKS * sizeof(double));
  if (!a || !b || !parts) {
    fputs("oom\n", stderr);
    return 101;
  }
  for (uint64_t i = 0; i < N; i++) {
    double k = (double)(i & 1023ULL) * 0.001 - 0.5;
    a[i] = k;
    b[i] = k * 0.5 + 0.25;
  }
  double total = 0.0;
  for (uint64_t r = 0; r < REPS; r++) {
#pragma omp parallel for schedule(static)
    for (uint64_t j = 0; j < NCHUNKS; j++) {
      uint64_t lo = j * GRAIN;
      uint64_t hi = lo + GRAIN;
      double s = 0.0;
      for (uint64_t i = lo; i < hi; i++) s += a[i] * b[i];
      parts[j] = s;
    }
    double s = 0.0;
    for (uint64_t j = 0; j < NCHUNKS; j++) s += parts[j];
    total += s;
  }
  int64_t check = (int64_t)(total * 1000.0);
  printf("check=%lld\n", (long long)check);
  free(a);
  free(b);
  free(parts);
  return 0;
}
