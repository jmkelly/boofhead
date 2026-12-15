use std::io::{self, Read};
use std::thread;

struct Counts {
    a: u64,
    e: u64,
    i: u64,
    o: u64,
    u: u64,
    other: u64,
}

fn tally(chunk: &[u8]) -> Counts {
    let mut counts = Counts {
        a: 0,
        e: 0,
        i: 0,
        o: 0,
        u: 0,
        other: 0,
    };
    for &raw in chunk {
        match raw.to_ascii_lowercase() {
            b'a' => counts.a += 1,
            b'e' => counts.e += 1,
            b'i' => counts.i += 1,
            b'o' => counts.o += 1,
            b'u' => counts.u += 1,
            _ => counts.other += 1,
        }
    }
    counts
}

fn main() {
    let mut data = Vec::new();
    io::stdin().read_to_end(&mut data).unwrap();
    let parts: Vec<Counts> = thread::scope(|scope| {
        let mut handles = Vec::new();
        for chunk in data.chunks(32) {
            handles.push(scope.spawn(move || tally(chunk)));
        }
        handles
            .into_iter()
            .map(|handle| handle.join().unwrap())
            .collect()
    });
    let mut total = Counts {
        a: 0,
        e: 0,
        i: 0,
        o: 0,
        u: 0,
        other: 0,
    };
    for part in &parts {
        total.a += part.a;
        total.e += part.e;
        total.i += part.i;
        total.o += part.o;
        total.u += part.u;
        total.other += part.other;
    }
    println!(
        "a {} e {} i {} o {} u {} other {}",
        total.a, total.e, total.i, total.o, total.u, total.other
    );
}
