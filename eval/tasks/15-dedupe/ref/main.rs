use std::cmp::Ordering;
use std::collections::{BTreeMap, HashSet};
use std::io::{self, Read};

struct Duplicate {
    word: String,
    count: u64,
}

fn compare(a: &Duplicate, b: &Duplicate) -> Ordering {
    b.count.cmp(&a.count).then_with(|| a.word.cmp(&b.word))
}

fn parse_count(input: &str) -> usize {
    input.lines().next().unwrap().trim().parse().unwrap()
}

fn read_words(input: &str, count: usize) -> Vec<String> {
    input.lines().skip(1).take(count).map(String::from).collect()
}

fn main() {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input).unwrap();
    let total = parse_count(&input);
    let words = read_words(&input, total);
    let mut counts: BTreeMap<String, u64> = BTreeMap::new();
    let mut order: Vec<(String, usize)> = Vec::new();
    let mut seen: HashSet<String> = HashSet::new();
    for (index, word) in words.iter().enumerate() {
        *counts.entry(word.clone()).or_insert(0) += 1;
        if seen.insert(word.clone()) {
            order.push((word.clone(), index + 1));
        }
    }
    let mut out = String::new();
    for (word, first) in &order {
        out.push_str(&format!("{} {}\n", first, word));
    }
    out.push_str(&format!(
        "unique {} total {} repeats {}\n",
        order.len(),
        total,
        total - order.len()
    ));
    let mut entries: Vec<Duplicate> = counts
        .iter()
        .filter(|(_, count)| **count >= 2)
        .map(|(word, count)| Duplicate {
            word: word.clone(),
            count: *count,
        })
        .collect();
    entries.sort_by(compare);
    if entries.is_empty() {
        out.push_str("none\n");
    } else {
        for item in &entries {
            out.push_str(&format!("{} {}\n", item.word, item.count));
        }
    }
    print!("{}", out);
}
