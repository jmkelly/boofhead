use std::io::{self, Read};

struct Pair {
    a: u64,
    b: u64,
}

fn parse_pair(line: &str) -> (u64, u64) {
    let mut fields = line.split(' ');
    let n: u64 = fields.next().unwrap().parse().unwrap();
    let m: u64 = fields.next().unwrap().parse().unwrap();
    (n, m)
}

fn fib(n: u64, m: u64) -> Pair {
    if m == 1 {
        return Pair { a: 0, b: 0 };
    }
    if n == 0 {
        return Pair { a: 0, b: 1 };
    }
    let half = fib(n / 2, m);
    let twice_b = (2 * half.b) % m;
    let f2k = (half.a * ((twice_b + m - half.a) % m)) % m;
    let f2k1 = ((half.a * half.a) % m + (half.b * half.b) % m) % m;
    if n % 2 == 0 {
        Pair { a: f2k, b: f2k1 }
    } else {
        Pair {
            a: f2k1,
            b: (f2k + f2k1) % m,
        }
    }
}

fn parse_count(input: &str) -> usize {
    input.lines().next().unwrap().trim().parse().unwrap()
}

fn solve(input: &str) -> Vec<u64> {
    let count = parse_count(input);
    let mut lines = input.lines().skip(1);
    let mut values = Vec::with_capacity(count);
    for _ in 0..count {
        let (n, m) = parse_pair(lines.next().unwrap());
        values.push(fib(n, m).a);
    }
    values
}

fn render(values: &[u64]) -> String {
    let mut out = String::new();
    for value in values {
        out.push_str(&format!("{}\n", value));
    }
    out
}

fn main() {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input).unwrap();
    print!("{}", render(&solve(&input)));
}
