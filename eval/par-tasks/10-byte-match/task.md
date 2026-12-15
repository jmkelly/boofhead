# Task: bytewise matching positions

Write a program that compares two equal-length ASCII lines position by position.

Use the language's L0 concurrency. In Boofhead, convert the second line to a
frozen byte vector and pass it as the context of `par.map` over the first
line's bytes with a `pure` kernel. In Rust, compare byte chunks with scoped
threads. The result must be deterministic and race-free.

## Input

Two lines, each a nonempty ASCII string of the same length `N` between 1 and
500, using printable characters and no trailing spaces. The input ends with a
newline.

## Output

Print exactly one line:

```
len <N> match <M> diff <D> first <F>
```

`M` is the number of positions where the bytes are equal, `D` is the number
where they differ, and `F` is the smallest differing position, or `-1` when the
lines are equal. Every line ends with a newline.

## Example

Input:

```
abcde
abXde
```

Output:

```
len 5 match 4 diff 1 first 2
```

## Constraints

- Read only standard input and write only standard output.
- The output must be byte exact.
