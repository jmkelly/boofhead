use std::collections::BTreeMap;
use std::io::{self, Read};

fn report(stock: &BTreeMap<String, i64>, last: bool) -> String {
    let mut out = String::new();
    let mut total = 0i64;
    for (item, qty) in stock {
        out.push_str(&format!("{} {}\n", item, qty));
        total += qty;
    }
    if last {
        out.push_str(&format!("end total {} items {}\n", total, stock.len()));
    } else {
        out.push_str(&format!("report total {}\n", total));
    }
    out
}

fn apply(stock: &mut BTreeMap<String, i64>, verb: &str, item: &str, qty: i64) -> Option<&'static str> {
    match verb {
        "add" => {
            *stock.entry(item.to_string()).or_insert(0) += qty;
            None
        }
        "remove" => {
            let current = *stock.get(item).unwrap_or(&0);
            if current >= qty {
                stock.insert(item.to_string(), current - qty);
                None
            } else {
                Some("short")
            }
        }
        "set" => {
            stock.insert(item.to_string(), qty);
            None
        }
        _ => Some("unknown"),
    }
}

fn main() {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input).unwrap();
    let mut lines = input.lines();
    let count: u64 = lines.next().unwrap().trim().parse().unwrap();
    let mut stock: BTreeMap<String, i64> = BTreeMap::new();
    let mut out = String::new();
    for (index, line) in lines.take(count as usize).enumerate() {
        let parts: Vec<&str> = line.split(' ').collect();
        if parts[0] == "report" {
            out.push_str(&report(&stock, false));
            continue;
        }
        if parts.len() < 3 {
            out.push_str(&format!("error {} unknown\n", index + 1));
            continue;
        }
        let qty: i64 = parts[2].parse().unwrap();
        if let Some(reason) = apply(&mut stock, parts[0], parts[1], qty) {
            out.push_str(&format!("error {} {}\n", index + 1, reason));
        }
    }
    out.push_str(&report(&stock, true));
    print!("{}", out);
}
