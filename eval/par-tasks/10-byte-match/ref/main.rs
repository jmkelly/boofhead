use std::io::{self, Read};
use std::thread;

struct Chunk {
    matched: u64,
    diff: u64,
    first: i64,
}

fn read_input() -> String {
    let mut text = String::new();
    io::stdin().read_to_string(&mut text).unwrap();
    text
}

fn compare_chunk(base: usize, left: &[u8], right: &[u8]) -> Chunk {
    let mut matched: u64 = 0;
    let mut diff: u64 = 0;
    let mut first: i64 = -1;
    for (j, (&x, &y)) in left.iter().zip(right.iter()).enumerate() {
        if x == y {
            matched += 1;
        } else {
            diff += 1;
            if first < 0 {
                first = (base + j) as i64;
            }
        }
    }
    Chunk {
        matched,
        diff,
        first,
    }
}

fn main() {
    let text = read_input();
    let lines: Vec<&str> = text.lines().collect();
    let left = lines[0].as_bytes();
    let right = lines[1].as_bytes();
    let n = left.len();
    let parts: Vec<Chunk> = thread::scope(|scope| {
        let mut handles = Vec::new();
        let mut base = 0usize;
        for (a, b) in left.chunks(32).zip(right.chunks(32)) {
            let start = base;
            base += a.len();
            handles.push(scope.spawn(move || compare_chunk(start, a, b)));
        }
        handles
            .into_iter()
            .map(|handle| handle.join().unwrap())
            .collect()
    });
    let mut matched: u64 = 0;
    let mut diff: u64 = 0;
    let mut first: i64 = -1;
    for part in &parts {
        matched += part.matched;
        diff += part.diff;
        if first < 0 && part.first >= 0 {
            first = part.first;
        }
    }
    println!("len {} match {} diff {} first {}", n, matched, diff, first);
}
