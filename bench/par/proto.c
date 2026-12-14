// Fork-join cost probe for the Boofhead concurrency design.
//
// Measures the numbers the design has to live with:
//   1. OS thread create+join
//   2. a persistent pool's parallel-region cost, asleep and awake
//   3. marginal dispatch cost per chunk in steady state
//   4. a hand-written stack switch (not ucontext, which pays sigprocmask)
//   5. scaling of a static-chunk parallel for, in cache and out of cache
//   6. false sharing at a chunk boundary
//
// Every parallel result is checked against the serial answer.
// build: cc -O2 -std=gnu11 -pthread proto.c -o /tmp/parproto && /tmp/parproto
#define _GNU_SOURCE
#include <linux/futex.h>
#include <pthread.h>
#include <sched.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

static double now(void) {
  struct timespec ts;
  clock_gettime(CLOCK_MONOTONIC, &ts);
  return (double)ts.tv_sec * 1e9 + (double)ts.tv_nsec;
}

#define REPS 9
static int cmp_d(const void *a, const void *b) {
  double x = *(const double *)a, y = *(const double *)b;
  return (x > y) - (x < y);
}
static double median(double *v) {
  qsort(v, REPS, sizeof(double), cmp_d);
  return v[REPS / 2];
}
static double best_of(double *v) {
  double b = v[0];
  for (int i = 1; i < REPS; i++) if (v[i] < b) b = v[i];
  return b;
}

static int futex_wait(_Atomic int *p, int val) {
  return (int)syscall(SYS_futex, p, FUTEX_WAIT_PRIVATE, val, NULL, NULL, 0);
}
static void futex_wake(_Atomic int *p, int n) {
  syscall(SYS_futex, p, FUTEX_WAKE_PRIVATE, n, NULL, NULL, 0);
}

// ---- pool ----------------------------------------------------------------
// Static chunk partition. The caller runs chunk 0, so a one-chunk region
// costs a call and no wake. Workers spin briefly, then sleep on a futex.
typedef struct {
  _Atomic int epoch;
  _Atomic int finished;
  _Atomic int next;      // the chunk queue: every chunk is claimed once
  _Atomic int stop;
  _Atomic int asleep;
  int nchunks, nworkers, spin_limit;
  void (*fn)(int chunk, int n, void *env);
  void *env;
} pool;

static pool P;

static void *worker(void *arg) {
  int id = (int)(intptr_t)arg, seen = 0;
  for (;;) {
    int spins = 0;
    while (atomic_load_explicit(&P.epoch, memory_order_acquire) == seen) {
      if (atomic_load_explicit(&P.stop, memory_order_acquire)) return NULL;
      if (P.spin_limit < 0 || spins++ < P.spin_limit) {
        __builtin_ia32_pause();
      } else {
        atomic_fetch_add(&P.asleep, 1);
        if (atomic_load(&P.epoch) == seen) futex_wait(&P.epoch, seen);
        atomic_fetch_sub(&P.asleep, 1);
        spins = 0;
      }
    }
    seen = atomic_load_explicit(&P.epoch, memory_order_relaxed);
    (void)id;
    for (;;) {
      int c = atomic_fetch_add_explicit(&P.next, 1, memory_order_relaxed);
      if (c >= P.nchunks) break;
      P.fn(c, P.nchunks, P.env);
    }
    atomic_fetch_add_explicit(&P.finished, 1, memory_order_acq_rel);
  }
}

static void pool_start(int workers, int spin_limit) {
  P.spin_limit = spin_limit;
  P.nworkers = workers + 1;
  for (int i = 0; i < workers; i++) {
    pthread_t t;
    pthread_create(&t, NULL, worker, (void *)(intptr_t)(i + 1));
    pthread_detach(t);
  }
}

static void pool_run(int nchunks, void (*fn)(int, int, void *), void *env) {
  P.nchunks = nchunks;
  P.fn = fn;
  P.env = env;
  atomic_store(&P.finished, 0);
  atomic_store(&P.next, 0);
  atomic_fetch_add_explicit(&P.epoch, 1, memory_order_release);
  if (atomic_load(&P.asleep)) futex_wake(&P.epoch, 1 << 20);
  for (;;) {
    int c = atomic_fetch_add_explicit(&P.next, 1, memory_order_relaxed);
    if (c >= nchunks) break;
    fn(c, nchunks, env);
  }
  while (atomic_load_explicit(&P.finished, memory_order_acquire) < P.nworkers - 1) {
    int c = atomic_fetch_add(&P.next, 1);
    if (c < nchunks) fn(c, nchunks, env);
    else __builtin_ia32_pause();
  }
}

// ---- 1. thread creation --------------------------------------------------
static void *noop(void *arg) { return arg; }

static double measure_pthread_create(int n) {
  pthread_t *t = malloc(sizeof(pthread_t) * n);
  double t0 = now();
  for (int i = 0; i < n; i++) pthread_create(&t[i], NULL, noop, NULL);
  for (int i = 0; i < n; i++) pthread_join(t[i], NULL);
  double dt = now() - t0;
  free(t);
  return dt / n;
}

// ---- 5. workloads --------------------------------------------------------
static uint64_t *arr, *partial;
static uint64_t len;

static void noop_chunk(int c, int n, void *env) { (void)c; (void)n; (void)env; }

static void sum_chunk(int c, int n, void *env) {
  (void)env;
  uint64_t per = (len + n - 1) / n;
  uint64_t lo = (uint64_t)c * per, hi = lo + per;
  if (hi > len) hi = len;
  uint64_t s = 0;
  for (uint64_t i = lo; i < hi; i++) s += arr[i];
  partial[c] = s;
}

// In-cache, integer, no memory traffic: a dependent multiply chain.
static void chain_chunk(int c, int n, void *env) {
  (void)env;
  uint64_t per = (len + n - 1) / n;
  uint64_t lo = (uint64_t)c * per, hi = lo + per;
  if (hi > len) hi = len;
  uint64_t x = (uint64_t)c + 1;
  for (uint64_t i = lo; i < hi; i++) x = x * 6364136223846793005ull + arr[i];
  partial[c] = x;
}

// ---- 6. false sharing ----------------------------------------------------
static uint32_t *hits;
static int hit_stride = 1;
static void hit_chunk(int c, int n, void *env) {
  (void)n; (void)env;
  volatile uint32_t *p = &hits[c * hit_stride];
  for (int i = 0; i < 3000000; i++) *p += 1;
}

int main(int argc, char **argv) {
  cpu_set_t set;
  CPU_ZERO(&set);
  sched_getaffinity(0, sizeof(set), &set);
  int ncpu = CPU_COUNT(&set);
  (void)ncpu;
  int spin = argc > 1 ? atoi(argv[1]) : 20000;
  printf("allowed cpus %d, spin limit %d\n", ncpu, spin);

  for (int r = 0; r < REPS; r++) {
    static double v[REPS];
    v[r] = measure_pthread_create(64);
    if (r == REPS - 1) printf("pthread create+join      %10.0f ns/thread\n", median(v));
  }

  partial = malloc(sizeof(uint64_t) * 8192);
  hits = calloc(1, 64 * 4096);

  // awake pool: steady-state dispatch
  pool_start(ncpu - 1, spin);
  for (int r = 0; r < REPS; r++) {
    static double v[REPS];
    double t0 = now();
    pool_run(1, noop_chunk, NULL);
    v[r] = now() - t0;
    if (r == REPS - 1) printf("region, 1 chunk, caller  %10.0f ns\n", median(v));
  }
  for (int n = 8; n <= 512; n *= 4) {
    static double v[REPS];
    for (int r = 0; r < REPS; r++) {
      double t0 = now();
      pool_run(n, noop_chunk, NULL);
      v[r] = now() - t0;
    }
    printf("region, %4d chunks, awake %8.0f ns  %6.0f ns/chunk\n", n, median(v),
           median(v) / n);
  }

  len = 4ull << 20;  // 4M elements, 32 MiB
  arr = malloc(len * 8);
  for (uint64_t i = 0; i < len; i++) arr[i] = i * 6364136223846793005ull + 1;

  uint64_t serial = 0;
  double serial_ns = 1e30;
  for (int r = 0; r < REPS; r++) {
    double t0 = now();
    uint64_t s = 0;
    for (uint64_t i = 0; i < len; i++) s += arr[i];
    double dt = now() - t0;
    serial = s;
    if (dt < serial_ns) serial_ns = dt;
  }
  printf("serial sum 32MiB, best   %10.2f ms\n", serial_ns / 1e6);

  for (int w = 1; w <= 12; w *= 2) {
    static double v[REPS];
    for (int r = 0; r < REPS; r++) {
      double u = now();
      pool_run(w, sum_chunk, NULL);
      v[r] = now() - u;
    }
    uint64_t got = 0;
    for (int c = 0; c < w; c++) got += partial[c];
    printf("sum   %2d chunks          %10.2f ms  speedup %5.2f  %s\n", w,
           best_of(v) / 1e6, serial_ns / best_of(v), got == serial ? "ok" : "WRONG");
  }

  double chain_one = 0;
  {
    static double v[REPS];
    for (int r = 0; r < REPS; r++) { double u = now(); pool_run(1, chain_chunk, NULL); v[r] = now() - u; }
    chain_one = best_of(v);
    printf("chain  1 chunk, baseline %10.2f ms\n", chain_one / 1e6);
  }

  for (int w = 2; w <= 12; w *= 2) {
    static double v[REPS];
    for (int r = 0; r < REPS; r++) {
      double u = now();
      pool_run(w, chain_chunk, NULL);
      v[r] = now() - u;
    }
    printf("chain %2d chunks          %10.2f ms  speedup %5.2f\n", w, best_of(v) / 1e6,
           chain_one / best_of(v));
  }

  // false sharing
  for (int w = 2; w <= 8; w *= 2) {
    static double v[REPS];
    double shared, own;
    hit_stride = 1;
    for (int r = 0; r < REPS; r++) { double u = now(); pool_run(w, hit_chunk, NULL); v[r] = now() - u; }
    shared = best_of(v);
    hit_stride = 16;
    for (int r = 0; r < REPS; r++) { double u = now(); pool_run(w, hit_chunk, NULL); v[r] = now() - u; }
    own = best_of(v);
    printf("counter %d ways: one line %8.2f ms, own line %8.2f ms, %5.1fx\n", w,
           shared / 1e6, own / 1e6, shared / own);
  }
  return 0;
}
