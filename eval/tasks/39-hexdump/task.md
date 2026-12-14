# Task: hexadecimal dump

Write a program that prints a canonical hexadecimal dump of its input bytes.

## Input

The whole of standard input is a byte sequence of length from 0 to 10000.

## Output

Print one line per group of up to 16 input bytes, in order. Each line is:

- the byte offset of the group, as eight lowercase hexadecimal digits
- two spaces
- sixteen byte slots
- a vertical bar `|`
- the printable form of the bytes in this group
- a vertical bar `|`
- a newline

Each byte slot is the byte as two lowercase hexadecimal digits followed by one
space. A missing slot at the end of the input is three spaces. After the eighth
slot, before the ninth, write one extra space.

The printable form has one character per present byte: a byte from 0x20 to 0x7e
prints as itself, and any other byte prints as `.`. It has no trailing padding.

After the last group print:

```
total <n> bytes
```

`n` is the input length. For empty input there is only the total line.

## Example

Input (14 bytes, ending with a newline):

```
Hello, World!
```

Output:

```
00000000  48 65 6c 6c 6f 2c 20 57  6f 72 6c 64 21 0a       |Hello, World!.|
total 14 bytes
```

## Constraints

- Read only standard input and write only standard output.
- The input may contain any byte values, including zero and 0xff.
- The output must be byte exact.
