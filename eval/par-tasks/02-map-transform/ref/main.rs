use std::io::{self, Read};
use std::thread;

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

fn transform_chunk(a: i64, b: i64, base: usize, values: &[i64]) -> Vec<i64> {
    let mut out = Vec::with_capacity(values.len());
    for (j, &x) in values.iter().enumerate() {
        let i = (base + j) as i64;
        out.push(a * x + b + (i % 7));
    }
    out
}

fn main() {
    let text = read_input();
    let vals = parse_ints(&text);
    let n = vals[0] as usize;
    let a = vals[1];
    let b = vals[2];
    let data = &vals[3..3 + n];
    let parts: Vec<Vec<i64>> = thread::scope(|scope| {
        let mut handles = Vec::new();
        let mut base = 0;
        for chunk in data.chunks(32) {
            let start = base;
            base += chunk.len();
            handles.push(scope.spawn(move || transform_chunk(a, b, start, chunk)));
        }
        handles
            .into_iter()
            .map(|handle| handle.join().unwrap())
            .collect()
    });
    let mut out: Vec<i64> = Vec::with_capacity(n);
    for part in parts {
        out.extend(part);
    }
    let line: Vec<String> = out.iter().map(|v| v.to_string()).collect();
    println!("{}", line.join(" "));
    let mut sum: i64 = 0;
    let mut max = out[0];
    let mut min = out[0];
    for &value in &out {
        sum += value;
        if value > max {
            max = value;
        }
        if value < min {
            min = value;
        }
    }
    println!("sum {} max {} min {}", sum, max, min);
}
