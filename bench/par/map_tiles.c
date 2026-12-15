#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

#define TILE 256ULL
#define NTILES 16384ULL
#define N 4194304ULL
#define REPS 120ULL

static double tile_sum(const double *t, uint64_t i, uint64_t start) {
  double s = 0.0;
  for (uint64_t k = start; k < start + TILE; k++) s += t[k];
  return s + (double)i * 0.000000001;
}

int main(void) {
  double *v = malloc((size_t)N * sizeof(double));
  uint64_t *starts = malloc((size_t)NTILES * sizeof(uint64_t));
  double *out = malloc((size_t)NTILES * sizeof(double));
  if (!v || !starts || !out) {
    fputs("oom\n", stderr);
    return 101;
  }
  for (uint64_t i = 0; i < N; i++) {
    v[i] = (double)(i & 1023ULL) * 0.001 - 0.5;
  }
  for (uint64_t j = 0; j < NTILES; j++) starts[j] = j * TILE;
  double sum = 0.0;
  for (uint64_t r = 0; r < REPS; r++) {
#pragma omp parallel for schedule(static)
    for (uint64_t i = 0; i < NTILES; i++) {
      out[i] = tile_sum(v, i, starts[i]);
    }
    sum += out[0] + out[NTILES - 1];
  }
  int64_t check = (int64_t)(sum * 1000.0);
  printf("check=%lld\n", (long long)check);
  free(v);
  free(starts);
  free(out);
  return 0;
}
