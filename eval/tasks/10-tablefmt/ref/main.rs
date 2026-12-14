use std::io::{self, Read};

struct Row {
    name: String,
    qty: u64,
    price: u64,
}

fn digits(mut n: u64) -> u64 {
    if n == 0 {
        return 1;
    }
    let mut count = 0;
    while n > 0 {
        count += 1;
        n /= 10;
    }
    count
}

fn pad_left(s: &str, width: u64) -> String {
    let mut out = String::new();
    let mut i = s.len() as u64;
    while i < width {
        out.push(' ');
        i += 1;
    }
    out.push_str(s);
    out
}

fn pad_right(s: &str, width: u64) -> String {
    let mut out = String::from(s);
    let mut i = s.len() as u64;
    while i < width {
        out.push(' ');
        i += 1;
    }
    out
}

fn price(cents: u64) -> String {
    format!("{}.{:02}", cents / 100, cents % 100)
}

fn border(a: u64, b: u64, c: u64) -> String {
    let widths = [a, b, c];
    let mut out = String::from("+");
    for width in widths {
        out.push_str(&"-".repeat((width + 2) as usize));
        out.push('+');
    }
    out.push('\n');
    out
}

fn row(a: &str, b: &str, c: &str, wa: u64, wb: u64, wc: u64) -> String {
    format!(
        "| {} | {} | {} |\n",
        pad_right(a, wa),
        pad_left(b, wb),
        pad_left(c, wc)
    )
}

fn main() {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input).unwrap();
    let mut lines = input.lines();
    let count: u64 = lines.next().unwrap().trim().parse().unwrap();
    let mut rows: Vec<Row> = Vec::new();
    let mut name_w = 5u64;
    let mut qty_w = 3u64;
    let mut price_w = 5u64;
    for line in lines.take(count as usize) {
        let mut parts = line.split(',');
        let name = parts.next().unwrap().to_string();
        let qty: u64 = parts.next().unwrap().parse().unwrap();
        let cents: u64 = parts.next().unwrap().parse().unwrap();
        name_w = name_w.max(name.len() as u64);
        qty_w = qty_w.max(digits(qty));
        price_w = price_w.max(price(cents).len() as u64);
        rows.push(Row { name, qty, price: cents });
    }

    let mut out = String::new();
    out.push_str(&border(name_w, qty_w, price_w));
    out.push_str(&row("Item", "Qty", "Price", name_w, qty_w, price_w));
    out.push_str(&border(name_w, qty_w, price_w));
    for item in &rows {
        out.push_str(&row(
            &item.name,
            &item.qty.to_string(),
            &price(item.price),
            name_w,
            qty_w,
            price_w,
        ));
    }
    out.push_str(&border(name_w, qty_w, price_w));
    print!("{}", out);
}
