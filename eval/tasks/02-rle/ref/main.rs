use std::io::{self, Read, Write};

enum Mode {
    Encode,
    Decode,
}

fn parse_mode(name: &[u8]) -> Option<Mode> {
    match name {
        b"enc" => Some(Mode::Encode),
        b"dec" => Some(Mode::Decode),
        _ => None,
    }
}

fn find_newline(input: &[u8]) -> usize {
    input.iter().position(|&b| b == b'\n').unwrap()
}

fn encode(payload: &[u8]) -> Vec<u8> {
    let mut out: Vec<u8> = Vec::new();
    let mut i = 0;
    while i < payload.len() {
        let b = payload[i];
        let mut j = i;
        while j < payload.len() && payload[j] == b {
            j += 1;
        }
        out.extend_from_slice(format!("{}", j - i).as_bytes());
        out.push(b);
        i = j;
    }
    out
}

fn decode(payload: &[u8]) -> Vec<u8> {
    let mut out: Vec<u8> = Vec::new();
    let mut i = 0;
    while i < payload.len() {
        let mut n: u64 = 0;
        while i < payload.len() && payload[i].is_ascii_digit() {
            n = n * 10 + u64::from(payload[i] - b'0');
            i += 1;
        }
        if i < payload.len() {
            let b = payload[i];
            i += 1;
            for _ in 0..n {
                out.push(b);
            }
        }
    }
    out
}

fn main() {
    let mut input: Vec<u8> = Vec::new();
    io::stdin().read_to_end(&mut input).unwrap();
    let nl = find_newline(&input);
    let out = match parse_mode(&input[..nl]) {
        Some(Mode::Encode) => encode(&input[nl + 1..]),
        Some(Mode::Decode) => decode(&input[nl + 1..]),
        None => Vec::new(),
    };
    let stdout = io::stdout();
    let mut handle = stdout.lock();
    handle.write_all(&out).unwrap();
    handle.flush().unwrap();
}
