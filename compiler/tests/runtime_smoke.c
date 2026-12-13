/* Concatenate after RUNTIME_C to build the standalone runtime smoke program. */

#define S(lit) ((cairn_str){(const uint8_t *)(lit), sizeof(lit) - 1})

struct cairn_smoke_pair {
    int64_t key;
    int64_t id;
};

static int cmp_pair(const void *a, const void *b) {
    const struct cairn_smoke_pair *x = (const struct cairn_smoke_pair *)a;
    const struct cairn_smoke_pair *y = (const struct cairn_smoke_pair *)b;
    return x->key < y->key ? -1 : (x->key > y->key ? 1 : 0);
}

int32_t cairn_main(void) {
    cairn_vec v = cairn_vec_with_cap(2, 8);
    cairn_vec keys;
    cairn_map m;
    cairn_buf b;
    cairn_str s;
    cairn_str part;
    cairn_slice hay;
    cairn_slice needle;
    uint64_t at = 99;
    int64_t si = 0;
    uint64_t su = 0;
    int64_t out = 0;
    uint64_t i;
    int ok;
    int taken;

    cairn_print_str(S("arith "));
    cairn_print_i64(cairn_add_i8(100, 27, "t", 1, 1));
    cairn_print_str(S("/"));
    cairn_print_i64(cairn_sub_i16(-30000, 1000, "t", 1, 1));
    cairn_print_str(S("/"));
    cairn_print_i64(cairn_mul_i32(1000, 1000, "t", 1, 1));
    cairn_print_str(S("/"));
    cairn_print_i64(cairn_div_i64(-17, 5, "t", 1, 1));
    cairn_print_str(S("/"));
    cairn_print_i64(cairn_rem_i64(-17, 5, "t", 1, 1));
    cairn_print_str(S("/"));
    cairn_print_i64(cairn_neg_i64(-9, "t", 1, 1));
    cairn_print_str(S("/"));
    cairn_print_u64(cairn_add_u64(UINT64_MAX - 1, 1, "t", 1, 1));
    cairn_print_str(S("/"));
    cairn_print_u64(cairn_mul_u8(20, 12, "t", 1, 1));
    cairn_print_str(S("/"));
    cairn_print_u64(cairn_div_u16(1000, 7, "t", 1, 1));
    cairn_print_str(S("/"));
    cairn_print_u64(cairn_rem_u32(1000, 7, "t", 1, 1));
    cairn_print_str(S("/"));
    cairn_print_u64(cairn_sub_u64(10, 3, "t", 1, 1));
    cairn_print_str(S("\n"));

    si = 0;
    cairn_vec_push(&v, &si, 8);
    si = 20;
    cairn_vec_push(&v, &si, 8);
    si = 30;
    cairn_vec_push(&v, &si, 8);
    si = 40;
    cairn_vec_push(&v, &si, 8);
    si = 5;
    cairn_vec_insert(&v, 1, &si, 8, "t", 1, 1);
    taken = cairn_vec_take(&v, 1, &out, 8, "t", 1, 1);
    cairn_vec_remove(&v, 0, &out, 8, "t", 1, 1);
    cairn_print_str(S("vec "));
    cairn_print_u64((uint64_t)taken);
    for (i = 0; i < v.len; i++) {
        cairn_print_str(S(","));
        cairn_print_i64(((int64_t *)v.data)[i]);
    }
    cairn_print_str(S(" pop="));
    cairn_print_u64((uint64_t)cairn_vec_pop(&v, &out, 8));
    cairn_print_str(S("\n"));

    b.data = NULL;
    b.len = 0;
    b.cap = 0;
    cairn_buf_push(&b, 'a');
    cairn_buf_push_str(&b, S("bc"));
    cairn_buf_push_u64(&b, 1234);
    cairn_buf_push_i64(&b, -5);
    s = cairn_buf_str(&b);
    cairn_print_str(S("buf "));
    cairn_print_str(s);
    cairn_print_str(S(" len="));
    cairn_print_u64(s.len);
    cairn_print_str(S("\n"));

    cairn_print_str(S("str "));
    cairn_print_u64((uint64_t)cairn_str_eq(S("abc"), S("abc")));
    cairn_print_str(S(","));
    cairn_print_i64(cairn_str_cmp(S("abc"), S("abd")));
    cairn_print_str(S(","));
    part = cairn_str_sub(S("abcdef"), 2, 4, "t", 1, 1);
    cairn_print_str(part);
    cairn_print_str(S(","));
    hay = (cairn_slice){(const void *)"xxabcxx", 7};
    needle = (cairn_slice){(const void *)"abc", 3};
    cairn_print_u64((uint64_t)cairn_str_find(
        (cairn_str){(const uint8_t *)hay.data, hay.len},
        (cairn_str){(const uint8_t *)needle.data, needle.len}, &at));
    cairn_print_str(S(","));
    cairn_print_u64(at);
    cairn_print_str(S(","));
    ok = cairn_str_parse_i64(S("-9223372036854775808"), &si);
    cairn_print_u64((uint64_t)ok);
    cairn_print_str(S(","));
    cairn_print_i64(si);
    ok = cairn_str_parse_u64(S("18446744073709551615"), &su);
    cairn_print_u64((uint64_t)ok);
    cairn_print_str(S(","));
    cairn_print_u64(su);
    cairn_print_str(S(","));
    cairn_print_u64(cairn_str_hash(S("abc")));
    hay = (cairn_slice){(const void *)"a\303\251", 3};
    cairn_print_str(S(","));
    cairn_print_u64((uint64_t)cairn_str_utf8_valid(hay));
    cairn_print_str(S("\n"));

    s = cairn_str_from_bytes((cairn_slice){(const void *)"xyz", 3});
    m.root = NULL;
    m.len = 0;
    cairn_map_set(&m, &s, &si, sizeof(s), 8, cairn_cmp_str);
    s = S("aaa");
    si = 7;
    cairn_map_set(&m, &s, &si, sizeof(s), 8, cairn_cmp_str);
    s = S("mmm");
    si = 9;
    cairn_map_set(&m, &s, &si, sizeof(s), 8, cairn_cmp_str);
    keys.data = NULL;
    keys.len = 0;
    keys.cap = 0;
    cairn_map_keys(&m, &keys, sizeof(cairn_str));
    cairn_print_str(S("map "));
    for (i = 0; i < keys.len; i++) {
        cairn_print_str(((cairn_str *)keys.data)[i]);
        cairn_print_str(S(","));
    }
    s = S("mmm");
    cairn_print_u64((uint64_t)cairn_map_has(&m, &s, sizeof(s), cairn_cmp_str));
    cairn_print_str(S(","));
    cairn_print_u64((uint64_t)cairn_map_get(&m, &s, &su, sizeof(s), 8, cairn_cmp_str));
    cairn_print_str(S(","));
    cairn_print_u64(su);
    cairn_print_str(S(","));
    cairn_print_u64((uint64_t)cairn_map_del(&m, &s, &su, sizeof(s), 8, cairn_cmp_str));
    cairn_print_str(S(","));
    cairn_print_u64(m.len);
    cairn_print_str(S("\n"));

    {
        struct cairn_smoke_pair items[6];
        int64_t key_in[6] = {2, 1, 2, 1, 3, 1};
        cairn_vec sorted;
        for (i = 0; i < 6; i++) {
            items[i].key = key_in[i];
            items[i].id = (int64_t)i;
        }
        sorted.data = NULL;
        sorted.len = 0;
        sorted.cap = 0;
        cairn_vec_reserve(&sorted, 6, sizeof(items[0]));
        memcpy(sorted.data, items, sizeof(items));
        sorted.len = 6;
        cairn_sort_by(&sorted, sizeof(items[0]), cmp_pair);
        cairn_print_str(S("sort "));
        for (i = 0; i < sorted.len; i++) {
            cairn_print_i64(((struct cairn_smoke_pair *)sorted.data)[i].id);
            cairn_print_str(S(","));
        }
        cairn_print_str(S("\n"));
    }

    for (i = 0; i < 2000; i++) {
        uint64_t k;
        cairn_region_enter();
        for (k = 0; k < 64; k++) (void)cairn_alloc(37, 8);
        cairn_region_exit();
    }
    cairn_print_str(S("regions ok\n"));

    {
        uint8_t a[4] = {1, 2, 3, 4};
        uint8_t c[4] = {5, 6, 7, 8};
        int64_t x = 11;
        int64_t y = 22;
        uint8_t nine = 9;
        cairn_slice as = {(void *)a, 4};
        cairn_slice cs = {(void *)c, 4};
        cairn_mem_swap(&x, &y, 8);
        cairn_mem_copy(as, cs, 1, "t", 1, 1);
        cairn_mem_fill(as, &nine, 1);
        cairn_print_str(S("mem "));
        cairn_print_i64(x);
        cairn_print_str(S(","));
        cairn_print_i64(y);
        cairn_print_str(S(","));
        cairn_print_u64((uint64_t)cairn_mem_eq_bytes(as, cs));
        cairn_print_str(S("\n"));
    }

    cairn_print_bool(1);
    cairn_print_str(S(" "));
    cairn_print_bool(0);
    cairn_print_str(S("\n"));
    cairn_test_assert(1, S("ok"), "t", 1, 1);
    cairn_test_eq_i64(1, 1, "t", 1, 1);
    cairn_test_eq_u64(1, 1, "t", 1, 1);
    cairn_test_eq_str(S("a"), S("a"), "t", 1, 1);
    cairn_test_eq_bytes((cairn_slice){(void *)"a", 1},
                        (cairn_slice){(void *)"a", 1}, "t", 1, 1);
    return 0;
}
