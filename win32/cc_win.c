/* A tiny `cc` translation layer for Boofhead's driver on Windows.
 *
 * The Boofhead driver speaks the POSIX/GNU cc command line (`-std=gnu11`,
 * `-O2`, `-o PATH`, ...). This executable accepts that subset and invokes
 * MSVC cl.exe with the Windows compatibility header force-included. It also
 * rewrites GNU statement expressions in old emitted C, since MSVC has no such
 * extension. On success cl's chatter is discarded; on failure it is forwarded
 * to stderr. Link-only invocations (objects and -o, no source) are forwarded
 * without the force-included header; object inputs named .o get an .obj copy
 * for cl, which only forwards that suffix to the linker.
 */
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <ctype.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct {
    char *data;
    size_t len;
    size_t cap;
} Str;

static void str_init(Str *s) {
    s->cap = 256;
    s->len = 0;
    s->data = (char *)malloc(s->cap);
    if (!s->data) exit(3);
    s->data[0] = 0;
}

static void str_addn(Str *s, const char *p, size_t n) {
    if (s->len + n + 1 > s->cap) {
        while (s->len + n + 1 > s->cap) s->cap *= 2;
        s->data = (char *)realloc(s->data, s->cap);
        if (!s->data) exit(3);
    }
    memcpy(s->data + s->len, p, n);
    s->len += n;
    s->data[s->len] = 0;
}

static void str_add(Str *s, const char *p) {
    str_addn(s, p, strlen(p));
}

static void str_quote(Str *s, const char *arg) {
    int needs = 0;
    const char *p;
    if (!arg[0]) needs = 1;
    for (p = arg; *p; p++) {
        if (*p == ' ' || *p == '\t' || *p == '"' || *p == '\n') {
            needs = 1;
            break;
        }
    }
    if (!needs) {
        str_add(s, arg);
        return;
    }
    str_add(s, "\"");
    for (p = arg; *p; p++) {
        size_t backslashes = 0;
        while (*p == '\\') {
            backslashes++;
            p++;
        }
        if (*p == '"' || *p == 0) {
            size_t i;
            for (i = 0; i < backslashes * 2 + (*p == '"' ? 1 : 0); i++)
                str_add(s, "\\");
            if (*p == '"') str_add(s, "\"");
            if (*p == 0) break;
        } else {
            size_t i;
            for (i = 0; i < backslashes; i++) str_add(s, "\\");
            str_addn(s, p, 1);
        }
    }
    str_add(s, "\"");
}

static int has_suffix(const char *s, const char *suffix) {
    size_t n = strlen(s);
    size_t m = strlen(suffix);
    return n >= m && strcmp(s + n - m, suffix) == 0;
}

static int is_object_input(const char *a) {
    return has_suffix(a, ".obj") || has_suffix(a, ".o") ||
           has_suffix(a, ".lib") || has_suffix(a, ".res") ||
           strstr(a, ".o.") != NULL;
}

static int file_contains(const char *path, const char *needle) {
    FILE *f = fopen(path, "rb");
    char buf[65536];
    size_t keep = strlen(needle);
    size_t have = 0;
    if (!f) return 0;
    for (;;) {
        size_t n = fread(buf + have, 1, sizeof(buf) - have, f);
        size_t total = have + n;
        size_t i;
        for (i = 0; i + keep <= total; i++) {
            if (memcmp(buf + i, needle, keep) == 0) {
                fclose(f);
                return 1;
            }
        }
        if (n == 0) break;
        if (total >= keep) {
            memmove(buf, buf + total - keep, keep);
            have = keep;
        } else {
            have = total;
        }
    }
    fclose(f);
    return 0;
}

static void normalize_path(const char *in, char *out, size_t cap) {
    DWORD n = GetFullPathNameA(in, (DWORD)cap, out, NULL);
    if (n == 0 || n >= cap) {
        snprintf(out, cap, "%s", in);
    }
}

static void exe_dir(char *out, size_t cap) {
    DWORD n = GetModuleFileNameA(NULL, out, (DWORD)cap);
    if (n == 0 || n >= cap) {
        strcpy(out, ".");
        return;
    }
    while (n > 0 && out[n - 1] != '\\' && out[n - 1] != '/') n--;
    if (n > 0) out[n - 1] = 0;
    else strcpy(out, ".");
}

static int run_process(Str *cmdline, int capture_output) {
    SECURITY_ATTRIBUTES sa;
    STARTUPINFOA si;
    PROCESS_INFORMATION pi;
    HANDLE outfile = INVALID_HANDLE_VALUE;
    char temp_path[MAX_PATH];
    char temp_name[MAX_PATH];
    DWORD code = 1;

    memset(&sa, 0, sizeof(sa));
    sa.nLength = sizeof(sa);
    sa.bInheritHandle = TRUE;
    memset(&si, 0, sizeof(si));
    si.cb = sizeof(si);
    if (capture_output) {
        DWORD tlen = GetTempPathA(MAX_PATH, temp_path);
        if (tlen == 0 || tlen >= MAX_PATH) strcpy(temp_path, ".");
        if (!GetTempFileNameA(temp_path, "bhc", 0, temp_name)) {
            strcpy(temp_name, "boofhead-cc.tmp");
        }
        outfile = CreateFileA(temp_name, GENERIC_WRITE | GENERIC_READ,
                              FILE_SHARE_READ | FILE_SHARE_WRITE, &sa,
                              CREATE_ALWAYS, FILE_ATTRIBUTE_TEMPORARY, NULL);
        if (outfile != INVALID_HANDLE_VALUE) {
            si.dwFlags = STARTF_USESTDHANDLES;
            si.hStdInput = GetStdHandle(STD_INPUT_HANDLE);
            si.hStdOutput = outfile;
            si.hStdError = outfile;
        }
    }
    memset(&pi, 0, sizeof(pi));
    if (!CreateProcessA(NULL, cmdline->data, NULL, NULL, TRUE, 0, NULL, NULL,
                        &si, &pi)) {
        DWORD err = GetLastError();
        fprintf(stderr, "cc_win: CreateProcess failed (%lu): %s\n",
                (unsigned long)err, cmdline->data);
        if (outfile != INVALID_HANDLE_VALUE) {
            CloseHandle(outfile);
            DeleteFileA(temp_name);
        }
        return 3;
    }
    WaitForSingleObject(pi.hProcess, INFINITE);
    GetExitCodeProcess(pi.hProcess, &code);
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    if (outfile != INVALID_HANDLE_VALUE) {
        if (code != 0) {
            LARGE_INTEGER zero;
            char buf[8192];
            DWORD got = 0;
            zero.QuadPart = 0;
            SetFilePointerEx(outfile, zero, NULL, FILE_BEGIN);
            while (ReadFile(outfile, buf, sizeof(buf), &got, NULL) && got > 0) {
                fwrite(buf, 1, got, stderr);
            }
        }
        CloseHandle(outfile);
        DeleteFileA(temp_name);
    }
    return (int)code;
}

static int env_ready(void) {
    return GetEnvironmentVariableA("INCLUDE", NULL, 0) > 0 &&
           GetEnvironmentVariableA("LIB", NULL, 0) > 0;
}

static int load_env_file(const char *path) {
    FILE *f = fopen(path, "rb");
    char *buf;
    long len;
    char *p;
    if (!f) return 0;
    fseek(f, 0, SEEK_END);
    len = ftell(f);
    if (len <= 0 || len > 1024 * 1024) {
        fclose(f);
        return 0;
    }
    fseek(f, 0, SEEK_SET);
    buf = (char *)malloc((size_t)len + 1);
    if (!buf) {
        fclose(f);
        return 0;
    }
    if (fread(buf, 1, (size_t)len, f) != (size_t)len) {
        free(buf);
        fclose(f);
        return 0;
    }
    fclose(f);
    buf[len] = 0;
    p = buf;
    while (*p) {
        char *line = p;
        char *end;
        char *eq;
        while (*p && *p != '\n') p++;
        if (*p == '\n') *p++ = 0;
        end = line + strlen(line);
        while (end > line && (end[-1] == '\r' || end[-1] == ' ')) end--;
        *end = 0;
        if (!line[0] || line[0] == '=') continue;
        eq = strchr(line, '=');
        if (!eq) continue;
        *eq = 0;
        if (line[0]) SetEnvironmentVariableA(line, eq + 1);
    }
    free(buf);
    return env_ready();
}

static void capture_vcvars(const char *vcvars, const char *cache) {
    char tmp[MAX_PATH];
    Str cmd;
    snprintf(tmp, sizeof(tmp), "%s.%lu", cache,
             (unsigned long)GetCurrentProcessId());
    str_init(&cmd);
    str_add(&cmd, "cmd.exe /d /s /c \"call ");
    str_quote(&cmd, vcvars);
    str_add(&cmd, " >nul && set > ");
    str_quote(&cmd, tmp);
    str_add(&cmd, "\"");
    if (run_process(&cmd, 1) == 0 && GetFileAttributesA(tmp) != INVALID_FILE_ATTRIBUTES) {
        if (!MoveFileExA(tmp, cache, MOVEFILE_REPLACE_EXISTING)) {
            DeleteFileA(tmp);
        }
    } else {
        DeleteFileA(tmp);
    }
    free(cmd.data);
}

static void ensure_toolchain_env(const char *vcvars) {
    char temp_dir[MAX_PATH];
    char cache[MAX_PATH];
    DWORD n;
    if (env_ready()) return;
    n = GetTempPathA(MAX_PATH, temp_dir);
    if (n == 0 || n >= MAX_PATH) strcpy(temp_dir, ".");
    snprintf(cache, sizeof(cache), "%sboofhead-vcvars-env.txt", temp_dir);
    if (!load_env_file(cache)) {
        capture_vcvars(vcvars, cache);
        (void)load_env_file(cache);
    }
}

int main(int argc, char **argv) {
    char dir[MAX_PATH];
    char compat[MAX_PATH + 64];
    char incdir[MAX_PATH + 64];
    char script[MAX_PATH + 64];
    const char *source_arg = NULL;
    const char *asm_arg = NULL;
    const char *output_arg = NULL;
    const char *objects[64];
    char copies[64][MAX_PATH * 2 + 24];
    int n_copies = 0;
    int n_objects = 0;
    char source_buf[MAX_PATH * 2];
    char output_buf[MAX_PATH * 2];
    const char *source = NULL;
    const char *output = NULL;
    const char *extra_compile[64];
    int n_extra = 0;
    int compile_only = 0;
    int i;
    char work[MAX_PATH * 4];
    char rewrite[MAX_PATH * 2];
    char link_obj[MAX_PATH * 2 + 32];
    Str clargs;
    Str cmdline;

    exe_dir(dir, sizeof(dir));
    snprintf(compat, sizeof(compat), "%s\\win32_compat.h", dir);
    snprintf(incdir, sizeof(incdir), "%s\\include", dir);
    snprintf(script, sizeof(script), "%s\\fix_stmt_expr.py", dir);

    for (i = 1; i < argc; i++) {
        const char *a = argv[i];
        if (strcmp(a, "-o") == 0 && i + 1 < argc) {
            output_arg = argv[++i];
        } else if (strcmp(a, "-c") == 0) {
            compile_only = 1;
        } else if (strcmp(a, "-I") == 0 && i + 1 < argc) {
            char *v = (char *)malloc(strlen(argv[i + 1]) + 8);
            sprintf(v, "/I%s", argv[++i]);
            if (n_extra < 64) extra_compile[n_extra++] = v;
        } else if (strncmp(a, "-D", 2) == 0) {
            char *v = (char *)malloc(strlen(a) + 8);
            sprintf(v, "/D%s", a + 2);
            if (n_extra < 64) extra_compile[n_extra++] = v;
        } else if (strcmp(a, "-std=gnu11") == 0 ||
                   strcmp(a, "-fno-strict-aliasing") == 0 ||
                   strcmp(a, "-pthread") == 0 ||
                   strcmp(a, "-lm") == 0 ||
                   strcmp(a, "-g") == 0 ||
                   strcmp(a, "-Wall") == 0 ||
                   strcmp(a, "-Wextra") == 0 ||
                   strcmp(a, "-Werror") == 0 ||
                   strncmp(a, "-O", 2) == 0 ||
                   strncmp(a, "-W", 2) == 0 ||
                   strncmp(a, "-fsanitize", 10) == 0) {
            /* flags accepted by the POSIX driver, translated or ignored */
        } else if (strcmp(a, "--") == 0) {
            /* ignore */
        } else if (a[0] == '-') {
            /* Unknown driver flag: ignore rather than passing to cl. */
        } else if (has_suffix(a, ".c")) {
            if (!source_arg) source_arg = a;
        } else if (has_suffix(a, ".s")) {
            if (!asm_arg) asm_arg = a;
        } else if (is_object_input(a)) {
            if (n_objects < 64) objects[n_objects++] = a;
        } else if (!source_arg && strstr(a, ".c")) {
            source_arg = a;
        }
    }
    if (asm_arg && !source_arg) {
        fprintf(stderr,
                "cc_win: assembly input %s needs a GNU assembler; "
                "the native backend is unsupported on Windows/MSVC\n",
                asm_arg);
        return 3;
    }
    if (!source_arg && n_objects == 0) {
        fprintf(stderr, "cc_win: no C source or object on command line\n");
        return 3;
    }
    if (source_arg) {
        normalize_path(source_arg, source_buf, sizeof(source_buf));
        source = source_buf;
    }
    if (output_arg) {
        normalize_path(output_arg, output_buf, sizeof(output_buf));
        output = output_buf;
    }

    work[0] = 0;
    rewrite[0] = 0;
    link_obj[0] = 0;
    if (source) snprintf(work, sizeof(work), "%s", source);
    if (source && file_contains(source, "({")) {
        Str py;
        snprintf(rewrite, sizeof(rewrite), "%s.win%lu.c", source,
                 (unsigned long)GetCurrentProcessId());
        str_init(&py);
        str_add(&py, "python ");
        str_quote(&py, script);
        str_add(&py, " ");
        str_quote(&py, source);
        str_add(&py, " ");
        str_quote(&py, rewrite);
        if (run_process(&py, 1) != 0) {
            fprintf(stderr, "cc_win: statement-expression rewrite failed for %s\n",
                    source);
            free(py.data);
            i = 3;
            goto cleanup;
        }
        free(py.data);
        snprintf(work, sizeof(work), "%s", rewrite);
    }

    str_init(&clargs);
    str_add(&clargs, "cl ");
    str_add(&clargs, "/nologo /std:c11 /O2 /D_CRT_SECURE_NO_WARNINGS /wd4068 ");
    if (source) {
        /* The runtime owns main in both split and combined builds. */
        if (file_contains(work, "\nint main(int argc, char **argv) {")) {
            str_add(&clargs, "/DBOOFHEAD_WIN_HAS_MAIN ");
        }
        str_add(&clargs, "/FI");
        str_quote(&clargs, compat);
        str_add(&clargs, " /I");
        str_quote(&clargs, incdir);
        for (i = 0; i < n_extra; i++) {
            str_add(&clargs, " ");
            str_quote(&clargs, extra_compile[i]);
        }
    }
    if (compile_only) {
        str_add(&clargs, " /c");
        if (output) {
            str_add(&clargs, " /Fo");
            str_quote(&clargs, output);
        }
    } else if (output) {
        str_add(&clargs, " /Fe");
        str_quote(&clargs, output);
    }
    if (source && !compile_only) {
        int len = snprintf(link_obj, sizeof(link_obj), "%s.%lu.obj",
                           output ? output : source,
                           (unsigned long)GetCurrentProcessId());
        if (len < 0 || (size_t)len >= sizeof(link_obj)) {
            fprintf(stderr, "cc_win: object path too long for %s\n",
                    output ? output : source);
            free(clargs.data);
            i = 3;
            goto cleanup;
        }
        str_add(&clargs, " /Fo");
        str_quote(&clargs, link_obj);
    }
    if (source) {
        str_add(&clargs, " ");
        str_quote(&clargs, work);
    }
    for (i = 0; i < n_objects; i++) {
        const char *obj = objects[i];
        str_add(&clargs, " ");
        if (has_suffix(obj, ".obj") || has_suffix(obj, ".lib") ||
            has_suffix(obj, ".res")) {
            str_quote(&clargs, obj);
        } else {
            /* cl needs .obj. Concurrent links share the cached runtime
             * object, so each invocation needs its own writable copy. */
            char *objbuf = copies[n_copies];
            int len = snprintf(objbuf, sizeof(copies[0]), "%s.%lu.%d.obj",
                               obj, (unsigned long)GetCurrentProcessId(), i);
            if (len < 0 || (size_t)len >= sizeof(copies[0]) ||
                !CopyFileA(obj, objbuf, FALSE)) {
                fprintf(stderr, "cc_win: cannot copy object %s to %s\n", obj, objbuf);
                free(clargs.data);
                i = 3;
                goto cleanup;
            }
            n_copies++;
            str_quote(&clargs, objbuf);
        }
    }

    str_init(&cmdline);
    {
        const char *vcvars = getenv("BOOFHEAD_VCVARS");
        if (!vcvars || !vcvars[0]) {
            vcvars = "C:\\BuildTools\\VC\\Auxiliary\\Build\\vcvars64.bat";
        }
        ensure_toolchain_env(vcvars);
        if (env_ready()) {
            str_add(&cmdline, "cl.exe ");
            str_addn(&cmdline, clargs.data + 3, strlen(clargs.data + 3));
        } else {
            str_add(&cmdline, "cmd.exe /d /s /c \"");
            str_add(&cmdline, "call ");
            str_quote(&cmdline, vcvars);
            str_add(&cmdline, " >nul && ");
            str_addn(&cmdline, clargs.data, clargs.len);
            str_add(&cmdline, "\"");
        }
    }
    i = run_process(&cmdline, 1);
    free(clargs.data);
    free(cmdline.data);
cleanup:
    while (n_copies) DeleteFileA(copies[--n_copies]);
    if (rewrite[0]) DeleteFileA(rewrite);
    if (link_obj[0]) DeleteFileA(link_obj);
    return i;
}
