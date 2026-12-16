/* A small opendir/readdir/closedir over FindFirstFileA/FindNextFileA. */
#ifndef BOOFHEAD_WIN32_DIRENT_H
#define BOOFHEAD_WIN32_DIRENT_H

#include <windows.h>
#include <errno.h>
#include <stdlib.h>
#include <string.h>

#ifndef DT_UNKNOWN
#define DT_UNKNOWN 0
#define DT_FIFO 1
#define DT_CHR 2
#define DT_DIR 4
#define DT_BLK 6
#define DT_REG 8
#define DT_LNK 10
#define DT_SOCK 12
#endif

struct dirent {
    unsigned char d_type;
    char d_name[MAX_PATH];
};

typedef struct {
    HANDLE handle;
    WIN32_FIND_DATAA find;
    struct dirent ent;
    char pattern[MAX_PATH * 2];
    int first;
    int done;
} DIR;

static inline int boofhead_win_map_errno(DWORD e) {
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

static inline DIR *opendir(const char *path) {
    DIR *d;
    char pattern[MAX_PATH * 2];
    size_t len;
    if (!path || !path[0]) {
        errno = ENOENT;
        return NULL;
    }
    len = strlen(path);
    while (len > 0 && (path[len - 1] == '\\' || path[len - 1] == '/')) len--;
    if (len >= sizeof(pattern) - 3) {
        errno = ENAMETOOLONG;
        return NULL;
    }
    memcpy(pattern, path, len);
    if (len == 2 && pattern[1] == ':') {
        pattern[len++] = '\\';
    } else if (len > 0) {
        pattern[len++] = '\\';
    }
    pattern[len++] = '*';
    pattern[len] = 0;
    d = (DIR *)calloc(1, sizeof(*d));
    if (!d) {
        errno = ENOMEM;
        return NULL;
    }
    d->handle = FindFirstFileA(pattern, &d->find);
    if (d->handle == INVALID_HANDLE_VALUE) {
        DWORD e = GetLastError();
        free(d);
        errno = boofhead_win_map_errno(e);
        return NULL;
    }
    memcpy(d->pattern, pattern, len + 1);
    d->first = 1;
    return d;
}

static inline struct dirent *readdir(DIR *d) {
    if (!d || d->done) return NULL;
    if (!d->first) {
        if (!FindNextFileA(d->handle, &d->find)) {
            DWORD e = GetLastError();
            if (e != ERROR_NO_MORE_FILES) errno = boofhead_win_map_errno(e);
            d->done = 1;
            return NULL;
        }
    }
    d->first = 0;
    strncpy(d->ent.d_name, d->find.cFileName, MAX_PATH - 1);
    d->ent.d_name[MAX_PATH - 1] = 0;
    if (d->find.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY)
        d->ent.d_type = DT_DIR;
    else if (d->find.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT)
        d->ent.d_type = DT_LNK;
    else
        d->ent.d_type = DT_REG;
    return &d->ent;
}

static inline void rewinddir(DIR *d) {
    if (!d) return;
    if (d->handle != INVALID_HANDLE_VALUE) FindClose(d->handle);
    d->handle = FindFirstFileA(d->pattern, &d->find);
    if (d->handle == INVALID_HANDLE_VALUE) {
        d->done = 1;
        return;
    }
    d->first = 1;
    d->done = 0;
}

static inline int closedir(DIR *d) {
    if (!d) return 0;
    if (d->handle != INVALID_HANDLE_VALUE) FindClose(d->handle);
    free(d);
    return 0;
}

#endif
