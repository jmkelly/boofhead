use std::collections::BTreeMap;
use std::io::{self, Read};

fn report(accounts: &BTreeMap<u64, i64>, last: bool) -> String {
    let mut out = String::new();
    let mut total = 0i64;
    for (id, balance) in accounts {
        out.push_str(&format!("{} {}\n", id, balance));
        total += balance;
    }
    let label = if last { "end" } else { "report" };
    out.push_str(&format!(
        "{} total {} accounts {}\n",
        label,
        total,
        accounts.len()
    ));
    out
}

fn main() {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input).unwrap();
    let mut lines = input.lines();
    let count: usize = lines.next().unwrap().trim().parse().unwrap();
    let mut accounts: BTreeMap<u64, i64> = BTreeMap::new();
    let mut out = String::new();
    for (index, line) in lines.take(count).enumerate() {
        let parts: Vec<&str> = line.split(' ').collect();
        let number = index + 1;
        match parts[0] {
            "report" => out.push_str(&report(&accounts, false)),
            "open" if parts.len() == 2 => {
                let id: u64 = parts[1].parse().unwrap();
                if accounts.contains_key(&id) {
                    out.push_str(&format!("error {} exists\n", number));
                } else {
                    accounts.insert(id, 0);
                }
            }
            "deposit" if parts.len() == 3 => {
                let id: u64 = parts[1].parse().unwrap();
                let amount: i64 = parts[2].parse().unwrap();
                if !accounts.contains_key(&id) {
                    out.push_str(&format!("error {} noacct\n", number));
                } else {
                    *accounts.get_mut(&id).unwrap() += amount;
                }
            }
            "withdraw" if parts.len() == 3 => {
                let id: u64 = parts[1].parse().unwrap();
                let amount: i64 = parts[2].parse().unwrap();
                match accounts.get_mut(&id) {
                    None => out.push_str(&format!("error {} noacct\n", number)),
                    Some(balance) if *balance < amount => {
                        out.push_str(&format!("error {} funds\n", number))
                    }
                    Some(balance) => *balance -= amount,
                }
            }
            "transfer" if parts.len() == 4 => {
                let from: u64 = parts[1].parse().unwrap();
                let to: u64 = parts[2].parse().unwrap();
                let amount: i64 = parts[3].parse().unwrap();
                if !accounts.contains_key(&from) || !accounts.contains_key(&to) {
                    out.push_str(&format!("error {} noacct\n", number));
                } else if accounts[&from] < amount {
                    out.push_str(&format!("error {} funds\n", number));
                } else {
                    *accounts.get_mut(&from).unwrap() -= amount;
                    *accounts.get_mut(&to).unwrap() += amount;
                }
            }
            "close" if parts.len() == 2 => {
                let id: u64 = parts[1].parse().unwrap();
                match accounts.get(&id) {
                    None => out.push_str(&format!("error {} noacct\n", number)),
                    Some(balance) if *balance != 0 => {
                        out.push_str(&format!("error {} balance\n", number))
                    }
                    Some(_) => {
                        accounts.remove(&id);
                    }
                }
            }
            _ => out.push_str(&format!("error {} unknown\n", number)),
        }
    }
    out.push_str(&report(&accounts, true));
    print!("{}", out);
}
