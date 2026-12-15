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

fn update_chunk(chunk: &mut [i64], base: usize, k: i64, m: i64) {
    for (j, value) in chunk.iter_mut().enumerate() {
        let i = (base + j) as i64;
        *value = (*value * k + i) % m;
    }
}

fn summary(data: &[i64]) -> (i64, i64, i64, i64) {
    let mut sum: i64 = 0;
    let mut max = data[0];
    let mut min = data[0];
    let mut hash: i64 = 0;
    for &value in data {
        sum += value;
        if value > max {
            max = value;
        }
        if value < min {
            min = value;
        }
        hash = (hash * 131 + value) % 1000000007;
    }
    (sum, max, min, hash)
}

fn main() {
    let text = read_input();
    let vals = parse_ints(&text);
    let n = vals[0] as usize;
    let k = vals[1];
    let m = vals[2];
    let mut data: Vec<i64> = vals[3..3 + n].to_vec();
    thread::scope(|scope| {
        let mut handles = Vec::new();
        let mut base = 0usize;
        for chunk in data.chunks_mut(64) {
            let start = base;
            base += chunk.len();
            handles.push(scope.spawn(move || update_chunk(chunk, start, k, m)));
        }
        for handle in handles {
            handle.join().unwrap();
        }
    });
    let (sum, max, min, hash) = summary(&data);
    println!("sum {} max {} min {} hash {}", sum, max, min, hash);
}
