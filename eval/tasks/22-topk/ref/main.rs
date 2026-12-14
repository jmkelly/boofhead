use std::cmp::Ordering;
use std::collections::BTreeMap;
use std::io::{self, Read};

struct Entry {
    word: String,
    count: u64,
}

fn compare(a: &Entry, b: &Entry) -> Ordering {
    b.count.cmp(&a.count).then_with(|| a.word.cmp(&b.word))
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
    for word in words {
        *counts.entry(word.clone()).or_insert(0) += 1;
    }
    counts
}

fn ranked(counts: BTreeMap<String, u64>) -> Vec<Entry> {
    let mut entries: Vec<Entry> = counts
        .into_iter()
        .map(|(word, count)| Entry { word, count })
        .collect();
    entries.sort_by(compare);
    entries
}

fn parse_header(lines: &mut std::str::Lines) -> (u64, u64) {
    let top: u64 = lines.next().unwrap().trim().parse().unwrap();
    let total: u64 = lines.next().unwrap().trim().parse().unwrap();
    (top, total)
}

fn render(entries: &[Entry], top: u64, total: u64) -> String {
    let mut out = String::new();
    for (index, entry) in entries.iter().take(top as usize).enumerate() {
        out.push_str(&format!("{} {} {}\n", index + 1, entry.word, entry.count));
    }
    out.push_str(&format!("distinct {} total {}\n", entries.len(), total));
    out
}

fn main() {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input).unwrap();
    let mut lines = input.lines();
    let (top, total) = parse_header(&mut lines);
    let words = read_words(&mut lines, total);
    let entries = ranked(tally(&words));
    print!("{}", render(&entries, top, total));
}
