// Two runtime costs the Boofhead concurrency design turns on.
//
// 1. A stack switch for a stackful task, hand written, against ucontext
//    (glibc's swapcontext calls sigprocmask, so it is not the floor).
// 2. Allocating from one shared region with an atomic bump, against a
//    per-task bump that only takes a 64 KiB slab occasionally.
//
// build: cc -O2 -std=gnu11 -pthread micro.c -o /tmp/parmicro && /tmp/parmicro
#define _GNU_SOURCE
#include <pthread.h>
#include <sched.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <ucontext.h>

static double now(void) {
  struct timespec ts;
  clock_gettime(CLOCK_MONOTONIC, &ts);
  return (double)ts.tv_sec * 1e9 + (double)ts.tv_nsec;
}

// ---- stack switch --------------------------------------------------------
// A coroutine stack whose saved frame points at `co_resume`. The switch saves
// six callee-saved registers and swaps rsp, which is the whole task switch.
static void *main_sp, *co_sp;
static char *stack;
static int switches;

extern void boofhead_switch(void **save, void *to);

__attribute__((noinline)) static void co_switch(void) { boofhead_switch(&main_sp, co_sp); }

static void co_body(void) {
  for (;;) {
    switches++;
    boofhead_switch(&co_sp, main_sp);  // save the coroutine, resume main
  }
}

static void start_co(void) {
  uint64_t *sp = (uint64_t *)(stack + 65536);
  *--sp = 0;                             // alignment padding
  *--sp = (uint64_t)(uintptr_t)co_body;  // the ret target
  for (int i = 0; i < 6; i++) *--sp = 0; // rbp, rbx, r12-r15
  co_sp = sp;
}

static double measure_hand_switch(int n) {
  switches = 0;
  start_co();
  double t0 = now();
  for (int i = 0; i < n; i++) co_switch();
  return (now() - t0) / n;
}

// ucontext, for the comparison
static ucontext_t mctx, cctx;
static void uco_body(void) {
  for (;;) swapcontext(&cctx, &mctx);
}
static double measure_ucontext(int n) {
  getcontext(&cctx);
  cctx.uc_stack.ss_sp = stack;
  cctx.uc_stack.ss_size = 65536;
  cctx.uc_link = &mctx;
  makecontext(&cctx, uco_body, 0);
  double t0 = now();
  for (int i = 0; i < n; i++) swapcontext(&mctx, &cctx);
  return (now() - t0) / n;
}

// ---- allocation ----------------------------------------------------------
#define SLAB (64 * 1024)
static _Atomic(uintptr_t) shared_bump;
static char *shared_end;

static void *alloc_shared(size_t n) {
  char *p = (char *)atomic_fetch_add_explicit(&shared_bump, n, memory_order_relaxed);
  return p;
}

static void *alloc_tlab(size_t n) {
  static __thread char *bump;
  if (bump == NULL) bump = (char *)atomic_fetch_add_explicit(&shared_bump, SLAB, memory_order_relaxed);
  void *p = bump;
  bump += n;
  return p;
}

typedef struct {
  int iters;
  int mode;
} job;

static void *alloc_worker(void *arg) {
  job *j = arg;
  uint64_t sum = 0;
  for (int i = 0; i < j->iters; i++) {
    char *p = j->mode ? alloc_tlab(32) : alloc_shared(32);
    sum += (uintptr_t)p;
  }
  return (void *)(uintptr_t)sum;
}

static double measure_alloc(int threads, int mode, int iters) {
  pthread_t t[24];
  job j = {iters, mode};
  double t0 = now();
  for (int i = 0; i < threads; i++) pthread_create(&t[i], NULL, alloc_worker, &j);
  for (int i = 0; i < threads; i++) pthread_join(t[i], NULL);
  return (now() - t0) / (double)iters / threads;
}

int main(void) {
  stack = aligned_alloc(16, 1 << 20);
  static double v[9];
  for (int r = 0; r < 9; r++) v[r] = measure_hand_switch(200000);
  for (int i = 0; i < 9; i++) for (int j = i + 1; j < 9; j++) if (v[j] < v[i]) { double x = v[i]; v[i] = v[j]; v[j] = x; }
  printf("hand stack switch      %8.1f ns\n", v[4]);
  for (int r = 0; r < 9; r++) v[r] = measure_ucontext(20000);
  for (int i = 0; i < 9; i++) for (int j = i + 1; j < 9; j++) if (v[j] < v[i]) { double x = v[i]; v[i] = v[j]; v[j] = x; }
  printf("ucontext swapcontext   %8.1f ns\n", v[4]);


  // 64 MiB of arena, reused: bump only
  char *arena = malloc(256ull << 20);
  for (int th = 1; th <= 8; th *= 2) {
    shared_bump = (uintptr_t)arena;
    shared_end = arena + (256ull << 20);
    double s = measure_alloc(th, 0, 400000);
    shared_bump = (uintptr_t)arena;
    printf("alloc atomic bump, %d thread%s  %8.1f ns/alloc aggregate\n", th, th > 1 ? "s" : " ", s);
    shared_bump = (uintptr_t)arena;
    double t = measure_alloc(th, 1, 400000);
    printf("alloc tlab 64KiB,  %d thread%s  %8.1f ns/alloc aggregate\n", th, th > 1 ? "s" : " ", t);
  }
  (void)shared_end;
  return 0;
}
