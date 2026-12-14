# Task: top K words

Write a program that counts words and prints the K most frequent.

## Input

Line 1 is a decimal integer `K` between 1 and 20. Line 2 is a decimal integer `N`
between 0 and 2000. The next `N` lines each hold one word: one to 30 printable
ASCII bytes with no spaces. Words are case sensitive. At least one word is
present when `N` is greater than 0.

## Output

Print the `K` most frequent words, or every distinct word when there are fewer
than `K`. Order by count from largest to smallest, then by the word in ascending
byte order. Use this format, with ranks starting at 1:

```
<rank> <word> <count>
```

Then print one summary line:

```
distinct <D> total <N>
```

`D` is the number of distinct words.

Every line ends with a newline.

## Example

Input:

```
2
5
a
b
a
c
b
```

Output:

```
1 a 2
2 b 2
distinct 3 total 5
```

## Constraints

- Read only standard input and write only standard output.
- No arithmetic overflows.
- The output must be byte exact.
