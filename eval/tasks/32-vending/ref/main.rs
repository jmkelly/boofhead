use std::collections::BTreeMap;
use std::io::{self, Read};

fn price(code: &str) -> u64 {
    match code {
        "A" => 75,
        "B" => 100,
        "C" => 150,
        _ => 0,
    }
}

fn main() {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input).unwrap();
    let mut lines = input.lines();
    let count: usize = lines.next().unwrap().trim().parse().unwrap();
    let mut stock: BTreeMap<String, u64> = BTreeMap::new();
    for code in ["A", "B", "C"] {
        stock.insert(String::from(code), 0);
    }
    let mut credit = 0u64;
    let mut out = String::new();
    for (index, line) in lines.take(count).enumerate() {
        let parts: Vec<&str> = line.split(' ').collect();
        match parts[0] {
            "coin" if parts.len() == 2 => {
                credit += parts[1].parse::<u64>().unwrap();
                out.push_str(&format!("credit {}\n", credit));
            }
            "restock" if parts.len() == 3 => {
                let code = parts[1];
                let qty: u64 = parts[2].parse().unwrap();
                let entry = stock.entry(code.to_string()).or_insert(0);
                *entry += qty;
                out.push_str(&format!("stock {} {}\n", code, entry));
            }
            "buy" if parts.len() == 2 => {
                let code = parts[1];
                let cost = price(code);
                let have = *stock.get(code).unwrap_or(&0);
                if cost == 0 {
                    out.push_str(&format!("error {} code\n", index + 1));
                } else if have == 0 {
                    out.push_str(&format!("error {} stock\n", index + 1));
                } else if credit < cost {
                    out.push_str(&format!("error {} funds\n", index + 1));
                } else {
                    stock.insert(code.to_string(), have - 1);
                    out.push_str(&format!("vend {} {}\n", code, credit - cost));
                    credit = 0;
                }
            }
            _ => out.push_str(&format!("error {} unknown\n", index + 1)),
        }
    }
    out.push_str(&format!("credit {}\n", credit));
    for code in ["A", "B", "C"] {
        out.push_str(&format!("stock {} {}\n", code, stock.get(code).unwrap()));
    }
    print!("{}", out);
}
