use std::io::{self, Read};
use std::thread;

struct Term {
    dot: i64,
    l1: i64,
    maxdiff: i64,
}

fn read_input() -> String {
    let mut text = String::new();
    io::stdin().read_to_string(&mut text).unwrap();
    text
}

fn parse_ints(text: &str) -> Vec<i64> {
    text.split_whitespace()
        .map(|token| token.parse::<i64>().unwrap())
        .collect()
}

fn scan_chunk(a: &[i64], b: &[i64]) -> Term {
    let mut dot: i64 = 0;
    let mut l1: i64 = 0;
    let mut maxdiff: i64 = 0;
    for (&x, &y) in a.iter().zip(b.iter()) {
        dot += x * y;
        let d = (x - y).abs();
        l1 += d;
        if d > maxdiff {
            maxdiff = d;
        }
    }
    Term { dot, l1, maxdiff }
}

fn main() {
    let text = read_input();
    let vals = parse_ints(&text);
    let n = vals[0] as usize;
    let a = &vals[1..1 + n];
    let b = &vals[1 + n..1 + 2 * n];
    let parts: Vec<Term> = thread::scope(|scope| {
        let mut handles = Vec::new();
        let mut start = 0;
        for (left, right) in a.chunks(64).zip(b.chunks(64)) {
            let begin = start;
            start += left.len();
            handles.push(scope.spawn(move || {
                let _ = begin;
                scan_chunk(left, right)
            }));
        }
        handles
            .into_iter()
            .map(|handle| handle.join().unwrap())
            .collect()
    });
    let mut dot: i64 = 0;
    let mut l1: i64 = 0;
    let mut maxdiff: i64 = 0;
    for part in &parts {
        dot += part.dot;
        l1 += part.l1;
        if part.maxdiff > maxdiff {
            maxdiff = part.maxdiff;
        }
    }
    println!("dot {} l1 {} maxdiff {}", dot, l1, maxdiff);
}
