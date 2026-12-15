#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

#define N 1048576ULL
#define REPS 12ULL

static double sigmoid(double ctx, uint64_t i, double x) {
  double z = x * ctx + (double)i * 0.0000001;
  double up = exp(z);
  double down = exp(-z);
  return up / (up + down) + 0.125 * cos(z);
}

int main(void) {
  double *v = malloc((size_t)N * sizeof(double));
  if (!v) {
    fputs("oom\n", stderr);
    return 101;
  }
  for (uint64_t i = 0; i < N; i++) {
    v[i] = (double)(i & 1023ULL) * 0.01 - 5.0;
  }
  for (uint64_t r = 0; r < REPS; r++) {
#pragma omp parallel for schedule(static)
    for (uint64_t i = 0; i < N; i++) v[i] = sigmoid(1.37, i, v[i]);
  }
  double sum = 0.0;
  for (uint64_t i = 0; i < N; i++) sum += v[i];
  int64_t check = (int64_t)(sum * 1000.0);
  printf("check=%lld\n", (long long)check);
  free(v);
  return 0;
}
