# Task: Vigenere cipher

Write a program that encrypts or decrypts ASCII text with a Vigenere cipher.

## Input

Line 1 is one word, either `enc` or `dec`, followed by a newline.

Line 2 is the key: one to 32 lowercase ASCII letters, followed by a newline.

The payload is every byte after the second newline, up to 20000 bytes. It is
ASCII and may contain newlines.

## Cipher

Each key letter stands for a shift from 0 (`a`) to 25 (`z`). Walk the payload.
For each ASCII letter, apply the shift of the next key letter, cycling through
the key. Encryption adds the shift modulo 26 and decryption subtracts it modulo
26. Uppercase letters stay uppercase and lowercase stay lowercase; the letter
`a` or `A` has value 0. Every other byte is copied unchanged and does not
advance the key.

## Output

The transformed payload, exactly, with no extra newline.

## Example

Input:

```
enc
lemon
attack at dawn
```

Output:

```
lxfopv ef rnhr
```

## Constraints

- Read only standard input and write only standard output.
- The payload may be empty, in which case the output is empty.
- No arithmetic overflows; shifts are at most 25.
- The output must be byte exact.
