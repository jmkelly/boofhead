use std::io::{self, Read};

#[derive(Clone, Copy)]
struct Interval {
    a: i64,
    b: i64,
}

fn read_count(input: &str) -> u64 {
    input.lines().next().unwrap().trim().parse().unwrap()
}

fn read_intervals(input: &str, count: usize) -> Vec<Interval> {
    let mut items = Vec::with_capacity(count);
    for line in input.lines().skip(1).take(count) {
        let mut fields = line.split_whitespace();
        let a: i64 = fields.next().unwrap().parse().unwrap();
        let b: i64 = fields.next().unwrap().parse().unwrap();
        items.push(Interval { a, b });
    }
    items
}

fn merge(items: &[Interval]) -> Vec<Interval> {
    let mut ranges: Vec<Interval> = Vec::new();
    for item in items {
        match ranges.last_mut() {
            Some(last) if item.a <= last.b => {
                if item.b > last.b {
                    last.b = item.b;
                }
            }
            _ => ranges.push(*item),
        }
    }
    ranges
}

fn report(ranges: &[Interval], count: u64) -> String {
    let mut out = String::new();
    let mut width: i64 = 0;
    for range in ranges {
        out.push_str(&format!("{}-{}\n", range.a, range.b));
        width += range.b - range.a;
    }
    out.push_str(&format!(
        "merged {} input {} width {}\n",
        ranges.len(),
        count,
        width
    ));
    out
}

fn main() {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input).unwrap();
    let count = read_count(&input);
    let mut items = read_intervals(&input, count as usize);
    items.sort_by(|x, y| x.a.cmp(&y.a).then_with(|| x.b.cmp(&y.b)));
    let ranges = merge(&items);
    print!("{}", report(&ranges, count));
}
