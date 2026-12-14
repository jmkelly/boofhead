use std::io::{self, Read};

#[derive(Clone, Copy)]
struct Frac {
    num: i64,
    den: i64,
}

fn gcd(a: i64, b: i64) -> i64 {
    let mut x = a.abs();
    let mut y = b.abs();
    while y != 0 {
        let t = x % y;
        x = y;
        y = t;
    }
    x
}

fn reduce(num: i64, den: i64) -> Frac {
    let g = gcd(num, den);
    let mut n = num / g;
    let mut d = den / g;
    if d < 0 {
        n = -n;
        d = -d;
    }
    Frac { num: n, den: d }
}

fn parse_fraction(s: &str) -> Frac {
    let (left, right) = s.split_once('/').unwrap();
    Frac {
        num: left.parse().unwrap(),
        den: right.parse().unwrap(),
    }
}

fn evaluate(left: Frac, op: char, right: Frac) -> Frac {
    match op {
        '+' => reduce(left.num * right.den + right.num * left.den, left.den * right.den),
        '-' => reduce(left.num * right.den - right.num * left.den, left.den * right.den),
        '*' => reduce(left.num * right.num, left.den * right.den),
        _ => reduce(left.num * right.den, left.den * right.num),
    }
}

fn main() {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input).unwrap();
    let mut lines = input.lines();
    let count: usize = lines.next().unwrap().trim().parse().unwrap();
    let mut out = String::new();
    for _ in 0..count {
        let parts: Vec<&str> = lines.next().unwrap().split(' ').collect();
        let left = parse_fraction(parts[0]);
        let op = parts[1].chars().next().unwrap();
        let right = parse_fraction(parts[2]);
        let result = evaluate(left, op, right);
        out.push_str(&format!("{}/{}\n", result.num, result.den));
    }
    print!("{}", out);
}
