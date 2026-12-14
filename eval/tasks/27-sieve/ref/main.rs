use std::io::{self, Read};

fn parse_limit(input: &str) -> usize {
    input.trim().parse().unwrap()
}

fn sieve(limit: usize) -> Vec<bool> {
    let mut prime = vec![true; limit + 1];
    prime[0] = false;
    prime[1] = false;
    let mut p = 2usize;
    while p * p <= limit {
        if prime[p] {
            let mut m = p * p;
            while m <= limit {
                prime[m] = false;
                m += p;
            }
        }
        p += 1;
    }
    prime
}

fn main() {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input).unwrap();
    let limit = parse_limit(&input);
    let prime = sieve(limit);
    let mut out = String::new();
    let mut count = 0u64;
    let mut sum = 0u64;
    let mut last = 0u64;
    let mut twins = 0u64;
    let mut column = 0u64;
    for n in 2..=limit {
        if !prime[n] {
            continue;
        }
        if column > 0 {
            out.push(' ');
        }
        out.push_str(&n.to_string());
        column += 1;
        if column == 10 {
            out.push('\n');
            column = 0;
        }
        count += 1;
        sum += n as u64;
        last = n as u64;
        if n + 2 <= limit && prime[n + 2] {
            twins += 1;
        }
    }
    if column != 0 {
        out.push('\n');
    }
    out.push_str(&format!(
        "count {} sum {} last {} twins {}\n",
        count, sum, last, twins
    ));
    print!("{}", out);
}
