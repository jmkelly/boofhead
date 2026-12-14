# Task: run length codec

Write a program that encodes text to run length form or decodes it back.

## Input

The first line is one word, either `enc` or `dec`, followed by a newline. The
payload is every byte after that newline, up to 20000 bytes, and may contain
newlines.

For `enc`, the payload is ASCII letters, spaces, and newlines.

For `dec`, the payload is a valid encoded string: one or more pairs of a decimal
count and one byte. The count is between 1 and 1000000 with no leading zero, and
the byte is one of the payload bytes an encoder can produce: a letter, a space,
or a newline. Decoding expands to at most 1000000 bytes.

The payload may be empty. An empty payload produces empty output.

## Output

For `enc`, output the run length form: for each maximal run of one repeated
byte, print the run length in decimal (no leading zeros) followed by that byte.
There are no separators.

For `dec`, output the expanded bytes.

Output is exactly the described bytes, with no extra newline.

## Examples

`enc` with payload `aaab` prints `3a1b`.

`dec` with payload `3a1b` prints `aaab`.

`enc` with payload `hello   world` prints `1h1e2l1o3 1w1o1r1l1d`.

## Constraints

- Read only standard input and write only standard output.
- The program must not trap. All counts and lengths fit in 64 unsigned bits.
- Handle any ASCII byte in the payload, including a newline; print it unchanged.
