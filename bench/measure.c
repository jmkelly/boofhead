/* Run one program with stdout and stderr on /dev/null, then print its peak
   resident set size in KiB and its exit code, one line on stdout:

       <maxrss KiB> <exit code>

   With `--time` before CMD, the line also carries the elapsed wall nanoseconds
   measured around fork and wait4:

       <maxrss KiB> <exit code> <elapsed ns>

   tools/bench.py times this launcher. It exists because a child forked from a
   large parent starts life sharing that parent's resident pages, so wait4 on a
   process spawned directly by Python reports Python's RSS as the floor. This
   process is exec'd fresh and small, and its own child starts from its small
   set of pages, so the reading is the workload's. `--time` keeps the Python
   spawn cost and this process's startup out of the timed region, which matters
   for short workloads. */
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

int main(int argc, char **argv) {
    struct rusage ru;
    struct timespec started, ended;
    pid_t pid;
    int status;
    int code;
    int timed = 0;

    if (argc >= 2 && strcmp(argv[1], "--time") == 0) {
        timed = 1;
        argc--;
        argv++;
    }
    if (argc < 2) {
        fprintf(stderr, "usage: measure [--time] CMD [ARGS...]\n");
        return 2;
    }
    if (timed && clock_gettime(CLOCK_MONOTONIC, &started) != 0) {
        fprintf(stderr, "measure: clock_gettime: %s\n", strerror(errno));
        return 2;
    }
    pid = fork();
    if (pid < 0) {
        fprintf(stderr, "measure: fork: %s\n", strerror(errno));
        return 2;
    }
    if (pid == 0) {
        int devnull = open("/dev/null", O_WRONLY);
        if (devnull >= 0) {
            (void)dup2(devnull, 1);
            (void)dup2(devnull, 2);
            if (devnull > 2) (void)close(devnull);
        }
        execv(argv[1], argv + 1);
        _exit(127);
    }
    if (wait4(pid, &status, 0, &ru) < 0) {
        fprintf(stderr, "measure: wait4: %s\n", strerror(errno));
        return 2;
    }
    if (timed && clock_gettime(CLOCK_MONOTONIC, &ended) != 0) {
        fprintf(stderr, "measure: clock_gettime: %s\n", strerror(errno));
        return 2;
    }
    long long elapsed = 0;
    if (timed) {
        elapsed = (long long)(ended.tv_sec - started.tv_sec) * 1000000000LL
                + (long long)(ended.tv_nsec - started.tv_nsec);
    }
    if (!WIFEXITED(status)) {
        if (timed) {
            printf("%lld -1 %lld\n", (long long)ru.ru_maxrss, elapsed);
        } else {
            printf("%lld -1\n", (long long)ru.ru_maxrss);
        }
        return 1;
    }
    code = WEXITSTATUS(status);
    if (timed) {
        printf("%lld %d %lld\n", (long long)ru.ru_maxrss, code, elapsed);
    } else {
        printf("%lld %d\n", (long long)ru.ru_maxrss, code);
    }
    return code == 0 ? 0 : 1;
}
