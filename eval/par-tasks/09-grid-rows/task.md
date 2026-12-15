# Task: row summaries of a matrix

Write a program that reports the sum, minimum, and maximum of every row of an
integer matrix.

Use the language's L0 concurrency. In Boofhead, freeze the flattened matrix and
call `par.chunks` over the row indices with a `pure` kernel; carry the row width
in the context. In Rust, process rows with scoped threads. The result must be
deterministic and race-free.

## Input

Line 1 holds two decimal integers separated by one space: `R` and `C`, each
between 1 and 50. The next `R` lines each hold `C` integers between -10000 and
10000.

## Output

Print one line per row, with `r` starting at 0:

```
row <r> sum <S> min <mn> max <mx>
```

Then print one final line:

```
total <T>
```

where `T` is the sum of all matrix entries. Every line ends with a newline.

## Example

Input:

```
2 3
1 2 3
-4 5 6
```

Output:

```
row 0 sum 6 min 1 max 3
row 1 sum 7 min -4 max 6
total 13
```

## Constraints

- Read only standard input and write only standard output.
- All arithmetic fits in a signed 64 bit integer.
- The output must be byte exact.
