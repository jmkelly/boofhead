#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

#define N 1048576ULL
#define REPS 10ULL
#define GRAIN 32768ULL

static double wave(double ctx, uint64_t i, double x) {
  double t = x * ctx + (double)i * 0.000001;
  double a = sin(t) + cos(t * 0.5);
  double b = sin(t * 1.5) + cos(t * 2.0);
  double c = sin(t * 0.25) + cos(t * 3.0);
  return a + 0.5 * b + 0.25 * c;
}

int main(void) {
  double *v = malloc((size_t)N * sizeof(double));
  double *out = malloc((size_t)N * sizeof(double));
  if (!v || !out) {
    fputs("oom\n", stderr);
    return 101;
  }
  for (uint64_t i = 0; i < N; i++) {
    v[i] = (double)(i & 1023ULL) * 0.01 - 5.0;
  }
  double sum = 0.0;
  for (uint64_t r = 0; r < REPS; r++) {
#pragma omp parallel for schedule(static)
    for (uint64_t i = 0; i < N; i++) out[i] = wave(1.37, i, v[i]);
    sum += out[0] + out[N - 1];
  }
  int64_t check = (int64_t)(sum * 1000.0);
  printf("check=%lld\n", (long long)check);
  free(v);
  free(out);
  return 0;
}
