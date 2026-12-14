use std::cmp::Ordering;
use std::io::{self, Read};

struct Record {
    name: String,
    score: i64,
    time: u64,
}

fn parse_record(line: &str) -> Record {
    let mut fields = line.split(' ');
    Record {
        name: fields.next().unwrap().to_string(),
        score: fields.next().unwrap().parse().unwrap(),
        time: fields.next().unwrap().parse().unwrap(),
    }
}

fn parse_count(input: &str) -> usize {
    input.lines().next().unwrap().trim().parse().unwrap()
}

fn read_records(input: &str, count: usize) -> Vec<Record> {
    let mut records = Vec::with_capacity(count);
    for line in input.lines().skip(1).take(count) {
        records.push(parse_record(line));
    }
    records
}

fn compare(a: &Record, b: &Record) -> Ordering {
    b.score
        .cmp(&a.score)
        .then_with(|| a.time.cmp(&b.time))
        .then_with(|| a.name.cmp(&b.name))
}

fn report(records: &[Record]) -> String {
    let mut out = String::new();
    let mut total: i64 = 0;
    for record in records {
        out.push_str(&format!(
            "{} {} {}\n",
            record.name, record.score, record.time
        ));
        total += record.score;
    }
    out.push_str(&format!(
        "first {} last {} sumscore {}\n",
        records[0].name,
        records[records.len() - 1].name,
        total
    ));
    out
}

fn main() {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input).unwrap();
    let count = parse_count(&input);
    let mut records = read_records(&input, count);
    records.sort_by(compare);
    print!("{}", report(&records));
}
