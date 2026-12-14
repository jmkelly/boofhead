use std::collections::BTreeMap;
use std::io::{self, Read};

#[derive(Clone)]
struct Entry {
    word: String,
    count: u64,
}

fn is_letter(b: u8) -> bool {
    b.is_ascii_alphabetic()
}

fn lower(b: u8) -> u8 {
    b.to_ascii_lowercase()
}

fn flush(word: &mut Vec<u8>, counts: &mut BTreeMap<String, u64>) {
    if word.is_empty() {
        return;
    }
    let key = String::from_utf8(word.clone()).unwrap();
    *counts.entry(key).or_insert(0) += 1;
    word.clear();
}

fn main() {
    let mut input = Vec::new();
    io::stdin().read_to_end(&mut input).unwrap();
    let mut word: Vec<u8> = Vec::new();
    let mut counts: BTreeMap<String, u64> = BTreeMap::new();
    for &b in &input {
        if is_letter(b) {
            word.push(lower(b));
        } else {
            flush(&mut word, &mut counts);
        }
    }
    flush(&mut word, &mut counts);

    let mut entries: Vec<Entry> = Vec::new();
    for (word, count) in &counts {
        entries.push(Entry { word: word.clone(), count: *count });
    }
    entries.sort_by(|a, b| b.count.cmp(&a.count).then_with(|| a.word.cmp(&b.word)));

    let mut out = String::new();
    let mut total: u64 = 0;
    let mut shown: u64 = 0;
    let mut longest = String::from("");
    let mut longest_len: usize = 0;

    for entry in &entries {
        total += entry.count;
        if entry.count >= 2 {
            out.push_str(&format!("{} {}\n", entry.word, entry.count));
            shown += 1;
        }
        if entry.word.len() > longest_len
            || (entry.word.len() == longest_len && entry.word.as_str() < longest.as_str())
        {
            longest = entry.word.clone();
            longest_len = entry.word.len();
        }
    }
    if shown == 0 {
        out.push_str("none\n");
    }
    if entries.is_empty() {
        longest = String::from("-");
        longest_len = 0;
    }
    out.push_str(&format!(
        "total {} distinct {} longest {} {}\n",
        total,
        entries.len(),
        longest,
        longest_len
    ));
    print!("{}", out);
}
