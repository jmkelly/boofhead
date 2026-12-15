use std::io::{self, Read};
use std::thread;

struct RowOut {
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

fn row_sum(row: &[i64]) -> RowOut {
    let mut sum: i64 = 0;
    let mut min = row[0];
    let mut max = row[0];
    for &value in row {
        sum += value;
        if value < min {
            min = value;
        }
        if value > max {
            max = value;
        }
    }
    RowOut { sum, min, max }
}

fn main() {
    let text = read_input();
    let vals = parse_ints(&text);
    let r = vals[0] as usize;
    let c = vals[1] as usize;
    let data = &vals[2..2 + r * c];
    let parts: Vec<RowOut> = thread::scope(|scope| {
        let mut handles = Vec::new();
        for row in data.chunks(c) {
            handles.push(scope.spawn(move || row_sum(row)));
        }
        handles
            .into_iter()
            .map(|handle| handle.join().unwrap())
            .collect()
    });
    let mut total: i64 = 0;
    for (index, part) in parts.iter().enumerate() {
        println!(
            "row {} sum {} min {} max {}",
            index, part.sum, part.min, part.max
        );
        total += part.sum;
    }
    println!("total {}", total);
}
