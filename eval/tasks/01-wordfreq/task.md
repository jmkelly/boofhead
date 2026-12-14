# Task: word frequency report

Write a program that reads ASCII text from standard input and reports repeated
words.

## Words

A word is a maximal run of ASCII letters, `a` to `z` and `A` to `Z`. Everything
else is a separator: digits, punctuation, spaces, tabs, and newlines. Case is
ignored, so `The`, `the`, and `THE` are one word. A word may be at most 64
letters. The input is ASCII and at most 100000 bytes.

## Output

For every distinct word whose count is at least 2, print one line:

```
<word> <count>
```

Print the lowercased word, one space, and the count in decimal. Order the lines
by count from largest to smallest. Break ties by the word in ascending byte
order.

After those lines, always print exactly one summary line:

```
total <N> distinct <D> longest <word> <len>
```

`N` is the total number of words, `D` is the number of distinct words, and
`<word>` is the longest word, lowercased, with ties broken by ascending byte
order. `<len>` is its length in bytes. If there are no words at all, print

```
none
total 0 distinct 0 longest - 0
```

If there are words but none repeats, print `none` in place of the word lines.

Every line ends with a single `\n`. Nothing else is written.

## Example

Input:

```
the quick brown fox jumps over the lazy dog
the fox
```

Output:

```
the 3
fox 2
total 11 distinct 8 longest brown 5
```

## Constraints

- Read only standard input and write only standard output.
- Counts fit in 64 unsigned bits and the input size is bounded, so no
  arithmetic overflows.
- The output must be byte exact.
