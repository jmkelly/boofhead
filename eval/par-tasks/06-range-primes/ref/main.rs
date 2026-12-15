use std::io::{self, Read};
use std::thread;

struct PrimeOut {
    count: u64,
    sum: u64,
    max: u64,
}

fn is_prime(n: u64) -> bool {
    if n < 2 {
        return false;
    }
    if n == 2 {
        return true;
    }
    if n % 2 == 0 {
        return false;
    }
    let mut d = 3;
    while d <= n / d {
        if n % d == 0 {
            return false;
        }
        d += 2;
    }
    true
}

fn scan(lo: u64, hi: u64) -> PrimeOut {
    let mut out = PrimeOut {
        count: 0,
        sum: 0,
        max: 0,
    };
    let mut n = lo;
    while n < hi {
        if is_prime(n) {
            out.count += 1;
            out.sum += n;
            if n > out.max {
                out.max = n;
            }
        }
        n += 1;
    }
    out
}

fn read_input() -> String {
    let mut text = String::new();
    io::stdin().read_to_string(&mut text).unwrap();
    text
}

fn main() {
    let text = read_input();
    let vals: Vec<u64> = text
        .split_whitespace()
        .map(|token| token.parse::<u64>().unwrap())
        .collect();
    let lo = vals[0];
    let hi = vals[1];
    let workers: u64 = 8;
    let span = if hi > lo { hi - lo } else { 0 };
    let grain = if span == 0 {
        1
    } else {
        (span + workers - 1) / workers
    };
    let parts: Vec<PrimeOut> = thread::scope(|scope| {
        let mut handles = Vec::new();
        for w in 0..workers {
            let start = lo + w * grain;
            let end = if start >= hi {
                start
            } else if start + grain > hi {
                hi
            } else {
                start + grain
            };
            handles.push(scope.spawn(move || scan(start, end)));
        }
        handles
            .into_iter()
            .map(|handle| handle.join().unwrap())
            .collect()
    });
    let mut count: u64 = 0;
    let mut sum: u64 = 0;
    let mut max: u64 = 0;
    for part in &parts {
        count += part.count;
        sum += part.sum;
        if part.max > max {
            max = part.max;
        }
    }
    println!("count {} sum {} max {}", count, sum, max);
}
