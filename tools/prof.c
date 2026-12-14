/* A SIGPROF sampling profiler with a frame-pointer backtrace. Linked into one
   binary at a time, it costs nothing else. Build it with the program it measures:

     cc -O2 -g -no-pie -fno-omit-frame-pointer -fno-strict-aliasing -lm \
        -o /tmp/prof-bin emitted.c tools/prof.c
     BOOFHEAD_PROF_OUT=/tmp/prof.txt /tmp/prof-bin check selfhost/main.bh
     python3 tools/prof.py /tmp/prof-bin /tmp/prof.txt

   At exit it writes one line per sample: the interrupted RIP, then up to six return
   addresses from the frame chain. tools/prof.py turns the first into the symbol and
   the offset that is hot. This is the only sampler available here: there is no perf
   and no ptrace attach permission on this host. */
#define _GNU_SOURCE
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/time.h>
#include <ucontext.h>

#define MAX_SAMPLES 400000
#define DEPTH 6
static unsigned long samples[MAX_SAMPLES][DEPTH + 1];
static volatile unsigned long count;

static void on_prof(int sig, siginfo_t *info, void *ctx) {
  (void)sig;
  (void)info;
  ucontext_t *uc = (ucontext_t *)ctx;
  unsigned long n = count;
  if (n >= MAX_SAMPLES) return;
  unsigned long *row = samples[n];
  row[0] = (unsigned long)uc->uc_mcontext.gregs[REG_RIP];
  unsigned long fp = (unsigned long)uc->uc_mcontext.gregs[REG_RBP];
  for (int i = 1; i <= DEPTH; i++) {
    if (fp < 0x1000 || (fp & 7) || fp > 0x7fffffffffffUL) break;
    unsigned long next = *(unsigned long *)fp;
    unsigned long ret = *(unsigned long *)(fp + 8);
    if (ret < 0x1000 || ret > 0x7fffffffffffUL) break;
    row[i] = ret;
    if (next <= fp) break;
    fp = next;
  }
  count = n + 1;
}

__attribute__((constructor)) static void start_prof(void) {
  struct sigaction sa;
  memset(&sa, 0, sizeof sa);
  sa.sa_sigaction = on_prof;
  sa.sa_flags = SA_SIGINFO | SA_RESTART;
  sigaction(SIGPROF, &sa, 0);
  struct itimerval it;
  it.it_interval.tv_sec = 0;
  it.it_interval.tv_usec = 500;
  it.it_value = it.it_interval;
  setitimer(ITIMER_PROF, &it, 0);
}

__attribute__((destructor)) static void dump_prof(void) {
  struct itimerval zero;
  memset(&zero, 0, sizeof zero);
  setitimer(ITIMER_PROF, &zero, 0);
  const char *path = getenv("BOOFHEAD_PROF_OUT");
  if (!path) path = "/tmp/boofhead-prof.samples";
  FILE *f = fopen(path, "w");
  if (!f) return;
  for (unsigned long i = 0; i < count; i++) {
    unsigned long *row = samples[i];
    for (int j = 0; j <= DEPTH; j++) {
      if (!row[j]) break;
      fprintf(f, "%lx%c", row[j], j == DEPTH || !row[j + 1] ? '\n' : ' ');
    }
  }
  fclose(f);
}
