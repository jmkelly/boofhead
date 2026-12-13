/* Run one program with stdout and stderr on /dev/null, then print its peak
   resident set size in KiB and its exit code, one line on stdout:

       <maxrss KiB> <exit code>

   tools/bench.py times this launcher. It exists because a child forked from a
   large parent starts life sharing that parent's resident pages, so wait4 on a
   process spawned directly by Python reports Python's RSS as the floor. This
   process is exec'd fresh and small, and its own child starts from its small
   set of pages, so the reading is the workload's. */
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/wait.h>
#include <unistd.h>

int main(int argc, char **argv) {
    struct rusage ru;
    pid_t pid;
    int status;
    int code;

    if (argc < 2) {
        fprintf(stderr, "usage: measure CMD [ARGS...]\n");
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
    if (!WIFEXITED(status)) {
        printf("%lld -1\n", (long long)ru.ru_maxrss);
        return 1;
    }
    code = WEXITSTATUS(status);
    printf("%lld %d\n", (long long)ru.ru_maxrss, code);
    return code == 0 ? 0 : 1;
}
