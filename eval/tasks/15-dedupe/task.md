# Task: stable deduplication

Write a program that removes repeated words, then reports the duplicates.

## Input

Line 1 is a decimal count `N` between 0 and 2000. The next `N` lines each hold
one word: one to 40 printable ASCII bytes with no spaces. Words are case
sensitive. At least one word is present when `N` is greater than 0.

## Output

First print each distinct word once, in order of first appearance:

```
<index> <word>
```

`<index>` is the 1-based line number of the first appearance. Then print:

```
unique <U> total <N> repeats <R>
```

`U` is the number of distinct words and `R` is `N` minus `U`.

Then print one line for each word that appears at least twice:

```
<word> <count>
```

Order those lines by count from largest to smallest, breaking ties by the word
in ascending byte order. If no word repeats, print `none` instead.

Every line ends with a newline.

## Example

Input:

```
5
a
b
a
c
b
```

Output:

```
1 a
2 b
4 c
unique 3 total 5 repeats 2
a 2
b 2
```

## Constraints

- Read only standard input and write only standard output.
- No arithmetic overflows.
- The output must be byte exact.
