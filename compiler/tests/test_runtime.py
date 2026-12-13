import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from compiler.cairn.runtime import RUNTIME_C

ROOT = Path(__file__).resolve().parents[2]
SMOKE = ROOT / "compiler" / "tests" / "runtime_smoke.c"
CC = os.environ.get("CC", "cc")
CFLAGS = [
    "-std=gnu11",
    "-O2",
    "-Wall",
    "-Wextra",
    "-fno-strict-aliasing",
]
STRING_HELPER = (
    "#define S(lit) ((cairn_str){(const uint8_t *)(lit), sizeof(lit) - 1})\n"
)


def c_trunc_div(a: int, b: int) -> int:
    q = abs(a) // abs(b)
    return -q if (a < 0) != (b < 0) else q


class RuntimeTests(unittest.TestCase):
    def compile(self, directory: Path, main_source: str, name: str = "prog") -> Path:
        source = directory / (name + ".c")
        binary = directory / name
        source.write_text(RUNTIME_C + "\n" + STRING_HELPER + main_source)
        result = subprocess.run(
            [CC, *CFLAGS, "-o", str(binary), str(source), "-lm"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("warning:", result.stderr)
        self.assertNotIn("error:", result.stderr)
        return binary

    def execute(self, binary: Path, args=(), stdin=None, env=None):
        return subprocess.run(
            [str(binary), *args],
            input=stdin,
            capture_output=True,
            text=True,
            env=env,
            timeout=30,
        )

    def test_smoke_program(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            source = directory / "smoke.c"
            binary = directory / "smoke"
            source.write_text(RUNTIME_C + "\n" + SMOKE.read_text())
            compiled = subprocess.run(
                [CC, *CFLAGS, "-o", str(binary), str(source), "-lm"],
                capture_output=True,
                text=True,
            )
            self.assertEqual(compiled.returncode, 0, compiled.stderr)
            self.assertNotIn("warning:", compiled.stderr)
            result = self.execute(binary)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(
                result.stdout,
                "arith 127/-31000/1000000/-3/-2/9/18446744073709551615/240/142/6/7\n"
                "vec 1,40,20,30 pop=1\n"
                "buf abc1234-5 len=9\n"
                "str 1,-1,cd,1,2,0,-92233720368547758080,"
                "18446744073709551615,16654208175385433931,1\n"
                "map aaa,mmm,xyz,1,1,9,1,2\n"
                "sort 1,3,5,0,2,4,\n"
                "regions ok\n"
                "mem 22,11,0\n"
                "true false\n",
            )

    def test_checked_arithmetic_all_widths(self):
        widths = [
            ("i8", "int8_t", "-60", "2", -60, 2, True),
            ("i16", "int16_t", "-16000", "2", -16000, 2, True),
            ("i32", "int32_t", "-1000000", "3", -1000000, 3, True),
            ("i64", "int64_t", "-1000000000000LL", "7", -1000000000000, 7, True),
            ("u8", "uint8_t", "80", "3", 80, 3, False),
            ("u16", "uint16_t", "20000", "3", 20000, 3, False),
            ("u32", "uint32_t", "1000000000u", "3", 1000000000, 3, False),
            ("u64", "uint64_t", "1000000000000ULL", "7", 1000000000000, 7, False),
        ]
        pieces = []
        expected = []
        for suffix, ctype, a_lit, b_lit, a, b, signed in widths:
            call_a = f"({ctype}){a_lit}"
            call_b = f"({ctype}){b_lit}"
            expression = (
                f'cairn_print_str(S("{suffix}:"));\n'
                f'cairn_print_i64(cairn_add_{suffix}({call_a}, {call_b}, "t", 1, 1));\n'
                f'cairn_print_str(S(","));\n'
                f'cairn_print_i64(cairn_sub_{suffix}({call_a}, {call_b}, "t", 1, 1));\n'
                f'cairn_print_str(S(","));\n'
                f'cairn_print_i64(cairn_mul_{suffix}({call_a}, {call_b}, "t", 1, 1));\n'
                f'cairn_print_str(S(","));\n'
                f'cairn_print_i64(cairn_div_{suffix}({call_a}, {call_b}, "t", 1, 1));\n'
                f'cairn_print_str(S(","));\n'
                f'cairn_print_i64(cairn_rem_{suffix}({call_a}, {call_b}, "t", 1, 1));\n'
            )
            values = [a + b, a - b, a * b, c_trunc_div(a, b), a - c_trunc_div(a, b) * b]
            if signed:
                expression += (
                    f'cairn_print_str(S(","));\n'
                    f'cairn_print_i64(cairn_neg_{suffix}({call_a}, "t", 1, 1));\n'
                )
                values.append(-a)
            expression += 'cairn_print_str(S("\\n"));\n'
            pieces.append(expression)
            expected.append(f"{suffix}:" + ",".join(str(v) for v in values))
        with tempfile.TemporaryDirectory() as tmp:
            binary = self.compile(Path(tmp), "int32_t cairn_main(void) {\n" + "".join(pieces) + "return 0;\n}\n")
            result = self.execute(binary)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, "\n".join(expected) + "\n")

    def test_vec_take_remove_copy_and_empty(self):
        source = r'''
int32_t cairn_main(void) {
    cairn_vec v;
    cairn_vec dst;
    cairn_vec empty;
    int64_t values[4] = {10, 20, 30, 40};
    int64_t x = 99;
    int64_t out = 0;
    uint64_t i;
    v.data = NULL; v.len = 0; v.cap = 0;
    dst.data = NULL; dst.len = 0; dst.cap = 0;
    empty.data = NULL; empty.len = 0; empty.cap = 0;
    for (i = 0; i < 4; i++) cairn_vec_push(&v, &values[i], 8);
    cairn_vec_insert(&v, 2, &x, 8, "t", 1, 1);
    cairn_print_str(S("take="));
    cairn_print_u64((uint64_t)cairn_vec_take(&v, 1, &out, 8, "t", 1, 1));
    cairn_print_str(S(","));
    cairn_print_i64(out);
    cairn_vec_remove(&v, 0, &out, 8, "t", 1, 1);
    cairn_print_str(S(" remove="));
    cairn_print_i64(out);
    cairn_print_str(S(" pop="));
    cairn_print_u64((uint64_t)cairn_vec_pop(&v, &out, 8));
    cairn_print_str(S(","));
    cairn_print_i64(out);
    cairn_print_str(S(" miss="));
    cairn_print_u64((uint64_t)cairn_vec_take(&v, 99, &out, 8, "t", 1, 1));
    cairn_print_str(S(" empty="));
    cairn_print_u64((uint64_t)cairn_vec_pop(&empty, &out, 8));
    cairn_print_str(S(","));
    cairn_print_u64((uint64_t)cairn_vec_take(&empty, 0, &out, 8, "t", 1, 1));
    cairn_print_str(S("\nlen="));
    cairn_print_u64(v.len);
    cairn_print_str(S(" cap="));
    cairn_print_u64(v.cap);
    cairn_print_str(S(" elems="));
    for (i = 0; i < v.len; i++) {
        cairn_print_i64(((int64_t *)v.data)[i]);
        cairn_print_str(S(","));
    }
    cairn_vec_copy(&dst, &v, 8);
    cairn_print_str(S(" copy="));
    for (i = 0; i < dst.len; i++) {
        cairn_print_i64(((int64_t *)dst.data)[i]);
        cairn_print_str(S(","));
    }
    cairn_vec_clear(&dst);
    cairn_print_str(S(" cleared="));
    cairn_print_u64(dst.len);
    cairn_print_str(S(","));
    cairn_print_u64(dst.cap);
    cairn_vec_reserve(&dst, 10, 8);
    cairn_print_str(S(" reserved="));
    cairn_print_u64(dst.cap);
    cairn_print_str(S("\n"));
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            binary = self.compile(Path(tmp), source)
            result = self.execute(binary)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(
                result.stdout,
                "take=1,20 remove=10 pop=1,30 miss=0 empty=0,0\n"
                "len=2 cap=8 elems=40,99, copy=40,99, cleared=0,2 reserved=10\n",
            )

    def test_map_order_and_comparators(self):
        comparators = [
            ("u8", "uint8_t", "1", "2", -1),
            ("u16", "uint16_t", "1", "2", -1),
            ("u32", "uint32_t", "1", "2", -1),
            ("u64", "uint64_t", "1", "2", -1),
            ("i8", "int8_t", "-1", "1", -1),
            ("i16", "int16_t", "-1", "1", -1),
            ("i32", "int32_t", "-1", "1", -1),
            ("i64", "int64_t", "-1", "1", -1),
            ("bool", "uint8_t", "0", "1", -1),
        ]
        pieces = []
        for suffix, ctype, a, b, _ in comparators:
            pieces.append(
                f"{{ {ctype} x = {a}, y = {b}; "
                f'cairn_print_i64(cairn_cmp_{suffix}(&x, &y)); }}\n'
            )
        pieces.append(
            '{ cairn_str x = S("a"), y = S("b"); '
            'cairn_print_i64(cairn_cmp_str(&x, &y)); }\n'
        )
        source = r'''
int32_t cairn_main(void) {
    cairn_map m;
    cairn_map sm;
    cairn_map bm;
    cairn_vec keys;
    int64_t in[5] = {5, 1, 9, 3, 7};
    int64_t k;
    int64_t value = 0;
    uint64_t i;
    cairn_str word;
    uint8_t flag;
    m.root = NULL; m.len = 0;
    sm.root = NULL; sm.len = 0;
    bm.root = NULL; bm.len = 0;
    keys.data = NULL; keys.len = 0; keys.cap = 0;
    for (i = 0; i < 5; i++) {
        k = in[i];
        value = k * 10;
        cairn_map_set(&m, &k, &value, 8, 8, cairn_cmp_i64);
    }
    cairn_map_keys(&m, &keys, 8);
    cairn_print_str(S("order="));
    for (i = 0; i < keys.len; i++) {
        cairn_print_i64(((int64_t *)keys.data)[i]);
        cairn_print_str(S(","));
    }
    k = 5;
    cairn_print_str(S(" get="));
    cairn_print_u64((uint64_t)cairn_map_get(&m, &k, &value, 8, 8, cairn_cmp_i64));
    cairn_print_str(S(","));
    cairn_print_i64(value);
    k = 4;
    cairn_print_str(S(" miss="));
    cairn_print_u64((uint64_t)cairn_map_has(&m, &k, 8, cairn_cmp_i64));
    k = 3;
    cairn_print_str(S(" del="));
    cairn_print_u64((uint64_t)cairn_map_del(&m, &k, &value, 8, 8, cairn_cmp_i64));
    cairn_print_str(S(","));
    cairn_print_i64(value);
    cairn_print_str(S(" len="));
    cairn_print_u64(m.len);
    k = 3;
    cairn_map_set(&m, &k, &value, 8, 8, cairn_cmp_i64);
    cairn_print_str(S(" replaced="));
    cairn_print_u64(m.len);
    cairn_map_clear(&m);
    cairn_print_str(S(" cleared="));
    cairn_print_u64(m.len);
    cairn_print_str(S("\n"));

    word = S("b"); value = 2;
    cairn_map_set(&sm, &word, &value, sizeof(word), 8, cairn_cmp_str);
    word = S("a"); value = 1;
    cairn_map_set(&sm, &word, &value, sizeof(word), 8, cairn_cmp_str);
    word = S("c"); value = 3;
    cairn_map_set(&sm, &word, &value, sizeof(word), 8, cairn_cmp_str);
    cairn_map_keys(&sm, &keys, sizeof(cairn_str));
    cairn_print_str(S(" str="));
    for (i = 0; i < keys.len; i++) {
        cairn_print_str(((cairn_str *)keys.data)[i]);
        cairn_print_str(S(","));
    }
    flag = 1; value = 11;
    cairn_map_set(&bm, &flag, &value, 1, 8, cairn_cmp_bool);
    flag = 0; value = 22;
    cairn_map_set(&bm, &flag, &value, 1, 8, cairn_cmp_bool);
    cairn_map_keys(&bm, &keys, 1);
    cairn_print_str(S(" bool="));
    for (i = 0; i < keys.len; i++) {
        cairn_print_u64(((uint8_t *)keys.data)[i]);
        cairn_print_str(S(","));
    }
    cairn_print_str(S(" cmp="));
''' + "".join(pieces) + r'''
    cairn_print_str(S("\n"));
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            binary = self.compile(Path(tmp), source)
            result = self.execute(binary)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(
                result.stdout,
                "order=1,3,5,7,9, get=1,50 miss=0 del=1,30 len=4 replaced=5 cleared=0\n"
                " str=a,b,c, bool=0,1, cmp=-1-1-1-1-1-1-1-1-1-1\n",
            )

    def test_stable_sort(self):
        source = r'''
struct item { int64_t key; int64_t id; };
static int by_key(const void *a, const void *b) {
    const struct item *x = (const struct item *)a;
    const struct item *y = (const struct item *)b;
    return x->key < y->key ? -1 : (x->key > y->key ? 1 : 0);
}
int32_t cairn_main(void) {
    int64_t in[12] = {2, 1, 2, 1, 3, 1, 2, 3, 1, 2, 3, 1};
    struct item items[12];
    cairn_vec v;
    uint64_t i;
    v.data = NULL; v.len = 0; v.cap = 0;
    for (i = 0; i < 12; i++) {
        items[i].key = in[i];
        items[i].id = (int64_t)i;
    }
    cairn_vec_reserve(&v, 12, sizeof(items[0]));
    memcpy(v.data, items, sizeof(items));
    v.len = 12;
    cairn_sort_by(&v, sizeof(items[0]), by_key);
    for (i = 0; i < v.len; i++) {
        cairn_print_i64(((struct item *)v.data)[i].id);
        cairn_print_str(S(","));
    }
    cairn_print_str(S("\n"));
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            binary = self.compile(Path(tmp), source)
            result = self.execute(binary)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, "1,3,5,8,11,0,2,6,9,4,7,10,\n")

    def test_string_operations(self):
        source = r'''
int32_t cairn_main(void) {
    int64_t i = 0;
    uint64_t u = 0;
    uint64_t at = 77;
    cairn_str empty = cairn_str_sub(S("abc"), 3, 3, "t", 1, 1);
    cairn_slice bad = {(const void *)"a\200", 2};
    cairn_slice sur = {(const void *)"\355\240\200", 3};
    cairn_slice good = {(const void *)"\360\237\230\200", 4};
    cairn_print_str(S("eq="));
    cairn_print_u64((uint64_t)cairn_str_eq(S(""), S("")));
    cairn_print_str(S(","));
    cairn_print_u64((uint64_t)cairn_str_eq(S("a"), S("ab")));
    cairn_print_str(S(" cmp="));
    cairn_print_i64(cairn_str_cmp(S("a"), S("aa")));
    cairn_print_str(S(","));
    cairn_print_i64(cairn_str_cmp(S("b"), S("a")));
    cairn_print_str(S(","));
    cairn_print_i64(cairn_str_cmp(S("a"), S("a")));
    cairn_print_str(S(" empty_len="));
    cairn_print_u64(empty.len);
    cairn_print_str(S(" find="));
    cairn_print_u64((uint64_t)cairn_str_find(S("abc"), S(""), &at));
    cairn_print_str(S(","));
    cairn_print_u64(at);
    cairn_print_str(S(","));
    cairn_print_u64((uint64_t)cairn_str_find(S("abc"), S("z"), &at));
    cairn_print_str(S(" parse="));
    cairn_print_u64((uint64_t)cairn_str_parse_i64(S(""), &i));
    cairn_print_str(S(","));
    cairn_print_u64((uint64_t)cairn_str_parse_i64(S("+1"), &i));
    cairn_print_str(S(","));
    cairn_print_u64((uint64_t)cairn_str_parse_i64(S("-9223372036854775809"), &i));
    cairn_print_str(S(","));
    cairn_print_u64((uint64_t)cairn_str_parse_i64(S(" 42"), &i));
    cairn_print_str(S(","));
    cairn_print_u64((uint64_t)cairn_str_parse_u64(S("18446744073709551616"), &u));
    cairn_print_str(S(","));
    cairn_print_u64((uint64_t)cairn_str_parse_u64(S("007"), &u));
    cairn_print_str(S(","));
    cairn_print_u64(u);
    cairn_print_str(S(" hash="));
    cairn_print_u64(cairn_str_hash(S("abc")));
    cairn_print_str(S(" utf8="));
    cairn_print_u64((uint64_t)cairn_str_utf8_valid(good));
    cairn_print_u64((uint64_t)cairn_str_utf8_valid(bad));
    cairn_print_u64((uint64_t)cairn_str_utf8_valid(sur));
    cairn_print_str(S("\n"));
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            binary = self.compile(Path(tmp), source)
            result = self.execute(binary)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(
                result.stdout,
                "eq=1,0 cmp=-1,1,0 empty_len=0 find=1,0,0 "
                "parse=1,1,2,1,2,0,7 hash=16654208175385433931 utf8=100\n",
            )

    def test_regions_and_alignment(self):
        source = r'''
int32_t cairn_main(void) {
    uint64_t aligns[6] = {1, 2, 4, 8, 16, 64};
    uint64_t ok = 1;
    uint64_t i;
    for (i = 0; i < 6; i++) {
        void *p = cairn_alloc(0, aligns[i]);
        void *q = cairn_alloc(1, aligns[i]);
        if (!p || !q || ((uintptr_t)p % aligns[i]) != 0 ||
            ((uintptr_t)q % aligns[i]) != 0 || p == q) ok = 0;
    }
    for (i = 0; i < 5000; i++) {
        uint64_t k;
        cairn_region_enter();
        for (k = 0; k < 32; k++) (void)cairn_alloc(48, 8);
        cairn_region_exit();
    }
    cairn_region_enter();
    {
        uint8_t *outer = (uint8_t *)cairn_alloc(8, 8);
        memset(outer, 7, 8);
        cairn_region_enter();
        (void)cairn_alloc(4096, 16);
        cairn_region_exit();
        for (i = 0; i < 8; i++) if (outer[i] != 7) ok = 0;
        (void)cairn_alloc(16, 8);
    }
    cairn_region_exit();
    {
        int32_t fd = -1;
        int opened;
        cairn_region_enter();
        opened = cairn_io_open(S("/dev/null"), 0, &fd);
        cairn_region_exit();
        cairn_print_str(S(" fd="));
        cairn_print_u64((uint64_t)(opened == 0 && cairn_io_close(fd) != 0));
    }
    cairn_print_str(S("\nregion ok="));
    cairn_print_u64(ok);
    cairn_print_str(S("\n"));
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            binary = self.compile(Path(tmp), source)
            result = self.execute(binary)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, " fd=1\nregion ok=1\n")

    def test_io_os_and_mem(self):
        source = r'''
int32_t cairn_main(void) {
    cairn_vec args;
    cairn_str *av;
    cairn_str path;
    cairn_str env;
    cairn_str line;
    cairn_buf out;
    cairn_buf input;
    cairn_str av_spawn[3];
    cairn_slice spawn_slice;
    int32_t fd = -1;
    int32_t status = -1;
    int open_result;
    int write_result;
    uint8_t a[4] = {1, 2, 3, 4};
    uint8_t c[4] = {5, 6, 7, 8};
    cairn_slice as = {(void *)a, 4};
    cairn_slice cs = {(void *)c, 4};
    int64_t x = 11;
    int64_t y = 22;
    uint8_t nine = 9;
    args.data = NULL; args.len = 0; args.cap = 0;
    out.data = NULL; out.len = 0; out.cap = 0;
    input.data = NULL; input.len = 0; input.cap = 0;
    env.data = NULL; env.len = 0;
    cairn_os_args(&args);
    av = (cairn_str *)args.data;
    path = av[0];
    open_result = cairn_io_open(path, 1, &fd);
    cairn_buf_push_str(&out, S("hello"));
    write_result = cairn_io_write_all(fd, (cairn_slice){out.data, out.len});
    cairn_print_str(S("io="));
    cairn_print_u64((uint64_t)open_result);
    cairn_print_str(S(","));
    cairn_print_u64((uint64_t)write_result);
    cairn_print_str(S(","));
    cairn_print_u64((uint64_t)cairn_io_close(fd));
    fd = -1;
    cairn_print_str(S(","));
    cairn_print_u64((uint64_t)cairn_io_open(path, 0, &fd));
    out.len = 0;
    cairn_print_str(S(","));
    cairn_print_u64((uint64_t)cairn_io_read_all(fd, &out));
    line = cairn_buf_str(&out);
    cairn_print_str(S(" "));
    cairn_print_str(line);
    cairn_print_str(S(" close="));
    cairn_print_u64((uint64_t)cairn_io_close(fd));
    cairn_print_str(S(" args="));
    cairn_print_u64(args.len);
    cairn_print_str(S(" "));
    cairn_print_str(av[1]);
    cairn_print_str(S(" "));
    cairn_print_str(av[2]);
    cairn_print_str(S(" env="));
    cairn_print_u64((uint64_t)cairn_os_env(S("CAIRN_TEST_VAR"), &env));
    cairn_print_str(S(" "));
    cairn_print_str(env);
    cairn_io_stdin_bytes(&input);
    cairn_print_str(S(" stdin="));
    cairn_print_str(cairn_buf_str(&input));
    av_spawn[0] = S("/bin/sh");
    av_spawn[1] = S("-c");
    av_spawn[2] = S("exit 7");
    spawn_slice.data = av_spawn;
    spawn_slice.len = 3;
    cairn_print_str(S(" spawn="));
    open_result = cairn_os_spawn(spawn_slice, &status);
    cairn_print_u64((uint64_t)open_result);
    cairn_print_str(S(","));
    cairn_print_i64(status);
    cairn_mem_swap(&x, &y, 8);
    cairn_mem_copy(as, cs, 1, "t", 1, 1);
    cairn_mem_fill(as, &nine, 1);
    cairn_print_str(S(" mem="));
    cairn_print_i64(x);
    cairn_print_str(S(","));
    cairn_print_i64(y);
    cairn_print_str(S(","));
    cairn_print_u64((uint64_t)cairn_mem_eq_bytes(as, cs));
    cairn_print_str(S("\n"));
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            binary = self.compile(directory, source)
            target = directory / "data.txt"
            env = dict(os.environ, CAIRN_TEST_VAR="works")
            result = self.execute(
                binary,
                args=(str(target), "alpha", "beta"),
                stdin="hi",
                env=env,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(
                result.stdout,
                "io=0,0,0,0,0 hello close=0 args=3 alpha beta "
                "env=1 works stdin=hi spawn=0,7 mem=22,11,0\n",
            )
            self.assertEqual(target.read_text(), "hello")

    def test_traps_in_subprocesses(self):
        cases = [
            (
                "T0001",
                'cairn_bounds(9, 8, "src/main.crn", 42, 9);',
                "trap: T0001 bounds at src/main.crn:42:9 (index 9, len 8)",
            ),
            (
                "T0002",
                'cairn_add_i8(127, 1, "src/main.crn", 1, 1);',
                "trap: T0002 overflow at src/main.crn:1:1 (op add_i8)",
            ),
            (
                "T0003",
                'cairn_div_i64(INT64_MIN, -1, "src/main.crn", 1, 1);',
                "trap: T0003 division by zero at src/main.crn:1:1 (op div_i64)",
            ),
            (
                "T0004",
                'cairn_os_trap(S("boom"));',
                "trap: T0004 explicit trap at <unknown>:0:0 boom",
            ),
            (
                "T0006",
                'cairn_shift(8, 8, "src/main.crn", 3, 5);',
                "trap: T0006 shift amount too large at src/main.crn:3:5 "
                "(amount 8, width 8)",
            ),
            (
                "T0005",
                'for (int i = 0; i < 4001; i++) '
                'cairn_enter("f", "src/main.crn", 1, 1);',
                "trap: T0005 stack exhausted at src/main.crn:1:1 (function f)",
            ),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            for code, body, expected in cases:
                with self.subTest(code=code):
                    binary = self.compile(
                        directory,
                        "int32_t cairn_main(void) { " + body + " return 0; }\n",
                        name="trap_" + code,
                    )
                    result = self.execute(binary)
                    self.assertEqual(result.returncode, 101, result.stderr)
                    self.assertEqual(result.stdout, "")
                    self.assertEqual(result.stderr.splitlines()[0], expected)

    def test_stack_limit_allows_4000_calls(self):
        source = r'''
int32_t cairn_main(void) {
    int i;
    for (i = 0; i < 4000; i++) cairn_enter("f", "src/main.crn", 1, 1);
    for (i = 0; i < 4000; i++) cairn_leave();
    cairn_print_str(S("depth ok\n"));
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            binary = self.compile(Path(tmp), source)
            result = self.execute(binary)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, "depth ok\n")

    def test_read_all_grows_geometrically(self):
        """A whole file read must stay linear in time and in region memory.

        `cairn_io_read_all` reserves from a buffer, and the region retains every
        run a buffer grows through. Reserving the exact length per 8 KiB read
        makes the arena hold N*N/16384 bytes: a 10 MiB file needs 6 GiB. Doubling
        keeps the total under 2N plus one run, so this asserts the arena stays a
        small multiple of the file size.
        """
        source = r'''
static uint64_t arena_bytes(void) {
    uint64_t total = 0;
    cairn_chunk *ch = cairn_program_region.chunks;
    while (ch) {
        total += (uint64_t)(ch->limit - ch->storage);
        ch = ch->prev;
    }
    return total;
}

int32_t cairn_main(void) {
    cairn_vec args;
    cairn_str *av;
    cairn_str path;
    cairn_buf out;
    int32_t fd = -1;
    int opened;
    uint64_t arena;
    args.data = NULL;
    args.len = 0;
    args.cap = 0;
    cairn_os_args(&args);
    if (args.len < 1) return 2;
    av = (cairn_str *)args.data;
    path = av[0];
    out.data = NULL;
    out.len = 0;
    out.cap = 0;
    opened = cairn_io_open(path, 0, &fd);
    if (opened != 0) return 3;
    if (cairn_io_read_all(fd, &out) != 0) return 4;
    if (cairn_io_close(fd) != 0) return 5;
    arena = arena_bytes();
    cairn_print_u64(out.len);
    cairn_print_str(S(" cap_within_2x="));
    cairn_print_u64(out.cap <= 2 * out.len ? 1u : 0u);
    cairn_print_str(S(" arena_within_4x="));
    cairn_print_u64(arena <= 4 * out.len ? 1u : 0u);
    cairn_print_str(S(" bytes_ok="));
    cairn_print_u64(out.len == 4194304 && out.data[0] == 'a'
                        && out.data[out.len - 1] == 'z' ? 1u : 0u);
    cairn_print_str(S("\n"));
    return 0;
}
'''
        size = 4 * 1024 * 1024
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            body = bytearray(b"a" + b"x" * (size - 2) + b"z")
            data = directory / "data.bin"
            data.write_bytes(bytes(body))
            binary = self.compile(directory, source)
            result = self.execute(binary, args=[str(data)])
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(
                result.stdout,
                "4194304 cap_within_2x=1 arena_within_4x=1 bytes_ok=1\n",
            )

    def test_test_helpers_trap(self):
        cases = [
            (
                'cairn_test_assert(0, S("bad"), "src/main.crn", 2, 3);',
                "trap: T0004 assertion failed at src/main.crn:2:3 bad",
            ),
            (
                'cairn_test_fail(S("nope"), "src/main.crn", 4, 5);',
                "trap: T0004 test failed at src/main.crn:4:5 nope",
            ),
            (
                'cairn_test_eq_i64(1, 2, "src/main.crn", 6, 7);',
                "trap: T0004 i64 values differ at src/main.crn:6:7 (1, 2)",
            ),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            for i, (body, expected) in enumerate(cases):
                with self.subTest(index=i):
                    binary = self.compile(
                        directory,
                        "int32_t cairn_main(void) { " + body + " return 0; }\n",
                        name="testfail_" + str(i),
                    )
                    result = self.execute(binary)
                    self.assertEqual(result.returncode, 101, result.stderr)
                    self.assertEqual(result.stderr.splitlines()[0], expected)


    def test_file_close_in_child_region_removes_ancestor_resource(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            outer = directory / "outer.txt"
            reused = directory / "reused.txt"
            outer.write_text("")
            source = r'''
static uint64_t resource_count(cairn_region *region) {
    uint64_t n = 0;
    cairn_resource *node = region->resources;
    while (node) { n++; node = node->prev; }
    return n;
}
int32_t cairn_main(void) {
    uint8_t bytes[5] = {'h', 'e', 'l', 'l', 'o'};
    cairn_slice payload = {(void *)bytes, 5};
    int32_t fd = -1;
    int32_t second = -1;
    uint64_t ok = 1;
    cairn_region_enter();
    if (cairn_io_open(S("OUTER_PATH"), 1, &fd) != 0) ok = 0;
    if (resource_count(cairn_region_current) != 1) ok = 0;
    cairn_region_enter();
    if (cairn_io_close(fd) != 0) ok = 0;
    if (resource_count(cairn_region_current) != 0) ok = 0;
    if (resource_count(cairn_region_current->parent) != 0) ok = 0;
    cairn_region_exit();
    if (resource_count(cairn_region_current) != 0) ok = 0;
    if (cairn_io_open(S("REUSED_PATH"), 1, &second) != 0) ok = 0;
    if (resource_count(cairn_region_current) != 1) ok = 0;
    if (cairn_io_write_all(second, payload) != 0) ok = 0;
    if (cairn_io_close(second) != 0) ok = 0;
    if (resource_count(cairn_region_current) != 0) ok = 0;
    cairn_region_exit();
    cairn_print_str(S("closed_in_child="));
    cairn_print_u64(ok);
    cairn_print_str(S("\n"));
    return 0;
}
'''.replace("OUTER_PATH", str(outer)).replace("REUSED_PATH", str(reused))
            binary = self.compile(directory, source)
            result = self.execute(binary)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, "closed_in_child=1\n")
            self.assertEqual(outer.read_text(), "")
            self.assertEqual(reused.read_text(), "hello")

    def test_alloc_alignment_sizes_one_to_64_and_region_churn(self):
        source = r'''
int32_t cairn_main(void) {
    uint64_t aligns[5] = {1, 2, 4, 8, 16};
    void *ptrs[320];
    uint64_t count = 0;
    uint64_t ok = 1;
    uint64_t a;
    uint64_t size;
    uint64_t i;
    uint64_t j;
    for (a = 0; a < 5; a++) {
        for (size = 1; size <= 64; size++) {
            void *p = cairn_alloc(size, aligns[a]);
            if (!p) { ok = 0; continue; }
            if (((uintptr_t)p % aligns[a]) != 0) ok = 0;
            for (j = 0; j < count; j++) if (p == ptrs[j]) ok = 0;
            memset(p, (int)(size & 0xffu), (size_t)size);
            for (j = 0; j < size; j++) {
                if (((uint8_t *)p)[j] != (uint8_t)(size & 0xffu)) ok = 0;
            }
            ptrs[count++] = p;
        }
    }
    for (i = 0; i < 2000; i++) {
        cairn_region_enter();
        for (size = 1; size <= 16; size++) {
            void *p = cairn_alloc(size, 16);
            if (!p || ((uintptr_t)p % 16) != 0) ok = 0;
            if (p) memset(p, 0, (size_t)size);
        }
        cairn_region_exit();
    }
    cairn_print_str(S("alloc_count="));
    cairn_print_u64(count);
    cairn_print_str(S(" ok="));
    cairn_print_u64(ok);
    cairn_print_str(S("\n"));
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            binary = self.compile(Path(tmp), source)
            result = self.execute(binary)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, "alloc_count=320 ok=1\n")

    def test_vec_growth_pop_clear_reuse_and_boundary_edits(self):
        source = r'''
int32_t cairn_main(void) {
    cairn_vec v;
    int64_t x = 0;
    int64_t out = 0;
    uint64_t i;
    uint64_t cap_after_grow;
    uint64_t grow_ok = 1;
    uint64_t pop_ok = 1;
    uint64_t reuse_ok = 1;
    uint64_t edge_ok = 1;
    v.data = NULL; v.len = 0; v.cap = 0;
    for (i = 0; i < 1000; i++) {
        x = (int64_t)i * 3;
        cairn_vec_push(&v, &x, 8);
    }
    if (v.len != 1000 || v.cap < v.len) grow_ok = 0;
    for (i = 0; i < v.len; i++) {
        if (((int64_t *)v.data)[i] != (int64_t)i * 3) grow_ok = 0;
    }
    cap_after_grow = v.cap;
    for (i = 0; i < 1000; i++) {
        if (cairn_vec_pop(&v, &out, 8) != 1) pop_ok = 0;
        if (out != (int64_t)(999 - i) * 3) pop_ok = 0;
    }
    if (v.len != 0 || v.cap != cap_after_grow) pop_ok = 0;
    if (cairn_vec_pop(&v, &out, 8) != 0) pop_ok = 0;
    for (i = 0; i < 3; i++) {
        x = (int64_t)(200 + i);
        cairn_vec_push(&v, &x, 8);
    }
    cairn_vec_clear(&v);
    if (v.len != 0 || v.cap != cap_after_grow) reuse_ok = 0;
    for (i = 0; i < 3; i++) {
        x = (int64_t)(200 + i);
        cairn_vec_push(&v, &x, 8);
    }
    if (v.len != 3) reuse_ok = 0;
    for (i = 0; i < v.len; i++) {
        if (((int64_t *)v.data)[i] != (int64_t)(200 + i)) reuse_ok = 0;
    }
    x = -1;
    cairn_vec_insert(&v, 0, &x, 8, "t", 1, 1);
    x = 999;
    cairn_vec_insert(&v, v.len, &x, 8, "t", 1, 1);
    if (v.len != 5) edge_ok = 0;
    cairn_vec_remove(&v, 0, &out, 8, "t", 1, 1);
    if (out != -1) edge_ok = 0;
    cairn_vec_remove(&v, v.len - 1, &out, 8, "t", 1, 1);
    if (out != 999) edge_ok = 0;
    if (cairn_vec_take(&v, 0, &out, 8, "t", 1, 1) != 1 || out != 200) edge_ok = 0;
    if (cairn_vec_take(&v, v.len - 1, &out, 8, "t", 1, 1) != 1 || out != 201) edge_ok = 0;
    if (v.len != 1 || ((int64_t *)v.data)[0] != 202) edge_ok = 0;
    cairn_print_str(S("grow="));
    cairn_print_u64(grow_ok);
    cairn_print_str(S(" pop="));
    cairn_print_u64(pop_ok);
    cairn_print_str(S(" reuse="));
    cairn_print_u64(reuse_ok);
    cairn_print_str(S(" edge="));
    cairn_print_u64(edge_ok);
    cairn_print_str(S(" len="));
    cairn_print_u64(v.len);
    cairn_print_str(S(" val="));
    cairn_print_i64(((int64_t *)v.data)[0]);
    cairn_print_str(S("\n"));
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            binary = self.compile(Path(tmp), source)
            result = self.execute(binary)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(
                result.stdout,
                "grow=1 pop=1 reuse=1 edge=1 len=1 val=202\n",
            )


    def test_map_descending_insert_order_delete_clear_and_reuse(self):
        source = r'''
int32_t cairn_main(void) {
    cairn_map m;
    cairn_vec keys;
    int64_t k;
    int64_t value;
    int64_t out = 0;
    uint64_t i;
    uint64_t order_ok = 1;
    uint64_t delete_ok = 1;
    uint64_t reuse_ok = 1;
    m.root = NULL; m.len = 0;
    keys.data = NULL; keys.len = 0; keys.cap = 0;
    for (i = 0; i < 500; i++) {
        k = (int64_t)(500 - i);
        value = k * 10;
        cairn_map_set(&m, &k, &value, 8, 8, cairn_cmp_i64);
    }
    if (m.len != 500) order_ok = 0;
    cairn_map_keys(&m, &keys, 8);
    if (keys.len != 500) order_ok = 0;
    for (i = 0; i < keys.len; i++) {
        k = (int64_t)(i + 1);
        if (((int64_t *)keys.data)[i] != k) order_ok = 0;
        if (cairn_map_get(&m, &k, &out, 8, 8, cairn_cmp_i64) != 1) order_ok = 0;
        if (out != k * 10) order_ok = 0;
    }
    for (i = 2; i <= 500; i += 2) {
        k = (int64_t)i;
        if (cairn_map_del(&m, &k, &out, 8, 8, cairn_cmp_i64) != 1) delete_ok = 0;
        if (out != k * 10) delete_ok = 0;
    }
    if (m.len != 250) delete_ok = 0;
    if (cairn_map_has(&m, &k, 8, cairn_cmp_i64) != 0) delete_ok = 0;
    for (i = 1; i <= 500; i += 2) {
        k = (int64_t)i;
        if (cairn_map_get(&m, &k, &out, 8, 8, cairn_cmp_i64) != 1) delete_ok = 0;
        if (out != k * 10) delete_ok = 0;
    }
    cairn_map_clear(&m);
    if (m.len != 0) reuse_ok = 0;
    for (i = 0; i < 3; i++) {
        k = -(int64_t)i - 1;
        value = (int64_t)i;
        cairn_map_set(&m, &k, &value, 8, 8, cairn_cmp_i64);
    }
    cairn_map_keys(&m, &keys, 8);
    if (m.len != 3 || keys.len != 3) reuse_ok = 0;
    for (i = 0; i < keys.len; i++) {
        if (((int64_t *)keys.data)[i] != (int64_t)i - 3) reuse_ok = 0;
    }
    k = -2;
    if (cairn_map_get(&m, &k, &out, 8, 8, cairn_cmp_i64) != 1) reuse_ok = 0;
    if (out != 1) reuse_ok = 0;
    cairn_print_str(S("order="));
    cairn_print_u64(order_ok);
    cairn_print_str(S(" delete="));
    cairn_print_u64(delete_ok);
    cairn_print_str(S(" reuse="));
    cairn_print_u64(reuse_ok);
    cairn_print_str(S(" len="));
    cairn_print_u64(m.len);
    cairn_print_str(S("\n"));
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            binary = self.compile(Path(tmp), source)
            result = self.execute(binary)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(
                result.stdout, "order=1 delete=1 reuse=1 len=3\n"
            )

    def test_stable_sort_int_key_keeps_input_order_over_100(self):
        source = r'''
struct record { int64_t key; int64_t id; };
static int by_key(const void *a, const void *b) {
    const struct record *x = (const struct record *)a;
    const struct record *y = (const struct record *)b;
    return x->key < y->key ? -1 : (x->key > y->key ? 1 : 0);
}
int32_t cairn_main(void) {
    struct record items[120];
    cairn_vec v;
    uint64_t i;
    v.data = NULL; v.len = 0; v.cap = 0;
    cairn_vec_reserve(&v, 120, sizeof(items[0]));
    for (i = 0; i < 120; i++) {
        items[i].key = (int64_t)(i % 4);
        items[i].id = (int64_t)i;
    }
    memcpy(v.data, items, sizeof(items));
    v.len = 120;
    cairn_sort_by(&v, sizeof(items[0]), by_key);
    for (i = 0; i < v.len; i++) {
        const struct record *r = &((const struct record *)v.data)[i];
        if (r->key != (int64_t)(i / 30)) return 2;
        cairn_print_i64(r->id);
        cairn_print_str(S(","));
    }
    cairn_print_str(S("\n"));
    return 0;
}
'''
        expected = (
            ",".join(str(i) for key in range(4) for i in range(key, 120, 4))
            + ",\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            binary = self.compile(Path(tmp), source)
            result = self.execute(binary)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, expected)

    def test_stable_sort_struct_key_keeps_input_order_over_100(self):
        source = r'''
struct pair { int16_t a; int16_t b; };
struct entry { struct pair key; int64_t id; };
static int by_pair(const void *x, const void *y) {
    const struct entry *p = (const struct entry *)x;
    const struct entry *q = (const struct entry *)y;
    if (p->key.a != q->key.a) return p->key.a < q->key.a ? -1 : 1;
    if (p->key.b != q->key.b) return p->key.b < q->key.b ? -1 : 1;
    return 0;
}
int32_t cairn_main(void) {
    struct entry items[120];
    cairn_vec v;
    uint64_t i;
    v.data = NULL; v.len = 0; v.cap = 0;
    cairn_vec_reserve(&v, 120, sizeof(items[0]));
    for (i = 0; i < 120; i++) {
        items[i].key.a = (int16_t)(i % 3);
        items[i].key.b = (int16_t)(i % 5);
        items[i].id = (int64_t)i;
    }
    memcpy(v.data, items, sizeof(items));
    v.len = 120;
    cairn_sort_by(&v, sizeof(items[0]), by_pair);
    for (i = 0; i < v.len; i++) {
        cairn_print_i64(((const struct entry *)v.data)[i].id);
        cairn_print_str(S(","));
    }
    cairn_print_str(S("\n"));
    return 0;
}
'''
        expected = (
            ",".join(str(i) for i in sorted(range(120), key=lambda i: (i % 3, i % 5)))
            + ",\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            binary = self.compile(Path(tmp), source)
            result = self.execute(binary)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, expected)


    def test_string_parse_table(self):
        cases = [
            ("", 1, None, 1, None),
            ("+", 1, None, 1, None),
            ("+1", 1, None, 1, None),
            ("007", 0, 7, 0, 7),
            ("-0", 0, 0, 1, None),
            ("-9223372036854775808", 0, -(2 ** 63), 1, None),
            ("9223372036854775807", 0, 2 ** 63 - 1, 0, 2 ** 63 - 1),
            ("9223372036854775808", 2, None, 0, 2 ** 63),
            ("18446744073709551615", 2, None, 0, 2 ** 64 - 1),
            ("18446744073709551616", 2, None, 2, None),
            ("-9223372036854775809", 2, None, 1, None),
            ("12a", 1, None, 1, None),
            (" 42", 1, None, 1, None),
        ]

        def signed_literal(value):
            if value is None or value == 0:
                return "0"
            if value == -(2 ** 63):
                return "INT64_MIN"
            return str(value)

        def unsigned_literal(value):
            if value is None:
                return "0"
            return str(value) + "ULL"

        initializer = ",\n".join(
            '{S("%s"), %d, %s, %d, %s}'
            % (text, i_status, signed_literal(i_value), u_status,
               unsigned_literal(u_value))
            for text, i_status, i_value, u_status, u_value in cases
        )
        source = r'''
struct parse_case { cairn_str text; int istat; int64_t ival; int ustat; uint64_t uval; };
int32_t cairn_main(void) {
    struct parse_case cases[] = {
INITIALIZER
    };
    uint64_t i;
    for (i = 0; i < sizeof(cases) / sizeof(cases[0]); i++) {
        int64_t iv = 777;
        uint64_t uv = 777;
        int a = cairn_str_parse_i64(cases[i].text, &iv);
        int b = cairn_str_parse_u64(cases[i].text, &uv);
        cairn_print_i64(a);
        cairn_print_str(S(","));
        if (a == 0) cairn_print_i64(iv); else cairn_print_str(S("-"));
        cairn_print_str(S(","));
        cairn_print_i64(b);
        cairn_print_str(S(","));
        if (b == 0) cairn_print_u64(uv); else cairn_print_str(S("-"));
        cairn_print_str(S("\n"));
    }
    return 0;
}
'''.replace("INITIALIZER", initializer)
        expected = "\n".join(
            "%d,%s,%d,%s"
            % (i_status, i_value if i_value is not None else "-",
               u_status, u_value if u_value is not None else "-")
            for _, i_status, i_value, u_status, u_value in cases
        ) + "\n"
        with tempfile.TemporaryDirectory() as tmp:
            binary = self.compile(Path(tmp), source)
            result = self.execute(binary)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, expected)

    def test_string_hash_and_utf8_validation(self):
        unicode_bytes = b"\xf0\x9f\x98\x80"
        expected_hash = 14695981039346656037
        for byte in unicode_bytes:
            expected_hash = (
                (expected_hash ^ byte) * 1099511628211
            ) % (2 ** 64)
        source = r'''
static const uint8_t valid_utf8[] = {'a', 0xC3, 0xA9, 0xF0, 0x9F, 0x98, 0x80};
static const uint8_t continuation[] = {'a', 0x80};
static const uint8_t overlong[] = {0xC0, 0xAF};
static const uint8_t surrogate[] = {0xED, 0xA0, 0x80};
static const uint8_t too_big[] = {0xF4, 0x90, 0x80, 0x80};
static const uint8_t truncated[] = {0xE2, 0x82};
int32_t cairn_main(void) {
    cairn_slice s;
    cairn_print_str(S("hashes="));
    cairn_print_u64(cairn_str_hash(S("")));
    cairn_print_str(S(","));
    cairn_print_u64(cairn_str_hash(S("abc")));
    cairn_print_str(S(","));
    cairn_print_u64(cairn_str_hash(S("\360\237\230\200")));
    cairn_print_str(S(" utf8="));
    s.data = valid_utf8; s.len = sizeof(valid_utf8);
    cairn_print_u64((uint64_t)cairn_str_utf8_valid(s));
    s.data = continuation; s.len = sizeof(continuation);
    cairn_print_u64((uint64_t)cairn_str_utf8_valid(s));
    s.data = overlong; s.len = sizeof(overlong);
    cairn_print_u64((uint64_t)cairn_str_utf8_valid(s));
    s.data = surrogate; s.len = sizeof(surrogate);
    cairn_print_u64((uint64_t)cairn_str_utf8_valid(s));
    s.data = too_big; s.len = sizeof(too_big);
    cairn_print_u64((uint64_t)cairn_str_utf8_valid(s));
    s.data = truncated; s.len = sizeof(truncated);
    cairn_print_u64((uint64_t)cairn_str_utf8_valid(s));
    cairn_print_str(S("\n"));
    return 0;
}
'''
        expected = (
            "hashes=14695981039346656037,16654208175385433931,%d utf8=100000\n"
            % expected_hash
        )
        with tempfile.TemporaryDirectory() as tmp:
            binary = self.compile(Path(tmp), source)
            result = self.execute(binary)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, expected)


    def test_checked_arithmetic_trap_boundaries(self):
        cases = []
        signed = [
            ("i8", "int8_t", "INT8_MIN", "INT8_MAX"),
            ("i16", "int16_t", "INT16_MIN", "INT16_MAX"),
            ("i32", "int32_t", "INT32_MIN", "INT32_MAX"),
            ("i64", "int64_t", "INT64_MIN", "INT64_MAX"),
        ]
        unsigned = [
            ("u8", "uint8_t", "UINT8_MAX"),
            ("u16", "uint16_t", "UINT16_MAX"),
            ("u32", "uint32_t", "UINT32_MAX"),
            ("u64", "uint64_t", "UINT64_MAX"),
        ]
        for suffix, ctype, minimum, maximum in signed:
            cases.append((
                "div_" + suffix,
                'cairn_div_%s((%s)%s, (%s)-1, "src/main.crn", 1, 1);'
                % (suffix, ctype, minimum, ctype),
                "trap: T0003 division by zero at src/main.crn:1:1 "
                "(op div_%s)" % suffix,
            ))
            cases.append((
                "rem_" + suffix,
                'cairn_rem_%s((%s)%s, (%s)-1, "src/main.crn", 1, 1);'
                % (suffix, ctype, minimum, ctype),
                "trap: T0003 division by zero at src/main.crn:1:1 "
                "(op rem_%s)" % suffix,
            ))
            cases.append((
                "neg_" + suffix,
                'cairn_neg_%s((%s)%s, "src/main.crn", 1, 1);'
                % (suffix, ctype, minimum),
                "trap: T0002 overflow at src/main.crn:1:1 "
                "(op neg_%s)" % suffix,
            ))
            cases.append((
                "add_" + suffix,
                'cairn_add_%s((%s)%s, (%s)1, "src/main.crn", 1, 1);'
                % (suffix, ctype, maximum, ctype),
                "trap: T0002 overflow at src/main.crn:1:1 "
                "(op add_%s)" % suffix,
            ))
        for suffix, ctype, maximum in unsigned:
            cases.append((
                "add_" + suffix,
                'cairn_add_%s((%s)%s, (%s)1, "src/main.crn", 1, 1);'
                % (suffix, ctype, maximum, ctype),
                "trap: T0002 overflow at src/main.crn:1:1 "
                "(op add_%s)" % suffix,
            ))
        for width in (8, 16, 32, 64):
            cases.append((
                "shift_" + str(width),
                'cairn_shift(%d, %d, "src/main.crn", 1, 1);' % (width, width),
                "trap: T0006 shift amount too large at src/main.crn:1:1 "
                "(amount %d, width %d)" % (width, width),
            ))
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            for name, body, expected in cases:
                with self.subTest(case=name):
                    binary = self.compile(
                        directory,
                        "int32_t cairn_main(void) { " + body + " return 0; }\n",
                        name="boundary_" + name,
                    )
                    result = self.execute(binary)
                    self.assertEqual(result.returncode, 101, result.stderr)
                    self.assertEqual(result.stdout, "")
                    self.assertEqual(result.stderr.splitlines()[0], expected)

    def test_checked_arithmetic_non_trapping_boundaries(self):
        signed = [
            ("i8", "int8_t", "-128", "127", "-127"),
            ("i16", "int16_t", "-32768", "32767", "-32767"),
            ("i32", "int32_t", "-2147483648", "2147483647", "-2147483647"),
            ("i64", "int64_t", "INT64_MIN", "INT64_MAX", "INT64_MIN + 1"),
        ]
        unsigned = [
            ("u8", "uint8_t", "255"),
            ("u16", "uint16_t", "65535"),
            ("u32", "uint32_t", "4294967295"),
            ("u64", "uint64_t", "UINT64_MAX"),
        ]
        signed_template = r'''
cairn_print_str(S("PREFIX:"));
cairn_print_i64(cairn_div_PREFIX((CTYPE)MINV, (CTYPE)1, "t", 1, 1));
cairn_print_str(S(","));
cairn_print_i64(cairn_rem_PREFIX((CTYPE)MINV, (CTYPE)1, "t", 1, 1));
cairn_print_str(S(","));
cairn_print_i64(cairn_neg_PREFIX((CTYPE)MINPLUS, "t", 1, 1));
cairn_print_str(S(","));
cairn_print_i64(cairn_add_PREFIX((CTYPE)MAXV, (CTYPE)0, "t", 1, 1));
cairn_print_str(S("\n"));
'''
        unsigned_template = r'''
cairn_print_str(S("PREFIX:"));
cairn_print_u64(cairn_add_PREFIX((CTYPE)MAXV, (CTYPE)0, "t", 1, 1));
cairn_print_str(S("\n"));
'''
        def literal_value(text):
            named = {
                "INT64_MIN": -(2 ** 63),
                "INT64_MAX": 2 ** 63 - 1,
                "UINT64_MAX": 2 ** 64 - 1,
            }
            return named[text] if text in named else int(text)

        pieces = []
        expected = []
        for suffix, ctype, minimum, maximum, minimum_plus_one in signed:
            pieces.append(
                signed_template
                .replace("PREFIX", suffix)
                .replace("CTYPE", ctype)
                .replace("MINV", minimum)
                .replace("MAXV", maximum)
                .replace("MINPLUS", minimum_plus_one)
            )
            expected.append(
                "%s:%d,0,%d,%d"
                % (suffix, literal_value(minimum), literal_value(maximum),
                   literal_value(maximum))
            )
        for suffix, ctype, maximum in unsigned:
            pieces.append(
                unsigned_template
                .replace("PREFIX", suffix)
                .replace("CTYPE", ctype)
                .replace("MAXV", maximum)
            )
            expected.append("%s:%d" % (suffix, literal_value(maximum)))
        pieces.append(r'''
if (7u >= 8u) { cairn_shift(7, 8, "t", 1, 1); }
if (15u >= 16u) { cairn_shift(15, 16, "t", 1, 1); }
if (31u >= 32u) { cairn_shift(31, 32, "t", 1, 1); }
if (63u >= 64u) { cairn_shift(63, 64, "t", 1, 1); }
cairn_print_str(S("shift="));
cairn_print_u64(((uint64_t)1 << 63) >> 63);
cairn_print_str(S("\n"));
''')
        expected.append("shift=1")
        source = (
            "int32_t cairn_main(void) {\n"
            + "".join(pieces)
            + "return 0;\n}\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            binary = self.compile(Path(tmp), source)
            result = self.execute(binary)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, "\n".join(expected) + "\n")


if __name__ == "__main__":
    unittest.main()
