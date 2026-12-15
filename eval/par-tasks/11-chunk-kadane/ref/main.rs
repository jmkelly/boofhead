use std::io::{self, Read};
use std::thread;

struct Agg {
    total: i64,
    pre: i64,
    suf: i64,
    best: i64,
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

fn chunk_agg(values: &[i64]) -> Agg {
    let mut total: i64 = 0;
    let mut pre = values[0];
    let mut best = values[0];
    let mut run: i64 = 0;
    for &x in values {
        total += x;
        if total > pre {
            pre = total;
        }
        run += x;
        if run > best {
            best = run;
        }
        if run < 0 {
            run = 0;
        }
    }
    let mut suf = values[values.len() - 1];
    let mut back: i64 = 0;
    for &x in values.iter().rev() {
        back += x;
        if back > suf {
            suf = back;
        }
    }
    Agg {
        total,
        pre,
        suf,
        best,
    }
}

fn main() {
    let text = read_input();
    let vals = parse_ints(&text);
    let n = vals[0] as usize;
    let data = &vals[1..1 + n];
    let parts: Vec<Agg> = thread::scope(|scope| {
        let mut handles = Vec::new();
        for chunk in data.chunks(64) {
            handles.push(scope.spawn(move || chunk_agg(chunk)));
        }
        handles
            .into_iter()
            .map(|handle| handle.join().unwrap())
            .collect()
    });
    let mut total = parts[0].total;
    let mut pre = parts[0].pre;
    let mut suf = parts[0].suf;
    let mut best = parts[0].best;
    for part in &parts[1..] {
        let ntotal = total + part.total;
        let mut nbest = best;
        if part.best > nbest {
            nbest = part.best;
        }
        let cross = suf + part.pre;
        if cross > nbest {
            nbest = cross;
        }
        let mut npre = pre;
        let alt_pre = total + part.pre;
        if alt_pre > npre {
            npre = alt_pre;
        }
        let mut nsuf = part.suf;
        let alt_suf = part.total + suf;
        if alt_suf > nsuf {
            nsuf = alt_suf;
        }
        total = ntotal;
        pre = npre;
        suf = nsuf;
        best = nbest;
    }
    println!("best {} total {}", best, total);
}
