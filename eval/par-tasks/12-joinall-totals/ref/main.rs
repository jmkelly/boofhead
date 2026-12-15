use std::io::{self, Read};
use std::thread;

struct Part {
    sum: i64,
    sq: i64,
    pos: u64,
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

fn range_totals(values: &[i64]) -> Part {
    let mut part = Part {
        sum: 0,
        sq: 0,
        pos: 0,
    };
    for &x in values {
        part.sum += x;
        part.sq += x * x;
        if x > 0 {
            part.pos += 1;
        }
    }
    part
}

fn main() {
    let text = read_input();
    let vals = parse_ints(&text);
    let n = vals[0] as usize;
    let data = &vals[1..1 + n];
    let parts: Vec<Part> = thread::scope(|scope| {
        let mut handles = Vec::new();
        for i in 0..8usize {
            let lo = n * i / 8;
            let hi = n * (i + 1) / 8;
            if lo == hi {
                continue;
            }
            let chunk = &data[lo..hi];
            handles.push(scope.spawn(move || range_totals(chunk)));
        }
        handles
            .into_iter()
            .map(|handle| handle.join().unwrap())
            .collect()
    });
    let mut sum: i64 = 0;
    let mut sq: i64 = 0;
    let mut pos: u64 = 0;
    for part in &parts {
        sum += part.sum;
        sq += part.sq;
        pos += part.pos;
    }
    println!("sum {} sumsq {} positive {}", sum, sq, pos);
}
