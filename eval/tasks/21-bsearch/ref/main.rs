use std::io::{self, Read};

struct Answer {
    index: usize,
    probes: u64,
    found: bool,
}

fn parse_ints(line: &str) -> Vec<i64> {
    line.split_whitespace()
        .map(|field| field.parse::<i64>().unwrap())
        .collect()
}

fn lower_bound(a: &[i64], x: i64) -> Answer {
    let mut lo = 0usize;
    let mut hi = a.len();
    let mut probes = 0u64;
    while lo < hi {
        let mid = lo + (hi - lo) / 2;
        probes += 1;
        if a[mid] < x {
            lo = mid + 1;
        } else {
            hi = mid;
        }
    }
    Answer {
        index: lo,
        probes,
        found: lo < a.len() && a[lo] == x,
    }
}

fn render(answer: &Answer) -> String {
    let word = if answer.found { "found" } else { "insert" };
    format!("{} {} probes {}\n", word, answer.index, answer.probes)
}

fn main() {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input).unwrap();
    let mut lines = input.lines();
    let header = parse_ints(lines.next().unwrap());
    let queries = header[1] as u64;
    let array = parse_ints(lines.next().unwrap());
    let mut out = String::new();
    let mut found = 0u64;
    let mut total = 0u64;
    for _ in 0..queries {
        let x: i64 = lines.next().unwrap().trim().parse().unwrap();
        let answer = lower_bound(&array, x);
        total += answer.probes;
        if answer.found {
            found += 1;
        }
        out.push_str(&render(&answer));
    }
    out.push_str(&format!(
        "queries {} found {} probes_total {}\n",
        queries, found, total
    ));
    print!("{}", out);
}
