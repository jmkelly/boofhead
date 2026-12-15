use std::io::{self, Read};
use std::thread;

struct Stats {
    sum: i64,
    min: i64,
    max: i64,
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

fn chunk_stats(values: &[i64]) -> Stats {
    let mut sum: i64 = 0;
    let mut min: i64 = values[0];
    let mut max: i64 = values[0];
    for &value in values {
        sum += value;
        if value < min {
            min = value;
        }
        if value > max {
            max = value;
        }
    }
    Stats { sum, min, max }
}

fn main() {
    let text = read_input();
    let values = parse_ints(&text);
    let n = values[0] as usize;
    let data = &values[1..1 + n];
    let parts: Vec<Stats> = thread::scope(|scope| {
        let mut handles = Vec::new();
        for chunk in data.chunks(64) {
            handles.push(scope.spawn(move || chunk_stats(chunk)));
        }
        handles
            .into_iter()
            .map(|handle| handle.join().unwrap())
            .collect()
    });
    let mut sum: i64 = 0;
    let mut min: i64 = parts[0].min;
    let mut max: i64 = parts[0].max;
    for part in &parts {
        sum += part.sum;
        if part.min < min {
            min = part.min;
        }
        if part.max > max {
            max = part.max;
        }
    }
    println!("count {} sum {} min {} max {}", n, sum, min, max);
}
