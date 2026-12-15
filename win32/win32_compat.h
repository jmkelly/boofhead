/* Windows compatibility shim for the Boofhead C runtime.
 *
 * The runtime is written against POSIX/GNU C. This header is force-included
 * (cl /FI) for the MSVC build and supplies the missing POSIX surface in terms
 * of the Windows CRT and Win32. The generated C itself stays untouched. */
#ifndef BOOFHEAD_WIN32_COMPAT_H
#define BOOFHEAD_WIN32_COMPAT_H

#ifndef _WIN32_WINNT
#define _WIN32_WINNT 0x0a00
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif

#include <windows.h>
#include <intrin.h>
#include <io.h>
#include <fcntl.h>
#include <process.h>
#include <sys/stat.h>
#include <errno.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <math.h>

#ifndef ssize_t
typedef intptr_t ssize_t;
#endif
#ifndef pid_t
typedef int pid_t;
#endif

/* The runtime asks for POSIX open()/read()/write()/close(). Use the binary
 * CRT calls so source bytes and redirected stdout are never CRLF-translated. */
#ifndef O_RDONLY
#define O_RDONLY 0x0000
#endif
#ifndef O_WRONLY
#define O_WRONLY 0x0001
#endif
#ifndef O_CREAT
#define O_CREAT 0x0100
#endif
#ifndef O_TRUNC
#define O_TRUNC 0x0200
#endif

static inline int boofhead_win_open(const char *path, int flags, ...) {
    return _open(path, flags | _O_BINARY, _S_IREAD | _S_IWRITE);
}
static inline ssize_t boofhead_win_read(int fd, void *buf, size_t n) {
    unsigned int want = n > 0x7fffffffu ? 0x7fffffffu : (unsigned int)n;
    int r = _read(fd, buf, want);
    return r < 0 ? -1 : (ssize_t)r;
}
static inline ssize_t boofhead_win_write(int fd, const void *buf, size_t n) {
    unsigned int want = n > 0x7fffffffu ? 0x7fffffffu : (unsigned int)n;
    int r = _write(fd, buf, want);
    return r < 0 ? -1 : (ssize_t)r;
}
/* MSVC has no GNU aligned attribute. */
#ifndef __attribute__
#define __attribute__(x)
#endif

/* GCC atomic fetch-add used by the par work queue. */
#ifndef __atomic_fetch_add
#define __atomic_fetch_add(ptr, value, order) \
    ((uint64_t)_InterlockedExchangeAdd64((volatile long long *)(ptr), \
                                         (long long)(value)))
#endif

/* pthread subset used by the runtime's par pool, on Win32 SRW/cond vars. */
typedef SRWLOCK pthread_mutex_t;
typedef CONDITION_VARIABLE pthread_cond_t;
typedef HANDLE pthread_t;
typedef struct { int unused; } cpu_set_t;
#define PTHREAD_MUTEX_INITIALIZER SRWLOCK_INIT
#define PTHREAD_COND_INITIALIZER CONDITION_VARIABLE_INIT

static inline int pthread_mutex_lock(pthread_mutex_t *m) {
    AcquireSRWLockExclusive(m);
    return 0;
}
static inline int pthread_mutex_unlock(pthread_mutex_t *m) {
    ReleaseSRWLockExclusive(m);
    return 0;
}
static inline int pthread_cond_wait(pthread_cond_t *c, pthread_mutex_t *m) {
    (void)SleepConditionVariableSRW(c, m, INFINITE, 0);
    return 0;
}
static inline int pthread_cond_broadcast(pthread_cond_t *c) {
    WakeAllConditionVariable(c);
    return 0;
}
static inline int pthread_create(pthread_t *t, const void *attr,
                                 void *(*fn)(void *), void *arg) {
    DWORD id = 0;
    HANDLE h;
    (void)attr;
    h = CreateThread(NULL, 0, (LPTHREAD_START_ROUTINE)fn, arg, 0, &id);
    if (!h) return (int)GetLastError();
    *t = h;
    return 0;
}
static inline int pthread_detach(pthread_t t) {
    CloseHandle(t);
    return 0;
}

/* Affinity is not exposed through sched_getaffinity here; the runtime falls
 * back to sysconf(_SC_NPROCESSORS_ONLN), which lands on this. */
#define CPU_COUNT(set) 1
static inline int sched_getaffinity(int pid, size_t size, cpu_set_t *set) {
    (void)pid; (void)size; (void)set;
    return -1;
}
#define _SC_NPROCESSORS_ONLN 1
static inline long sysconf(int name) {
    DWORD n;
    (void)name;
    n = GetActiveProcessorCount(ALL_PROCESSOR_GROUPS);
    if (n == 0) n = 1;
    return (long)n;
}

/* clock_gettime on Win32: QPC for monotonic, precise FILETIME for wall. */
#ifndef CLOCK_REALTIME
#define CLOCK_REALTIME 0
#endif
#ifndef CLOCK_MONOTONIC
#define CLOCK_MONOTONIC 1
#endif
static inline int clock_gettime(int clk, struct timespec *ts) {
    if (clk == CLOCK_MONOTONIC) {
        LARGE_INTEGER q, f;
        QueryPerformanceCounter(&q);
        QueryPerformanceFrequency(&f);
        ts->tv_sec = (time_t)(q.QuadPart / f.QuadPart);
        ts->tv_nsec = (long)(((q.QuadPart % f.QuadPart) * 1000000000LL) /
                              f.QuadPart);
        return 0;
    } else {
        FILETIME ft;
        ULARGE_INTEGER u;
        uint64_t t;
        GetSystemTimePreciseAsFileTime(&ft);
        u.LowPart = ft.dwLowDateTime;
        u.HighPart = ft.dwHighDateTime;
        t = u.QuadPart;
        if (t < 116444736000000000ULL) t = 0;
        else t -= 116444736000000000ULL;
        ts->tv_sec = (time_t)(t / 10000000ULL);
        ts->tv_nsec = (long)((t % 10000000ULL) * 100ULL);
        return 0;
    }
}

/* The generated program defines main(argc, argv); rename it and supply the
 * real entry point so stdio is switched to binary before any program code. */
int boofhead_win_native_main(int argc, char **argv);
int main(int argc, char **argv) {
    (void)_setmode(_fileno(stdin), _O_BINARY);
    (void)_setmode(_fileno(stdout), _O_BINARY);
    (void)_setmode(_fileno(stderr), _O_BINARY);
    return boofhead_win_native_main(argc, argv);
}
#define main boofhead_win_native_main
/* Keep the POSIX names last. */
#define open boofhead_win_open
#define read boofhead_win_read
#define write boofhead_win_write
#define close _close

#endif
