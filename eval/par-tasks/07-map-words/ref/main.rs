use std::io::{self, Read};
use std::thread;

struct WordOut {
    len: u64,
    upper: u64,
}

fn read_input() -> String {
    let mut text = String::new();
    io::stdin().read_to_string(&mut text).unwrap();
    text
}

fn word_info(word: &str) -> WordOut {
    let upper = word.bytes().filter(|b| b.is_ascii_uppercase()).count() as u64;
    WordOut {
        len: word.len() as u64,
        upper,
    }
}

fn main() {
    let text = read_input();
    let lines: Vec<&str> = text.lines().collect();
    let n = lines[0].trim().parse::<usize>().unwrap();
    let words: Vec<&str> = lines[1..1 + n].to_vec();
    let parts: Vec<Vec<WordOut>> = thread::scope(|scope| {
        let mut handles = Vec::new();
        for chunk in words.chunks(16) {
            handles.push(scope.spawn(move || {
                chunk
                    .iter()
                    .map(|word| word_info(word))
                    .collect::<Vec<WordOut>>()
            }));
        }
        handles
            .into_iter()
            .map(|handle| handle.join().unwrap())
            .collect()
    });
    let mut total: u64 = 0;
    let mut upper: u64 = 0;
    let mut min: u64 = u64::MAX;
    let mut max: u64 = 0;
    for part in &parts {
        for item in part {
            total += item.len;
            upper += item.upper;
            if item.len < min {
                min = item.len;
            }
            if item.len > max {
                max = item.len;
            }
        }
    }
    println!("total {} min {} max {} upper {}", total, min, max, upper);
}
