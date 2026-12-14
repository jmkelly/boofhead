# Task: tokenize a tiny language

Write a program that turns one program text into a token stream.

## Input

The whole of standard input is program text in ASCII, at most 100000 bytes. The
lexical rules follow. Tokens are separated by any amount of space, tab, or
newline.

- Keyword: exactly one of `let`, `if`, `else`, `while`, `print`.
- Identifier: a run of ASCII letters, digits, and underscore, starting with a
  letter or underscore. An identifier is never a keyword.
- Integer: a run of ASCII digits with no leading zero unless the number is
  exactly `0`.
- String: a double quote, then zero or more printable ASCII bytes from 0x20 to
  0x7e other than a double quote and a backslash, then a closing double quote.
  There are no escapes and strings never span a line.
- Operator: one of the two byte forms `<=`, `>=`, `==`, `!=`, or one of the one
  byte forms `+ - * / ( ) { } ; , < > =`.
- End of input.

The input is valid: every quote is closed and no other byte occurs.

## Output

Print one token per line:

```
KW <word>
ID <name>
INT <digits>
STR <content>
OP <operator>
END
```

`<word>` and `<name>` are printed as they appear. `<digits>` is the integer text
as it appears, so `0` prints as `0` and `1000000` as `1000000`. `<content>` is
the bytes between the quotes. `<operator>` is the one or two byte operator text.
The final line is always `END`.

## Example

Input:

```
let x = 1 + 2 * 3
```

Output:

```
KW let
ID x
OP =
INT 1
OP +
INT 2
OP *
INT 3
END
```

## Constraints

- Read only standard input and write only standard output.
- The input is valid under these rules; no error tokens are needed.
- The output must be byte exact.
