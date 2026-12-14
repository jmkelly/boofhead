use std::io::{self, Read};

fn push_hex(out: &mut String, value: u8) {
    let digits = b"0123456789abcdef";
    out.push(digits[(value >> 4) as usize] as char);
    out.push(digits[(value & 15) as usize] as char);
}

fn hex_slots(out: &mut String, data: &[u8], offset: usize) {
    for slot in 0..16 {
        if slot == 8 {
            out.push(' ');
        }
        if offset + slot < data.len() {
            push_hex(out, data[offset + slot]);
            out.push(' ');
        } else {
            out.push_str("   ");
        }
    }
}

fn printable(b: u8) -> bool {
    (0x20..=0x7e).contains(&b)
}

fn ascii_slots(out: &mut String, data: &[u8], offset: usize) {
    for slot in 0..16 {
        if offset + slot >= data.len() {
            break;
        }
        let b = data[offset + slot];
        if printable(b) {
            out.push(b as char);
        } else {
            out.push('.');
        }
    }
}

fn dump_line(data: &[u8], offset: usize) -> String {
    let mut out = String::new();
    out.push_str(&format!("{:08x}  ", offset));
    hex_slots(&mut out, data, offset);
    out.push('|');
    ascii_slots(&mut out, data, offset);
    out.push_str("|\n");
    out
}

fn main() {
    let mut data: Vec<u8> = Vec::new();
    io::stdin().read_to_end(&mut data).unwrap();
    let mut out = String::new();
    let mut offset = 0usize;
    while offset < data.len() {
        out.push_str(&dump_line(&data, offset));
        offset += 16;
    }
    out.push_str(&format!("total {} bytes\n", data.len()));
    print!("{}", out);
}
