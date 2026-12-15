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
#include <stdarg.h>

#ifndef ssize_t
typedef intptr_t ssize_t;
#endif
#ifndef pid_t
typedef int pid_t;
#endif
#undef EWOULDBLOCK
#define EWOULDBLOCK EAGAIN
#undef ETIMEDOUT
#define ETIMEDOUT 110
#ifndef S_ISREG
#define S_ISREG(m) (((m) & _S_IFMT) == _S_IFREG)
#define S_ISDIR(m) (((m) & _S_IFMT) == _S_IFDIR)
#define S_ISFIFO(m) (((m) & _S_IFMT) == _S_IFIFO)
#endif

static inline int boofhead_win_errno(unsigned long e) {
    switch (e) {
    case ERROR_FILE_NOT_FOUND:
    case ERROR_PATH_NOT_FOUND:
    case ERROR_INVALID_NAME:
        return ENOENT;
    case ERROR_ACCESS_DENIED:
        return EACCES;
    case ERROR_ALREADY_EXISTS:
    case ERROR_FILE_EXISTS:
        return EEXIST;
    case ERROR_BROKEN_PIPE:
    case ERROR_PIPE_NOT_CONNECTED:
        return EPIPE;
    default:
        return (int)e;
    }
}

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
#ifndef O_NONBLOCK
#define O_NONBLOCK 0x40000000
#endif
#ifndef F_GETFL
#define F_GETFL 3
#define F_SETFL 4
#endif

#define BOOFHEAD_WIN_MAX_FD 4096
static unsigned char boofhead_win_nonblock[BOOFHEAD_WIN_MAX_FD];

static inline int boofhead_win_fcntl3(int fd, int cmd, int arg) {
    if (fd < 0 || fd >= BOOFHEAD_WIN_MAX_FD) {
        errno = EBADF;
        return -1;
    }
    if (cmd == F_GETFL) {
        return boofhead_win_nonblock[fd] ? O_NONBLOCK : 0;
    }
    if (cmd == F_SETFL) {
        boofhead_win_nonblock[fd] = (unsigned char)((arg & O_NONBLOCK) != 0);
        return 0;
    }
    errno = EINVAL;
    return -1;
}
static inline int fcntl(int fd, int cmd, ...) {
    va_list ap;
    int arg = 0;
    if (cmd == F_SETFL) {
        va_start(ap, cmd);
        arg = va_arg(ap, int);
        va_end(ap);
    }
    return boofhead_win_fcntl3(fd, cmd, arg);
}

static inline int boofhead_win_is_nonblock(int fd) {
    return fd >= 0 && fd < BOOFHEAD_WIN_MAX_FD && boofhead_win_nonblock[fd];
}

static inline int boofhead_win_open(const char *path, int flags, ...) {
    int fd;
    int nonblock = flags & O_NONBLOCK;
    if (strcmp(path, "/dev/null") == 0) path = "NUL";
    if (strncmp(path, "\\\\.\\pipe\\", 9) == 0) {
        DWORD access = (flags & O_WRONLY) ? GENERIC_WRITE : GENERIC_READ;
        HANDLE h = CreateFileA(path, access, 0, NULL, OPEN_EXISTING, 0, NULL);
        if (h == INVALID_HANDLE_VALUE) {
            DWORD e = GetLastError();
            if (e == ERROR_PIPE_BUSY &&
                WaitNamedPipeA(path, 1000)) {
                h = CreateFileA(path, access, 0, NULL, OPEN_EXISTING, 0, NULL);
            }
        }
        if (h == INVALID_HANDLE_VALUE) {
            errno = boofhead_win_errno(GetLastError());
            return -1;
        }
        fd = _open_osfhandle((intptr_t)h, _O_BINARY |
                             ((flags & O_WRONLY) ? _O_WRONLY : _O_RDONLY));
        if (fd < 0) {
            CloseHandle(h);
            return -1;
        }
        if (fd < BOOFHEAD_WIN_MAX_FD && nonblock)
            boofhead_win_nonblock[fd] = 1;
        return fd;
    }
    fd = _open(path, (flags & ~O_NONBLOCK) | _O_BINARY,
               _S_IREAD | _S_IWRITE);
    if (fd >= 0 && fd < BOOFHEAD_WIN_MAX_FD && nonblock)
        boofhead_win_nonblock[fd] = 1;
    return fd;
}
static inline ssize_t boofhead_win_read(int fd, void *buf, size_t n) {
    unsigned int want = n > 0x7fffffffu ? 0x7fffffffu : (unsigned int)n;
    if (boofhead_win_is_nonblock(fd)) {
        HANDLE h = (HANDLE)_get_osfhandle(fd);
        if (h != INVALID_HANDLE_VALUE && GetFileType(h) == FILE_TYPE_PIPE) {
            DWORD avail = 0;
            if (PeekNamedPipe(h, NULL, 0, NULL, &avail, NULL)) {
                if (avail == 0) {
                    errno = EAGAIN;
                    return -1;
                }
                if (want > avail) want = avail;
            } else {
                DWORD e = GetLastError();
                if (e == ERROR_BROKEN_PIPE || e == ERROR_PIPE_NOT_CONNECTED ||
                    e == ERROR_NO_DATA) {
                    return 0;
                }
                errno = boofhead_win_errno(e);
                return -1;
            }
        }
    }
    {
        int r = _read(fd, buf, want);
        return r < 0 ? -1 : (ssize_t)r;
    }
}
static inline ssize_t boofhead_win_write(int fd, const void *buf, size_t n) {
    unsigned int want = n > 0x7fffffffu ? 0x7fffffffu : (unsigned int)n;
    int r = _write(fd, buf, want);
    return r < 0 ? -1 : (ssize_t)r;
}
static inline int boofhead_win_fstat(int fd, struct stat *st) {
    int r = _fstat64i32(fd, (struct _stat64i32 *)st);
    if (r == 0) {
        HANDLE h = (HANDLE)_get_osfhandle(fd);
        if (h != INVALID_HANDLE_VALUE && GetFileType(h) == FILE_TYPE_PIPE)
            st->st_mode = (unsigned short)((st->st_mode & ~_S_IFMT) | _S_IFIFO);
    }
    return r;
}
static inline int boofhead_win_stat(const char *path, struct stat *st) {
    if (strncmp(path, "\\\\.\\pipe\\", 9) == 0) {
        memset(st, 0, sizeof(*st));
        st->st_mode = _S_IFIFO | _S_IREAD | _S_IWRITE;
        st->st_dev = 1;
        st->st_ino = 1;
        return 0;
    }
    return _stat64i32(path, (struct _stat64i32 *)st);
}
/* MSVC has no GNU aligned attribute. */
#ifndef __attribute__
#define __attribute__(x)
#endif

/* GCC builtin used by the runtime's stack-limit guard. On Windows fibers
 * the task stack limit is 0, so the compared value never fires; the symbol
 * only has to link. Level is always 0 at the single call site. */
static inline void *__builtin_frame_address(unsigned int level) {
    (void)level;
    return _AddressOfReturnAddress();
}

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
static inline int pthread_join(pthread_t t, void **ret) {
    DWORD code = 0;
    (void)ret;
    WaitForSingleObject(t, INFINITE);
    GetExitCodeThread(t, &code);
    CloseHandle(t);
    return 0;
}
typedef struct { void *stackaddr; size_t stacksize; } pthread_attr_t;
static inline pthread_t pthread_self(void) {
    return GetCurrentThread();
}
static inline int pthread_getattr_np(pthread_t t, pthread_attr_t *a) {
    (void)t;
    if (a) { a->stackaddr = NULL; a->stacksize = 0; }
    return -1;
}
static inline int pthread_attr_getstack(const pthread_attr_t *a, void **addr,
                                        size_t *size) {
    if (a) { *addr = a->stackaddr; *size = a->stacksize; }
    return 0;
}
static inline int pthread_attr_destroy(pthread_attr_t *a) {
    (void)a;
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
 * real entry point so stdio is switched to binary before any program code.
 * cc_win defines BOOFHEAD_WIN_RUNTIME_TU for the runtime-only split TU,
 * which has no program main to rename and must not gain a second wrapper. */
#ifndef BOOFHEAD_WIN_RUNTIME_TU
int boofhead_win_native_main(int argc, char **argv);
int main(int argc, char **argv) {
    (void)_setmode(_fileno(stdin), _O_BINARY);
    (void)_setmode(_fileno(stdout), _O_BINARY);
    (void)_setmode(_fileno(stderr), _O_BINARY);
    return boofhead_win_native_main(argc, argv);
}
#define main boofhead_win_native_main
#endif
/* Keep the POSIX names last. */
#define open boofhead_win_open
#define read boofhead_win_read
#define write boofhead_win_write
#define close _close
#define fstat(fd, st) boofhead_win_fstat((fd), (st))
#define stat(path, st) boofhead_win_stat((path), (st))

#endif
