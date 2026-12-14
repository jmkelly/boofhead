use std::cmp::Ordering;
use std::collections::BTreeMap;
use std::io::{self, Read};

struct Group {
    words: Vec<String>,
}

struct Head {
    size: usize,
    first: String,
    index: usize,
}

fn signature(word: &str) -> String {
    let mut counts = [0u64; 26];
    for b in word.bytes() {
        counts[(b - b'a') as usize] += 1;
    }
    let mut out = String::new();
    for (index, count) in counts.iter().enumerate() {
        for _ in 0..*count {
            out.push((b'a' + index as u8) as char);
        }
    }
    out
}

fn compare(a: &Head, b: &Head) -> Ordering {
    b.size.cmp(&a.size).then_with(|| a.first.cmp(&b.first))
}

fn main() {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input).unwrap();
    let mut lines = input.lines();
    let count: usize = lines.next().unwrap().trim().parse().unwrap();
    let mut slots: BTreeMap<String, usize> = BTreeMap::new();
    let mut groups: Vec<Group> = Vec::new();
    for _ in 0..count {
        let word = lines.next().unwrap().to_string();
        let sig = signature(&word);
        match slots.get(&sig) {
            Some(index) => groups[*index].words.push(word),
            None => {
                let index = groups.len();
                slots.insert(sig, index);
                groups.push(Group { words: vec![word] });
            }
        }
    }
    let mut heads: Vec<Head> = Vec::new();
    for (index, group) in groups.iter_mut().enumerate() {
        group.words.sort();
        heads.push(Head {
            size: group.words.len(),
            first: group.words[0].clone(),
            index,
        });
    }
    heads.sort_by(compare);
    let mut out = String::new();
    for head in &heads {
        out.push_str(&groups[head.index].words.join(" "));
        out.push('\n');
    }
    out.push_str(&format!("groups {} words {}\n", groups.len(), count));
    print!("{}", out);
}
