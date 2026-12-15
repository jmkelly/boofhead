use std::io::{self, Read};
use std::thread;

struct Result {
    sum: i64,
    check: i64,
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

fn range_sum(values: &[i64], base: usize) -> Result {
    let mut sum: i64 = 0;
    let mut check: i64 = 0;
    for (j, &x) in values.iter().enumerate() {
        sum += x;
        check += x * ((base + j) as i64 + 1);
    }
    Result { sum, check }
}

fn main() {
    let text = read_input();
    let vals = parse_ints(&text);
    let n = vals[0] as usize;
    let data = &vals[1..1 + n];
    let workers = 8usize;
    let grain = (n + workers - 1) / workers;
    let parts: Vec<Result> = thread::scope(|scope| {
        let mut handles = Vec::new();
        let mut start = 0usize;
        while start < n {
            let end = if start + grain > n { n } else { start + grain };
            let base = start;
            let chunk = &data[start..end];
            handles.push(scope.spawn(move || range_sum(chunk, base)));
            start = end;
        }
        handles
            .into_iter()
            .map(|handle| handle.join().unwrap())
            .collect()
    });
    let mut sum: i64 = 0;
    let mut check: i64 = 0;
    for part in &parts {
        sum += part.sum;
        check += part.check;
    }
    println!("sum {} checksum {}", sum, check);
}
