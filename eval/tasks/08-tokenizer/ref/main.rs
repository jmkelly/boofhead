use std::io::{self, Read};

fn is_letter(b: u8) -> bool {
    b.is_ascii_alphabetic() || b == b'_'
}

fn is_word(b: u8) -> bool {
    is_letter(b) || b.is_ascii_digit()
}

fn is_keyword(word: &[u8]) -> bool {
    matches!(word, b"let" | b"if" | b"else" | b"while" | b"print")
}

fn two_char(a: u8, b: u8) -> bool {
    matches!((a, b), (b'<', b'=') | (b'>', b'=') | (b'=', b'=') | (b'!', b'='))
}

fn main() {
    let mut input: Vec<u8> = Vec::new();
    io::stdin().read_to_end(&mut input).unwrap();
    let mut out = String::new();
    let mut i = 0;
    while i < input.len() {
        let b = input[i];
        if b == b' ' || b == b'\t' || b == b'\n' {
            i += 1;
        } else if is_letter(b) {
            let start = i;
            while i < input.len() && is_word(input[i]) {
                i += 1;
            }
            let word = std::str::from_utf8(&input[start..i]).unwrap();
            if is_keyword(&input[start..i]) {
                out.push_str(&format!("KW {}\n", word));
            } else {
                out.push_str(&format!("ID {}\n", word));
            }
        } else if b.is_ascii_digit() {
            let start = i;
            while i < input.len() && input[i].is_ascii_digit() {
                i += 1;
            }
            out.push_str(&format!("INT {}\n", std::str::from_utf8(&input[start..i]).unwrap()));
        } else if b == b'"' {
            i += 1;
            let start = i;
            while i < input.len() && input[i] != b'"' {
                i += 1;
            }
            out.push_str(&format!("STR {}\n", std::str::from_utf8(&input[start..i]).unwrap()));
            i += 1;
        } else {
            if i + 1 < input.len() && two_char(input[i], input[i + 1]) {
                out.push_str(&format!("OP {}\n", std::str::from_utf8(&input[i..i + 2]).unwrap()));
                i += 2;
            } else {
                out.push_str(&format!("OP {}\n", std::str::from_utf8(&input[i..i + 1]).unwrap()));
                i += 1;
            }
        }
    }
    out.push_str("END\n");
    print!("{}", out);
}
