# Task: find repeated word pairs

Write a program that counts adjacent word pairs and reports the repeated ones.

## Input

Line 1 is a decimal count `N` between 1 and 1000. The next `N` lines each hold
one word: one to 20 printable ASCII bytes with no spaces. Words are case
sensitive.

A bigram is an ordered pair of words on two consecutive lines. There are `N - 1`
bigrams.

## Output

For every bigram that occurs at least twice, print:

```
<first> <second> <count>
```

Order the lines by count from largest to smallest, then by the first word in
ascending byte order, then by the second word in ascending byte order.

After those lines, print one summary line:

```
pairs <P> repeats <R>
```

`P` is the number of distinct bigrams and `R` is the number of bigrams that
occur at least twice. If `R` is 0, print `none` before the summary line.

Every line ends with a newline.

## Example

Input:

```
5
a
b
a
b
a
```

Output:

```
a b 2
b a 2
pairs 2 repeats 2
```

## Constraints

- Read only standard input and write only standard output.
- No arithmetic overflows.
- The output must be byte exact.
