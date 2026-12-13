"""Cairn C runtime source, exposed to the code generator as RUNTIME_C."""

RUNTIME_C = r'''
/* Cairn C runtime, concatenated with generated code by the compiler. */
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <limits.h>
#include <stdarg.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>

typedef int8_t i8;
typedef uint8_t u8;
typedef int16_t i16;
typedef uint16_t u16;
typedef int32_t i32;
typedef uint32_t u32;
typedef int64_t i64;
typedef uint64_t u64;
typedef float f32;
typedef double f64;

typedef struct { const uint8_t *data; uint64_t len; } cairn_str;
typedef struct { uint8_t *data; uint64_t len; uint64_t cap; } cairn_buf;
typedef struct { uint8_t *data; uint64_t len; uint64_t cap; } cairn_vec;
typedef struct { const void *data; uint64_t len; } cairn_slice;
typedef struct { void *root; uint64_t len; } cairn_map;

extern int32_t cairn_main(void);

#define CAIRN_CHUNK_SIZE ((size_t)65536)
#define CAIRN_STACK_LIMIT 4000
#define CAIRN_STR_ARGS(s) \
    ((int)((s).len > (uint64_t)INT_MAX ? (uint64_t)INT_MAX : (s).len)), \
    ((s).data ? (const char *)(s).data : "")

static void cairn_oom(void) {
    fputs("cairn: out of memory\n", stderr);
    fflush(stderr);
    exit(101);
}

static uint64_t cairn_power_of_two(uint64_t a) {
    uint64_t p = 1;
    if (a <= 1) return 1;
    while (p < a) {
        if (p > (UINT64_MAX >> 1)) cairn_oom();
        p <<= 1;
    }
    return p;
}

typedef struct cairn_chunk {
    struct cairn_chunk *prev;
    uint8_t *cursor;
    uint8_t *limit;
    uint8_t storage[];
} cairn_chunk;

typedef struct cairn_resource {
    struct cairn_resource *prev;
    int32_t fd;
} cairn_resource;

typedef struct cairn_region {
    struct cairn_region *parent;
    cairn_chunk *chunks;
    cairn_resource *resources;
} cairn_region;

static cairn_region cairn_program_region;
static cairn_region *cairn_region_current;
static int cairn_argc;
static char **cairn_argv;
static int cairn_call_depth;
static const uint8_t cairn_empty_byte[1] = { 0 };

void cairn_init(int argc, char **argv) {
    cairn_argc = argc;
    cairn_argv = argv;
    cairn_call_depth = 0;
    cairn_program_region.parent = NULL;
    cairn_program_region.chunks = NULL;
    cairn_program_region.resources = NULL;
    cairn_region_current = &cairn_program_region;
}

void *cairn_alloc(uint64_t size, uint64_t align) {
    cairn_region *r = cairn_region_current;
    uint64_t a;
    uint64_t need;
    uint64_t padded;
    cairn_chunk *ch;
    uint8_t *start;
    uintptr_t addr;

    if (!r) cairn_init(0, NULL);
    r = cairn_region_current;
    a = cairn_power_of_two(align);
    need = size ? size : 1;
    if (need > UINT64_MAX - a) cairn_oom();
    padded = need + a;
    ch = r->chunks;
    if (!ch || (uint64_t)(ch->limit - ch->cursor) < padded) {
        size_t chunk_size = CAIRN_CHUNK_SIZE;
        if (padded > (uint64_t)SIZE_MAX - sizeof(cairn_chunk)) cairn_oom();
        if (padded > (uint64_t)chunk_size) chunk_size = (size_t)padded;
        ch = (cairn_chunk *)malloc(sizeof(cairn_chunk) + chunk_size);
        if (!ch) cairn_oom();
        ch->prev = r->chunks;
        ch->cursor = ch->storage;
        ch->limit = ch->storage + chunk_size;
        r->chunks = ch;
    }
    addr = (uintptr_t)ch->cursor;
    addr = (addr + (uintptr_t)a - 1) & ~((uintptr_t)a - 1);
    start = (uint8_t *)addr;
    if (start + need > ch->limit) cairn_oom();
    ch->cursor = start + need;
    return (void *)start;
}

void cairn_region_enter(void) {
    cairn_region *r = (cairn_region *)malloc(sizeof(*r));
    if (!r) cairn_oom();
    r->parent = cairn_region_current;
    r->chunks = NULL;
    r->resources = NULL;
    cairn_region_current = r;
}

void cairn_region_exit(void) {
    cairn_region *r = cairn_region_current;
    cairn_chunk *ch;
    if (!r || r == &cairn_program_region) return;
    while (r->resources) {
        cairn_resource *node = r->resources;
        r->resources = node->prev;
        (void)close(node->fd);
        free(node);
    }
    ch = r->chunks;
    while (ch) {
        cairn_chunk *next = ch->prev;
        free(ch);
        ch = next;
    }
    cairn_region_current = r->parent;
    free(r);
}

void cairn_trap(const char *code, const char *cause, const char *file,
                int line, int col, const char *fmt, ...) {
    fprintf(stderr, "trap: %s %s at %s:%d:%d",
            code, cause, file ? file : "<unknown>", line, col);
    if (fmt && fmt[0]) {
        va_list ap;
        fputc(' ', stderr);
        va_start(ap, fmt);
        vfprintf(stderr, fmt, ap);
        va_end(ap);
    }
    fputc('\n', stderr);
    fflush(stderr);
    fflush(stdout);
    exit(101);
}

void cairn_enter(const char *fn, const char *file, int line, int col) {
    if (cairn_call_depth >= CAIRN_STACK_LIMIT) {
        cairn_trap("T0005", "stack exhausted", file, line, col,
                   "(function %s)", fn ? fn : "<unknown>");
    }
    cairn_call_depth++;
}

void cairn_leave(void) {
    if (cairn_call_depth > 0) cairn_call_depth--;
}

void cairn_bounds(uint64_t index, uint64_t len, const char *file,
                  int line, int col) {
    cairn_trap("T0001", "bounds", file, line, col,
               "(index %" PRIu64 ", len %" PRIu64 ")", index, len);
}

void cairn_overflow(const char *op, const char *file, int line, int col) {
    cairn_trap("T0002", "overflow", file, line, col, "(op %s)",
               op ? op : "<unknown>");
}

void cairn_divzero(const char *op, const char *file, int line, int col) {
    cairn_trap("T0003", "division by zero", file, line, col, "(op %s)",
               op ? op : "<unknown>");
}

void cairn_shift(uint64_t amount, uint64_t width, const char *file,
                 int line, int col) {
    cairn_trap("T0006", "shift amount too large", file, line, col,
               "(amount %" PRIu64 ", width %" PRIu64 ")", amount, width);
}

#define CAIRN_SIGNED_OPS(SUFFIX, TYPE, MINV, MAXV) \
TYPE cairn_add_##SUFFIX(TYPE a, TYPE b, const char *f, int l, int c) { \
    if ((b > 0 && a > (TYPE)(MAXV - b)) || \
        (b < 0 && a < (TYPE)(MINV - b))) \
        cairn_overflow("add_" #SUFFIX, f, l, c); \
    return (TYPE)(a + b); \
} \
TYPE cairn_sub_##SUFFIX(TYPE a, TYPE b, const char *f, int l, int c) { \
    if ((b < 0 && a > (TYPE)(MAXV + b)) || \
        (b > 0 && a < (TYPE)(MINV + b))) \
        cairn_overflow("sub_" #SUFFIX, f, l, c); \
    return (TYPE)(a - b); \
} \
TYPE cairn_mul_##SUFFIX(TYPE a, TYPE b, const char *f, int l, int c) { \
    if (a != 0 && b != 0) { \
        if (a > 0) { \
            if ((b > 0 && a > (TYPE)(MAXV / b)) || \
                (b < 0 && b < (TYPE)(MINV / a))) \
                cairn_overflow("mul_" #SUFFIX, f, l, c); \
        } else { \
            if ((b > 0 && a < (TYPE)(MINV / b)) || \
                (b < 0 && a < (TYPE)(MAXV / b))) \
                cairn_overflow("mul_" #SUFFIX, f, l, c); \
        } \
    } \
    return (TYPE)(a * b); \
} \
TYPE cairn_div_##SUFFIX(TYPE a, TYPE b, const char *f, int l, int c) { \
    if (b == 0 || (a == (TYPE)MINV && b == (TYPE)-1)) \
        cairn_divzero("div_" #SUFFIX, f, l, c); \
    return (TYPE)(a / b); \
} \
TYPE cairn_rem_##SUFFIX(TYPE a, TYPE b, const char *f, int l, int c) { \
    if (b == 0 || (a == (TYPE)MINV && b == (TYPE)-1)) \
        cairn_divzero("rem_" #SUFFIX, f, l, c); \
    return (TYPE)(a % b); \
} \
TYPE cairn_neg_##SUFFIX(TYPE a, const char *f, int l, int c) { \
    if (a == (TYPE)MINV) cairn_overflow("neg_" #SUFFIX, f, l, c); \
    return (TYPE)(-a); \
}

#define CAIRN_UNSIGNED_OPS(SUFFIX, TYPE, MAXV) \
TYPE cairn_add_##SUFFIX(TYPE a, TYPE b, const char *f, int l, int c) { \
    if ((uint64_t)a > (uint64_t)(MAXV) - (uint64_t)b) \
        cairn_overflow("add_" #SUFFIX, f, l, c); \
    return (TYPE)(a + b); \
} \
TYPE cairn_sub_##SUFFIX(TYPE a, TYPE b, const char *f, int l, int c) { \
    if (b > a) cairn_overflow("sub_" #SUFFIX, f, l, c); \
    return (TYPE)(a - b); \
} \
TYPE cairn_mul_##SUFFIX(TYPE a, TYPE b, const char *f, int l, int c) { \
    if (a != 0 && b > (TYPE)((uint64_t)(MAXV) / (uint64_t)a)) \
        cairn_overflow("mul_" #SUFFIX, f, l, c); \
    return (TYPE)(a * b); \
} \
TYPE cairn_div_##SUFFIX(TYPE a, TYPE b, const char *f, int l, int c) { \
    if (b == 0) cairn_divzero("div_" #SUFFIX, f, l, c); \
    return (TYPE)(a / b); \
} \
TYPE cairn_rem_##SUFFIX(TYPE a, TYPE b, const char *f, int l, int c) { \
    if (b == 0) cairn_divzero("rem_" #SUFFIX, f, l, c); \
    return (TYPE)(a % b); \
}

CAIRN_SIGNED_OPS(i8, int8_t, INT8_MIN, INT8_MAX)
CAIRN_SIGNED_OPS(i16, int16_t, INT16_MIN, INT16_MAX)
CAIRN_SIGNED_OPS(i32, int32_t, INT32_MIN, INT32_MAX)
CAIRN_SIGNED_OPS(i64, int64_t, INT64_MIN, INT64_MAX)
CAIRN_UNSIGNED_OPS(u8, uint8_t, UINT8_MAX)
CAIRN_UNSIGNED_OPS(u16, uint16_t, UINT16_MAX)
CAIRN_UNSIGNED_OPS(u32, uint32_t, UINT32_MAX)
CAIRN_UNSIGNED_OPS(u64, uint64_t, UINT64_MAX)

static uint64_t cairn_align_up(uint64_t n, uint64_t a) {
    if (a <= 1) return n;
    if (n > UINT64_MAX - (a - 1)) cairn_oom();
    return (n + a - 1) & ~(a - 1);
}

static uint64_t cairn_bytes_for(uint64_t count, uint64_t esize) {
    if (count == 0 || esize == 0) return 0;
    if (count > UINT64_MAX / esize) cairn_oom();
    return count * esize;
}

static uint64_t cairn_grow_cap(uint64_t cap) {
    if (cap == 0) return 8;
    if (cap > UINT64_MAX / 2) cairn_oom();
    return cap * 2;
}

static uint8_t *cairn_alloc_bytes(uint64_t bytes) {
    if (bytes == 0) return NULL;
    if (bytes > (uint64_t)SIZE_MAX) cairn_oom();
    return (uint8_t *)cairn_alloc(bytes, 16);
}

void cairn_vec_reserve(cairn_vec *v, uint64_t cap, uint64_t esize) {
    uint64_t bytes;
    uint8_t *p;
    if (!v || cap <= v->cap) return;
    bytes = cairn_bytes_for(cap, esize);
    p = cairn_alloc_bytes(bytes ? bytes : 1);
    if (v->len && esize && v->data) {
        memcpy(p, v->data, (size_t)cairn_bytes_for(v->len, esize));
    }
    v->data = p;
    v->cap = cap;
}

cairn_vec cairn_vec_with_cap(uint64_t cap, uint64_t esize) {
    cairn_vec v;
    v.data = NULL;
    v.len = 0;
    v.cap = 0;
    cairn_vec_reserve(&v, cap, esize);
    return v;
}

void cairn_vec_push(cairn_vec *v, const void *elem, uint64_t esize) {
    uint64_t bytes;
    if (!v) return;
    if (v->len == v->cap) cairn_vec_reserve(v, cairn_grow_cap(v->cap), esize);
    bytes = cairn_bytes_for(1, esize);
    if (bytes && elem) {
        memcpy(v->data + v->len * esize, elem, (size_t)bytes);
    }
    v->len++;
}

int cairn_vec_pop(cairn_vec *v, void *out, uint64_t esize) {
    uint64_t bytes;
    if (!v || v->len == 0) return 0;
    v->len--;
    bytes = cairn_bytes_for(1, esize);
    if (bytes && out) memcpy(out, v->data + v->len * esize, (size_t)bytes);
    return 1;
}

void cairn_vec_insert(cairn_vec *v, uint64_t idx, const void *elem,
                      uint64_t esize, const char *f, int l, int c) {
    uint64_t tail;
    uint64_t bytes;
    if (!v) return;
    if (idx > v->len) cairn_bounds(idx, v->len, f, l, c);
    if (v->len == v->cap) cairn_vec_reserve(v, cairn_grow_cap(v->cap), esize);
    tail = cairn_bytes_for(v->len - idx, esize);
    if (tail) {
        memmove(v->data + (idx + 1) * esize, v->data + idx * esize,
                (size_t)tail);
    }
    bytes = cairn_bytes_for(1, esize);
    if (bytes && elem) memcpy(v->data + idx * esize, elem, (size_t)bytes);
    v->len++;
}

void cairn_vec_remove(cairn_vec *v, uint64_t idx, void *out,
                      uint64_t esize, const char *f, int l, int c) {
    uint64_t tail;
    uint64_t bytes;
    if (!v) return;
    if (idx >= v->len) cairn_bounds(idx, v->len, f, l, c);
    bytes = cairn_bytes_for(1, esize);
    if (bytes && out) memcpy(out, v->data + idx * esize, (size_t)bytes);
    tail = cairn_bytes_for(v->len - idx - 1, esize);
    if (tail) {
        memmove(v->data + idx * esize, v->data + (idx + 1) * esize,
                (size_t)tail);
    }
    v->len--;
}

int cairn_vec_take(cairn_vec *v, uint64_t idx, void *out,
                   uint64_t esize, const char *f, int l, int c) {
    uint64_t bytes;
    (void)f;
    (void)l;
    (void)c;
    if (!v || idx >= v->len) return 0;
    bytes = cairn_bytes_for(1, esize);
    if (bytes && out) memcpy(out, v->data + idx * esize, (size_t)bytes);
    if (idx + 1 < v->len) {
        if (bytes) {
            memcpy(v->data + idx * esize, v->data + (v->len - 1) * esize,
                   (size_t)bytes);
        }
    }
    v->len--;
    return 1;
}

void cairn_vec_clear(cairn_vec *v) {
    if (v) v->len = 0;
}

void cairn_vec_copy(cairn_vec *dst, const cairn_vec *src, uint64_t esize) {
    uint64_t bytes;
    if (!dst || !src || dst == src) return;
    cairn_vec_reserve(dst, src->len, esize);
    bytes = cairn_bytes_for(src->len, esize);
    if (bytes && src->data) memcpy(dst->data, src->data, (size_t)bytes);
    dst->len = src->len;
}

static void cairn_buf_reserve(cairn_buf *b, uint64_t cap) {
    uint8_t *p;
    if (!b || cap <= b->cap) return;
    p = cairn_alloc_bytes(cap);
    if (b->len && b->data) memcpy(p, b->data, (size_t)b->len);
    b->data = p;
    b->cap = cap;
}

static void cairn_buf_append(cairn_buf *b, const void *data, uint64_t len) {
    if (!b || len == 0) return;
    if (b->len > UINT64_MAX - len) cairn_oom();
    if (b->len + len > b->cap) {
        uint64_t cap = b->cap ? b->cap : 64;
        while (cap < b->len + len) cap = cairn_grow_cap(cap);
        cairn_buf_reserve(b, cap);
    }
    if (data) memcpy(b->data + b->len, data, (size_t)len);
    b->len += len;
}

void cairn_buf_push(cairn_buf *b, uint8_t byte) {
    cairn_buf_append(b, &byte, 1);
}

void cairn_buf_push_str(cairn_buf *b, cairn_str s) {
    if (s.len && s.data) cairn_buf_append(b, s.data, s.len);
}

static uint64_t cairn_u64_decimal(uint64_t v, char *out) {
    char tmp[32];
    uint64_t n = 0;
    uint64_t i;
    if (v == 0) tmp[n++] = '0';
    while (v) {
        tmp[n++] = (char)('0' + (v % 10));
        v /= 10;
    }
    for (i = 0; i < n; i++) out[i] = tmp[n - 1 - i];
    return n;
}

static uint64_t cairn_i64_decimal(int64_t v, char *out) {
    uint64_t magnitude;
    if (v < 0) {
        out[0] = '-';
        magnitude = (uint64_t)(-(v + 1)) + 1;
        return 1 + cairn_u64_decimal(magnitude, out + 1);
    }
    return cairn_u64_decimal((uint64_t)v, out);
}

void cairn_buf_push_u64(cairn_buf *b, uint64_t v) {
    char tmp[32];
    uint64_t n = cairn_u64_decimal(v, tmp);
    cairn_buf_append(b, tmp, n);
}

void cairn_buf_push_i64(cairn_buf *b, int64_t v) {
    char tmp[32];
    uint64_t n = cairn_i64_decimal(v, tmp);
    cairn_buf_append(b, tmp, n);
}

void cairn_buf_clear(cairn_buf *b) {
    if (b) b->len = 0;
}

cairn_str cairn_buf_str(cairn_buf *b) {
    cairn_str s;
    uint8_t *p;
    s.data = cairn_empty_byte;
    s.len = 0;
    if (!b || b->len == 0) return s;
    p = (uint8_t *)cairn_alloc(b->len, 1);
    memcpy(p, b->data, (size_t)b->len);
    s.data = p;
    s.len = b->len;
    return s;
}

int cairn_str_eq(cairn_str a, cairn_str b) {
    if (a.len != b.len) return 0;
    if (a.len == 0) return 1;
    return memcmp(a.data, b.data, (size_t)a.len) == 0;
}

int32_t cairn_str_cmp(cairn_str a, cairn_str b) {
    uint64_t n = a.len < b.len ? a.len : b.len;
    int r = 0;
    if (n) r = memcmp(a.data, b.data, (size_t)n);
    if (r < 0) return -1;
    if (r > 0) return 1;
    if (a.len < b.len) return -1;
    if (a.len > b.len) return 1;
    return 0;
}

cairn_str cairn_str_sub(cairn_str s, uint64_t start, uint64_t end,
                        const char *f, int l, int c) {
    cairn_str out;
    if (start > end || end > s.len) cairn_bounds(end, s.len, f, l, c);
    out.len = end - start;
    if (out.len == 0) {
        out.data = cairn_empty_byte;
        return out;
    }
    out.data = s.data + start;
    return out;
}

int cairn_str_find(cairn_str hay, cairn_str needle, uint64_t *at) {
    uint64_t i;
    if (needle.len == 0) {
        if (at) *at = 0;
        return 1;
    }
    if (needle.len > hay.len) return 0;
    for (i = 0; i <= hay.len - needle.len; i++) {
        if (memcmp(hay.data + i, needle.data, (size_t)needle.len) == 0) {
            if (at) *at = i;
            return 1;
        }
    }
    return 0;
}

cairn_str cairn_str_from_bytes(cairn_slice s) {
    cairn_str out;
    out.data = cairn_empty_byte;
    out.len = 0;
    if (s.len == 0) return out;
    out.data = cairn_alloc(s.len, 1);
    memcpy((void *)out.data, s.data, (size_t)s.len);
    out.len = s.len;
    return out;
}

uint64_t cairn_str_hash(cairn_str s) {
    uint64_t h = UINT64_C(14695981039346656037);
    uint64_t i;
    for (i = 0; i < s.len; i++) {
        h ^= (uint64_t)s.data[i];
        h *= UINT64_C(1099511628211);
    }
    return h;
}

static int cairn_parse_unsigned(const uint8_t *data, uint64_t len,
                                uint64_t limit, uint64_t *out) {
    uint64_t value = 0;
    uint64_t i;
    if (len == 0) return 1;
    for (i = 0; i < len; i++) {
        uint64_t digit;
        if (data[i] < '0' || data[i] > '9') return 1;
        digit = (uint64_t)(data[i] - '0');
        if (value > (limit - digit) / 10) return 2;
        value = value * 10 + digit;
    }
    *out = value;
    return 0;
}

int cairn_str_parse_i64(cairn_str s, int64_t *out) {
    uint64_t value;
    uint64_t limit;
    int negative = 0;
    int r;
    if (s.len && s.data[0] == '-') {
        negative = 1;
        s.data++;
        s.len--;
    }
    if (s.len == 0) return 1;
    limit = negative ? (uint64_t)INT64_MAX + 1 : (uint64_t)INT64_MAX;
    r = cairn_parse_unsigned(s.data, s.len, limit, &value);
    if (r) return r;
    if (negative) {
        *out = value == (uint64_t)INT64_MAX + 1
            ? INT64_MIN : -(int64_t)value;
    } else {
        *out = (int64_t)value;
    }
    return 0;
}

int cairn_str_parse_u64(cairn_str s, uint64_t *out) {
    if (s.len && s.data[0] == '-') return 1;
    return cairn_parse_unsigned(s.data, s.len, UINT64_MAX, out);
}

int cairn_str_utf8_valid(cairn_slice s) {
    const uint8_t *p = (const uint8_t *)s.data;
    uint64_t i = 0;
    while (i < s.len) {
        uint8_t c = p[i];
        uint64_t extra;
        uint32_t cp;
        uint64_t k;
        if (c < 0x80) {
            i++;
            continue;
        } else if (c >= 0xc2 && c <= 0xdf) {
            extra = 1;
            cp = (uint32_t)(c & 0x1f);
        } else if (c >= 0xe0 && c <= 0xef) {
            extra = 2;
            cp = (uint32_t)(c & 0x0f);
        } else if (c >= 0xf0 && c <= 0xf4) {
            extra = 3;
            cp = (uint32_t)(c & 0x07);
        } else {
            return 0;
        }
        if (extra > s.len - i - 1) return 0;
        for (k = 1; k <= extra; k++) {
            uint8_t d = p[i + k];
            if ((d & 0xc0) != 0x80) return 0;
            cp = (cp << 6) | (uint32_t)(d & 0x3f);
        }
        if ((extra == 2 && cp < 0x800) ||
            (extra == 3 && cp < 0x10000) ||
            cp > 0x10ffff || (cp >= 0xd800 && cp <= 0xdfff)) {
            return 0;
        }
        i += extra + 1;
    }
    return 1;
}

typedef struct cairn_map_data {
    uint64_t cap;
    uint64_t count;
    uint64_t stride;
    uint64_t valoff;
} cairn_map_data;

static uint64_t cairn_map_nodes_offset(void) {
    return cairn_align_up((uint64_t)sizeof(cairn_map_data), 16);
}

static uint8_t *cairn_map_nodes(cairn_map_data *d) {
    return (uint8_t *)d + cairn_map_nodes_offset();
}

static uint64_t cairn_map_stride(uint64_t ksize, uint64_t vsize,
                                 uint64_t *valoff) {
    uint64_t off = cairn_align_up(ksize, 16);
    uint64_t vs = cairn_align_up(vsize, 16);
    if (off > UINT64_MAX - vs) cairn_oom();
    *valoff = off;
    return off + vs;
}

static void cairn_map_ensure(cairn_map *m, uint64_t ksize, uint64_t vsize) {
    cairn_map_data *d;
    uint64_t cap;
    uint64_t bytes;
    if (!m) return;
    if (!m->root) {
        uint64_t valoff = 0;
        uint64_t stride = cairn_map_stride(ksize, vsize, &valoff);
        cap = 8;
        bytes = cairn_bytes_for(cap, stride);
        d = (cairn_map_data *)cairn_alloc(
            cairn_map_nodes_offset() + bytes, 16);
        d->cap = cap;
        d->count = 0;
        d->stride = stride;
        d->valoff = valoff;
        m->root = d;
        m->len = 0;
        return;
    }
    d = (cairn_map_data *)m->root;
    if (m->len < d->cap) return;
    cap = cairn_grow_cap(d->cap);
    bytes = cairn_bytes_for(cap, d->stride);
    {
        cairn_map_data *next = (cairn_map_data *)cairn_alloc(
            cairn_map_nodes_offset() + bytes, 16);
        uint64_t old_bytes = cairn_bytes_for(m->len, d->stride);
        next->cap = cap;
        next->count = m->len;
        next->stride = d->stride;
        next->valoff = d->valoff;
        if (old_bytes) {
            memcpy(cairn_map_nodes(next), cairn_map_nodes(d),
                   (size_t)old_bytes);
        }
        m->root = next;
    }
}

static uint64_t cairn_map_lower(const cairn_map *m, const void *key,
                                int (*cmp)(const void *, const void *)) {
    const cairn_map_data *d = (const cairn_map_data *)m->root;
    const uint8_t *nodes;
    uint64_t lo = 0;
    uint64_t hi = m->len;
    if (!d) return 0;
    nodes = cairn_map_nodes((cairn_map_data *)d);
    while (lo < hi) {
        uint64_t mid = lo + (hi - lo) / 2;
        int r = cmp(key, nodes + mid * d->stride);
        if (r < 0) hi = mid;
        else if (r > 0) lo = mid + 1;
        else return mid;
    }
    return lo;
}

void cairn_map_set(cairn_map *m, const void *key, const void *value,
                   uint64_t ksize, uint64_t vsize,
                   int (*cmp)(const void *, const void *)) {
    cairn_map_data *d;
    uint8_t *nodes;
    uint64_t pos;
    if (!m) return;
    cairn_map_ensure(m, ksize, vsize);
    d = (cairn_map_data *)m->root;
    nodes = cairn_map_nodes(d);
    pos = cairn_map_lower(m, key, cmp);
    if (pos < m->len && cmp(key, nodes + pos * d->stride) == 0) {
        if (vsize && value) {
            memcpy(nodes + pos * d->stride + d->valoff, value,
                   (size_t)vsize);
        }
        return;
    }
    if (pos < m->len) {
        memmove(nodes + (pos + 1) * d->stride, nodes + pos * d->stride,
                (size_t)((m->len - pos) * d->stride));
    }
    if (ksize && key) memcpy(nodes + pos * d->stride, key, (size_t)ksize);
    if (vsize && value) {
        memcpy(nodes + pos * d->stride + d->valoff, value, (size_t)vsize);
    }
    m->len++;
    d->count = m->len;
}

int cairn_map_get(const cairn_map *m, const void *key, void *out,
                  uint64_t ksize, uint64_t vsize,
                  int (*cmp)(const void *, const void *)) {
    const cairn_map_data *d;
    const uint8_t *nodes;
    uint64_t pos;
    (void)ksize;
    (void)vsize;
    if (!m || !m->root) return 0;
    pos = cairn_map_lower(m, key, cmp);
    if (pos >= m->len) return 0;
    d = (const cairn_map_data *)m->root;
    nodes = cairn_map_nodes((cairn_map_data *)d);
    if (cmp(key, nodes + pos * d->stride) != 0) return 0;
    if (out && vsize) {
        memcpy(out, nodes + pos * d->stride + d->valoff, (size_t)vsize);
    }
    return 1;
}

int cairn_map_del(cairn_map *m, const void *key, void *out,
                  uint64_t ksize, uint64_t vsize,
                  int (*cmp)(const void *, const void *)) {
    cairn_map_data *d;
    uint8_t *nodes;
    uint64_t pos;
    (void)ksize;
    if (!m || !m->root) return 0;
    pos = cairn_map_lower(m, key, cmp);
    if (pos >= m->len) return 0;
    d = (cairn_map_data *)m->root;
    nodes = cairn_map_nodes(d);
    if (cmp(key, nodes + pos * d->stride) != 0) return 0;
    if (out && vsize) {
        memcpy(out, nodes + pos * d->stride + d->valoff, (size_t)vsize);
    }
    if (pos + 1 < m->len) {
        memmove(nodes + pos * d->stride, nodes + (pos + 1) * d->stride,
                (size_t)((m->len - pos - 1) * d->stride));
    }
    m->len--;
    d->count = m->len;
    return 1;
}

int cairn_map_has(const cairn_map *m, const void *key, uint64_t ksize,
                  int (*cmp)(const void *, const void *)) {
    uint64_t pos;
    const cairn_map_data *d;
    const uint8_t *nodes;
    (void)ksize;
    if (!m || !m->root) return 0;
    pos = cairn_map_lower(m, key, cmp);
    if (pos >= m->len) return 0;
    d = (const cairn_map_data *)m->root;
    nodes = cairn_map_nodes((cairn_map_data *)d);
    return cmp(key, nodes + pos * d->stride) == 0;
}

void cairn_map_clear(cairn_map *m) {
    if (!m) return;
    m->len = 0;
    if (m->root) ((cairn_map_data *)m->root)->count = 0;
}

void cairn_map_keys(const cairn_map *m, cairn_vec *out, uint64_t ksize) {
    cairn_map_data *d;
    uint8_t *nodes;
    uint64_t i;
    if (!m || !out) return;
    out->len = 0;
    if (!m->root || m->len == 0) return;
    cairn_vec_reserve(out, m->len, ksize);
    d = (cairn_map_data *)m->root;
    nodes = cairn_map_nodes(d);
    for (i = 0; i < m->len; i++) {
        if (ksize) {
            memcpy(out->data + i * ksize, nodes + i * d->stride,
                   (size_t)ksize);
        }
    }
    out->len = m->len;
}

#define CAIRN_INT_CMP(SUFFIX, TYPE) \
int cairn_cmp_##SUFFIX(const void *a, const void *b) { \
    TYPE x; \
    TYPE y; \
    memcpy(&x, a, sizeof x); \
    memcpy(&y, b, sizeof y); \
    return (x > y) ? 1 : ((x < y) ? -1 : 0); \
}

CAIRN_INT_CMP(u8, uint8_t)
CAIRN_INT_CMP(u16, uint16_t)
CAIRN_INT_CMP(u32, uint32_t)
CAIRN_INT_CMP(u64, uint64_t)
CAIRN_INT_CMP(i8, int8_t)
CAIRN_INT_CMP(i16, int16_t)
CAIRN_INT_CMP(i32, int32_t)
CAIRN_INT_CMP(i64, int64_t)
CAIRN_INT_CMP(bool, uint8_t)

int cairn_cmp_str(const void *a, const void *b) {
    cairn_str x;
    cairn_str y;
    memcpy(&x, a, sizeof x);
    memcpy(&y, b, sizeof y);
    return cairn_str_cmp(x, y);
}

void cairn_sort_by(cairn_vec *v, uint64_t esize,
                   int (*cmp)(const void *, const void *)) {
    uint64_t n;
    uint64_t bytes;
    uint8_t *tmp;
    uint8_t *src;
    uint8_t *dst;
    uint64_t width;
    if (!v || v->len < 2 || esize == 0 || !v->data) return;
    n = v->len;
    bytes = cairn_bytes_for(n, esize);
    tmp = cairn_alloc_bytes(bytes);
    src = v->data;
    dst = tmp;
    width = 1;
    while (width < n) {
        uint64_t step = width > UINT64_MAX / 2 ? UINT64_MAX : width * 2;
        uint64_t lo = 0;
        for (;;) {
            uint64_t mid = width > n - lo ? n : lo + width;
            uint64_t hi = step > n - lo ? n : lo + step;
            uint64_t i = lo;
            uint64_t j = mid;
            uint64_t k = lo;
            while (i < mid && j < hi) {
                const void *left = src + i * esize;
                const void *right = src + j * esize;
                if (cmp(left, right) <= 0) {
                    memcpy(dst + k * esize, left, (size_t)esize);
                    i++;
                } else {
                    memcpy(dst + k * esize, right, (size_t)esize);
                    j++;
                }
                k++;
            }
            while (i < mid) {
                memcpy(dst + k * esize, src + i * esize, (size_t)esize);
                i++;
                k++;
            }
            while (j < hi) {
                memcpy(dst + k * esize, src + j * esize, (size_t)esize);
                j++;
                k++;
            }
            if (hi == n || lo > UINT64_MAX - step) break;
            lo += step;
        }
        {
            uint8_t *swap = src;
            src = dst;
            dst = swap;
        }
        if (width > UINT64_MAX / 2) break;
        width *= 2;
    }
    if (src != v->data) memcpy(v->data, src, (size_t)bytes);
}

void cairn_mem_swap(void *a, void *b, uint64_t size) {
    uint8_t *tmp;
    if (!a || !b || a == b || size == 0) return;
    tmp = (uint8_t *)cairn_alloc_bytes(size);
    memcpy(tmp, a, (size_t)size);
    memcpy(a, b, (size_t)size);
    memcpy(b, tmp, (size_t)size);
}

void cairn_mem_copy(cairn_slice dst, cairn_slice src, uint64_t esize,
                    const char *f, int l, int c) {
    uint64_t bytes;
    if (dst.len != src.len) cairn_bounds(dst.len, src.len, f, l, c);
    bytes = cairn_bytes_for(dst.len, esize);
    if (bytes && dst.data && src.data) {
        memmove((void *)dst.data, src.data, (size_t)bytes);
    }
}

void cairn_mem_fill(cairn_slice dst, const void *value, uint64_t esize) {
    uint8_t *tmp;
    uint64_t bytes;
    uint64_t i;
    if (!dst.data || dst.len == 0 || esize == 0 || !value) return;
    bytes = cairn_bytes_for(1, esize);
    tmp = (uint8_t *)cairn_alloc_bytes(bytes);
    memcpy(tmp, value, (size_t)bytes);
    for (i = 0; i < dst.len; i++) {
        memcpy((uint8_t *)dst.data + i * esize, tmp, (size_t)bytes);
    }
}

int cairn_mem_eq_bytes(cairn_slice a, cairn_slice b) {
    if (a.len != b.len) return 0;
    if (a.len == 0) return 1;
    return memcmp(a.data, b.data, (size_t)a.len) == 0;
}

void cairn_print_str(cairn_str s) {
    if (s.len && s.data) (void)fwrite(s.data, 1, (size_t)s.len, stdout);
}

void cairn_print_i64(int64_t v) {
    char tmp[32];
    uint64_t n = cairn_i64_decimal(v, tmp);
    (void)fwrite(tmp, 1, (size_t)n, stdout);
}

void cairn_print_u64(uint64_t v) {
    char tmp[32];
    uint64_t n = cairn_u64_decimal(v, tmp);
    (void)fwrite(tmp, 1, (size_t)n, stdout);
}

void cairn_print_bool(int v) {
    fputs(v ? "true" : "false", stdout);
}

void cairn_eprint_str(cairn_str s) {
    if (s.len && s.data) (void)fwrite(s.data, 1, (size_t)s.len, stderr);
}

void cairn_eprint_i64(int64_t v) {
    char tmp[32];
    uint64_t n = cairn_i64_decimal(v, tmp);
    (void)fwrite(tmp, 1, (size_t)n, stderr);
}

void cairn_eprint_u64(uint64_t v) {
    char tmp[32];
    uint64_t n = cairn_u64_decimal(v, tmp);
    (void)fwrite(tmp, 1, (size_t)n, stderr);
}

void cairn_eprint_bool(int v) {
    fputs(v ? "true" : "false", stderr);
}

static char *cairn_cstring(cairn_str s) {
    char *p;
    uint64_t n = s.len;
    if (n > (uint64_t)SIZE_MAX - 1) cairn_oom();
    p = (char *)cairn_alloc(n + 1, 1);
    if (n && s.data) memcpy(p, s.data, (size_t)n);
    p[n] = '\0';
    return p;
}

static void cairn_resource_add(int32_t fd) {
    cairn_resource *r;
    if (!cairn_region_current) return;
    r = (cairn_resource *)malloc(sizeof(*r));
    if (!r) return;
    r->fd = fd;
    r->prev = cairn_region_current->resources;
    cairn_region_current->resources = r;
}

/* A File opened in an ancestor region can be closed in a nested one. Remove the
   node wherever it lives so the ancestor exit does not close the fd twice. */
static void cairn_resource_remove(int32_t fd) {
    cairn_region *r = cairn_region_current;
    while (r) {
        cairn_resource **link = &r->resources;
        while (*link) {
            if ((*link)->fd == fd) {
                cairn_resource *node = *link;
                *link = node->prev;
                free(node);
                return;
            }
            link = &(*link)->prev;
        }
        r = r->parent;
    }
}

int cairn_io_open(cairn_str path, uint32_t mode, int32_t *fd) {
    int raw;
    if (mode == 0) {
        raw = open(cairn_cstring(path), O_RDONLY);
    } else if (mode == 1) {
        raw = open(cairn_cstring(path), O_WRONLY | O_CREAT | O_TRUNC, 0666);
    } else {
        return 1;
    }
    if (raw < 0) return errno ? errno : EIO;
    if (fd) *fd = (int32_t)raw;
    cairn_resource_add((int32_t)raw);
    return 0;
}

int cairn_io_close(int32_t fd) {
    int r = close((int)fd);
    if (r == 0) {
        cairn_resource_remove(fd);
        return 0;
    }
    return errno ? errno : EIO;
}

int cairn_io_read_all(int32_t fd, cairn_buf *out) {
    uint8_t chunk[8192];
    for (;;) {
        ssize_t n = read((int)fd, chunk, sizeof chunk);
        if (n == 0) return 0;
        if (n < 0) {
            if (errno == EINTR) continue;
            return errno ? errno : EIO;
        }
        if (out && out->len > UINT64_MAX - (uint64_t)n) cairn_oom();
        /* Grow geometrically, as every other container does. An exact size
           reserve here makes a whole file read quadratic in time and in the
           region it retains: a 10 MiB file allocates 6 GiB of chunks. */
        if (out && out->len + (uint64_t)n > out->cap) {
            uint64_t cap = out->cap ? out->cap : 65536;
            while (cap < out->len + (uint64_t)n) cap = cairn_grow_cap(cap);
            cairn_buf_reserve(out, cap);
        }
        if (out) {
            memcpy(out->data + out->len, chunk, (size_t)n);
            out->len += (uint64_t)n;
        }
    }
}

int cairn_io_write_all(int32_t fd, cairn_slice data) {
    uint64_t offset = 0;
    while (offset < data.len) {
        uint64_t left = data.len - offset;
        size_t want = left > (uint64_t)8192 ? (size_t)8192 : (size_t)left;
        ssize_t n = write((int)fd, (const uint8_t *)data.data + offset, want);
        if (n < 0) {
            if (errno == EINTR) continue;
            return errno ? errno : EIO;
        }
        if (n == 0) return EIO;
        offset += (uint64_t)n;
    }
    return 0;
}

void cairn_io_stdin_bytes(cairn_buf *out) {
    (void)cairn_io_read_all(0, out);
}

void cairn_os_args(cairn_vec *out) {
    int count;
    int i;
    if (!out) return;
    count = cairn_argc > 1 ? cairn_argc - 1 : 0;
    out->len = 0;
    cairn_vec_reserve(out, (uint64_t)count, sizeof(cairn_str));
    for (i = 1; i < cairn_argc; i++) {
        cairn_str s;
        s.data = (const uint8_t *)cairn_argv[i];
        s.len = (uint64_t)strlen(cairn_argv[i]);
        memcpy(out->data + (uint64_t)(i - 1) * sizeof(cairn_str),
               &s, sizeof(s));
    }
    out->len = (uint64_t)count;
}

int cairn_os_env(cairn_str name, cairn_str *out) {
    char *key = cairn_cstring(name);
    char *value = getenv(key);
    if (!value) return 0;
    if (out) {
        out->data = (const uint8_t *)value;
        out->len = (uint64_t)strlen(value);
    }
    return 1;
}

_Noreturn void cairn_os_exit(int32_t code) {
    fflush(stdout);
    fflush(stderr);
    exit((int)code);
}

void cairn_os_trap_at(cairn_str msg, const char *f, int l, int c) {
    cairn_trap("T0004", "explicit trap", f, l, c,
               "%.*s", CAIRN_STR_ARGS(msg));
}

_Noreturn void cairn_os_trap(cairn_str msg) {
    cairn_os_trap_at(msg, "<unknown>", 0, 0);
    abort();
}

int cairn_os_spawn(cairn_slice argv, int32_t *status) {
    char **args;
    uint64_t i;
    pid_t pid;
    int wstatus = 0;
    pid_t waited;
    if (argv.len == 0) return EINVAL;
    if (argv.len > (uint64_t)SIZE_MAX / sizeof(char *) - 1) return E2BIG;
    args = (char **)cairn_alloc((argv.len + 1) * (uint64_t)sizeof(char *), 16);
    for (i = 0; i < argv.len; i++) {
        cairn_str s;
        memcpy(&s, (const uint8_t *)argv.data + i * sizeof(cairn_str),
               sizeof(s));
        args[i] = cairn_cstring(s);
    }
    args[argv.len] = NULL;
    pid = fork();
    if (pid < 0) return errno ? errno : EAGAIN;
    if (pid == 0) {
        execvp(args[0], args);
        _exit(127);
    }
    do {
        waited = waitpid(pid, &wstatus, 0);
    } while (waited < 0 && errno == EINTR);
    if (waited < 0) return errno ? errno : ECHILD;
    if (WIFEXITED(wstatus)) {
        if (status) *status = (int32_t)WEXITSTATUS(wstatus);
    } else if (WIFSIGNALED(wstatus)) {
        if (status) *status = (int32_t)(128 + WTERMSIG(wstatus));
    } else if (status) {
        *status = 1;
    }
    return 0;
}

void cairn_test_assert(int cond, cairn_str msg, const char *f, int l, int c) {
    if (cond) return;
    cairn_trap("T0004", "assertion failed", f, l, c,
               "%.*s", CAIRN_STR_ARGS(msg));
}

void cairn_test_eq_i64(int64_t a, int64_t b, const char *f, int l, int c) {
    if (a == b) return;
    cairn_trap("T0004", "i64 values differ", f, l, c,
               "(%" PRId64 ", %" PRId64 ")", a, b);
}

void cairn_test_eq_u64(uint64_t a, uint64_t b, const char *f, int l, int c) {
    if (a == b) return;
    cairn_trap("T0004", "u64 values differ", f, l, c,
               "(%" PRIu64 ", %" PRIu64 ")", a, b);
}

void cairn_test_eq_str(cairn_str a, cairn_str b, const char *f, int l, int c) {
    if (cairn_str_eq(a, b)) return;
    cairn_trap("T0004", "str values differ", f, l, c,
               "(\"%.*s\", \"%.*s\")", CAIRN_STR_ARGS(a), CAIRN_STR_ARGS(b));
}

void cairn_test_eq_bytes(cairn_slice a, cairn_slice b,
                         const char *f, int l, int c) {
    if (cairn_mem_eq_bytes(a, b)) return;
    cairn_trap("T0004", "bytes differ", f, l, c,
               "(len %" PRIu64 ", len %" PRIu64 ")", a.len, b.len);
}

_Noreturn void cairn_test_fail(cairn_str msg, const char *f, int l, int c) {
    cairn_trap("T0004", "test failed", f, l, c,
               "%.*s", CAIRN_STR_ARGS(msg));
    abort();
}

int main(int argc, char **argv) {
    cairn_init(argc, argv);
    return (int)cairn_main();
}
'''
