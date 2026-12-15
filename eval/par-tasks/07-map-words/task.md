# Task: word length and case summary

Write a program that summarises a list of ASCII words.

Use the language's L0 concurrency. In Boofhead, call `par.map` over the words
with a `pure` kernel returning the length and uppercase count of one word. In
Rust, use scoped threads over chunks of words. The result must be deterministic
and race-free.

## Input

Line 1 is a decimal count `N` between 1 and 200. The next `N` lines each hold
one nonempty word made of ASCII letters only.

## Output

Print exactly one line:

```
total <T> min <mn> max <mx> upper <U>
```

`T` is the sum of all word lengths, `mn` and `mx` are the shortest and longest
lengths, and `U` is the total number of uppercase ASCII letters across all
words. Every line ends with a newline.

## Example

Input:

```
3
abC
de
FGHI
```

Output:

```
total 9 min 2 max 4 upper 5
```

## Constraints

- Read only standard input and write only standard output.
- The output must be byte exact.
