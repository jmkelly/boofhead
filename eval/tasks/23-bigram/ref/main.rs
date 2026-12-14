use std::cmp::Ordering;
use std::collections::BTreeMap;
use std::io::{self, Read};

struct Entry {
    pair: String,
    count: u64,
}

fn compare(a: &Entry, b: &Entry) -> Ordering {
    b.count.cmp(&a.count).then_with(|| a.pair.cmp(&b.pair))
}

fn read_words(lines: &mut std::str::Lines, total: u64) -> Vec<String> {
    let mut words = Vec::new();
    for _ in 0..total {
        words.push(lines.next().unwrap().to_string());
    }
    words
}

fn tally(words: &[String]) -> BTreeMap<String, u64> {
    let mut counts: BTreeMap<String, u64> = BTreeMap::new();
    for window in words.windows(2) {
        let pair = format!("{} {}", window[0], window[1]);
        *counts.entry(pair).or_insert(0) += 1;
    }
    counts
}

fn ranked(counts: BTreeMap<String, u64>) -> Vec<Entry> {
    let mut entries: Vec<Entry> = counts
        .into_iter()
        .map(|(pair, count)| Entry { pair, count })
        .collect();
    entries.sort_by(compare);
    entries
}

fn render(entries: &[Entry]) -> (String, u64) {
    let mut out = String::new();
    let mut repeats = 0u64;
    for entry in entries {
        if entry.count >= 2 {
            out.push_str(&format!("{} {}\n", entry.pair, entry.count));
            repeats += 1;
        }
    }
    if repeats == 0 {
        out.push_str("none\n");
    }
    out.push_str(&format!("pairs {} repeats {}\n", entries.len(), repeats));
    (out, repeats)
}

fn main() {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input).unwrap();
    let mut lines = input.lines();
    let total: u64 = lines.next().unwrap().trim().parse().unwrap();
    let words = read_words(&mut lines, total);
    let entries = ranked(tally(&words));
    let (out, _) = render(&entries);
    print!("{}", out);
}
