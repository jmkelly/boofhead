use std::io::{self, Read};

const NUMS: [i64; 13] = [1000, 900, 500, 400, 100, 90, 50, 40, 10, 9, 5, 4, 1];
const SYMS: [&str; 13] = [
    "M", "CM", "D", "CD", "C", "XC", "L", "XL", "X", "IX", "V", "IV", "I",
];

fn format_roman(n: i64) -> String {
    let mut value = n;
    let mut out = String::new();
    for i in 0..NUMS.len() {
        while value >= NUMS[i] {
            out.push_str(SYMS[i]);
            value -= NUMS[i];
        }
    }
    out
}

fn value_of(b: u8) -> i64 {
    match b {
        b'I' => 1,
        b'V' => 5,
        b'X' => 10,
        b'L' => 50,
        b'C' => 100,
        b'D' => 500,
        b'M' => 1000,
        _ => 0,
    }
}

fn parse_roman(s: &[u8]) -> i64 {
    let mut total = 0;
    let mut i = 0;
    while i < s.len() {
        let value = value_of(s[i]);
        if value == 0 {
            return -1;
        }
        if i + 1 < s.len() {
            let next = value_of(s[i + 1]);
            if next == 0 {
                return -1;
            }
            if next > value {
                total -= value;
                i += 1;
                continue;
            }
        }
        total += value;
        i += 1;
    }
    total
}

fn main() {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input).unwrap();
    let mut lines = input.lines();
    let count: usize = lines.next().unwrap().trim().parse().unwrap();
    let mut out = String::new();
    for _ in 0..count {
        let token = lines.next().unwrap().trim();
        if token.as_bytes()[0].is_ascii_digit() {
            let n: i64 = token.parse().unwrap();
            if (1..=3999).contains(&n) {
                out.push_str(&format_roman(n));
                out.push('\n');
            } else {
                out.push_str("invalid\n");
            }
        } else {
            let value = parse_roman(token.as_bytes());
            if (1..=3999).contains(&value) && format_roman(value) == token {
                out.push_str(&format!("{}\n", value));
            } else {
                out.push_str("invalid\n");
            }
        }
    }
    print!("{}", out);
}
