/* poll() for synchronic CRT descriptors on Windows.
 *
 * Polls disk files as always ready, pipes through PeekNamedPipe, and waits by
 * short sleeps bounded by the timeout. Enough for the runtime's io scheduler.
 */
#ifndef BOOFHEAD_WIN32_POLL_H
#define BOOFHEAD_WIN32_POLL_H

#include <windows.h>
#include <errno.h>
#include <io.h>

#ifndef POLLIN
#define POLLIN 0x0001
#define POLLOUT 0x0004
#define POLLERR 0x0008
#define POLLHUP 0x0010
#define POLLNVAL 0x0020
#endif

struct pollfd {
    int fd;
    short events;
    short revents;
};

typedef unsigned int nfds_t;

static inline int boofhead_win_poll_ready(struct pollfd *p) {
    HANDLE h;
    DWORD type;
    p->revents = 0;
    if (p->fd < 0) return 0;
    h = (HANDLE)_get_osfhandle(p->fd);
    if (h == INVALID_HANDLE_VALUE) {
        p->revents = POLLNVAL;
        return 1;
    }
    type = GetFileType(h);
    if (type == FILE_TYPE_DISK || type == FILE_TYPE_CHAR) {
        if (p->events & POLLIN) p->revents |= POLLIN;
        if (p->events & POLLOUT) p->revents |= POLLOUT;
        return p->revents != 0;
    }
    if (type == FILE_TYPE_PIPE) {
        if (p->events & POLLIN) {
            DWORD avail = 0;
            if (PeekNamedPipe(h, NULL, 0, NULL, &avail, NULL)) {
                if (avail > 0) p->revents |= POLLIN;
            } else {
                DWORD e = GetLastError();
                if (e == ERROR_BROKEN_PIPE || e == ERROR_PIPE_NOT_CONNECTED ||
                    e == ERROR_NO_DATA) {
                    p->revents |= POLLHUP;
                } else {
                    p->revents |= POLLERR;
                }
            }
        }
        if (p->events & POLLOUT) p->revents |= POLLOUT;
        return p->revents != 0;
    }
    if (p->events & POLLIN) p->revents |= POLLIN;
    if (p->events & POLLOUT) p->revents |= POLLOUT;
    return p->revents != 0;
}

static inline int poll(struct pollfd *fds, nfds_t nfds, int timeout_ms) {
    LARGE_INTEGER freq, start, now;
    int have_start = 0;
    for (;;) {
        nfds_t i;
        int ready = 0;
        uint64_t elapsed_ms;
        for (i = 0; i < nfds; i++) {
            if (boofhead_win_poll_ready(&fds[i])) ready++;
        }
        if (ready > 0) return ready;
        if (timeout_ms == 0) return 0;
        if (!have_start) {
            QueryPerformanceFrequency(&freq);
            QueryPerformanceCounter(&start);
            have_start = 1;
        }
        QueryPerformanceCounter(&now);
        elapsed_ms = (uint64_t)(((now.QuadPart - start.QuadPart) * 1000) /
                                (freq.QuadPart ? freq.QuadPart : 1));
        if (timeout_ms > 0 && (int)elapsed_ms >= timeout_ms) return 0;
        Sleep(1);
    }
}

#endif
