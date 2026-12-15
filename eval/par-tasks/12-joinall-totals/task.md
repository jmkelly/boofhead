# Task: totals over parallel tasks

Write a program that reports the sum, sum of squares, and positive count of a
list of integers.

Use the language's L0 task surface. In Boofhead, freeze the vector, spawn a
fixed set of tasks, join them with `task.join_all`, and combine the results in
task order. In Rust, use scoped threads over index ranges. The result must be
deterministic and race-free.

## Input

Line 1 is a decimal count `N` between 1 and 4000. The next `N` lines each hold
one integer `x` between -1000 and 1000.

## Output

Print exactly one line:

```
sum <S> sumsq <Q> positive <P>
```

`S` is `sum x`, `Q` is `sum x*x`, and `P` is the number of elements greater
than zero. Every line ends with a newline.

## Example

Input:

```
4
3
-1
2
0
```

Output:

```
sum 4 sumsq 14 positive 2
```

## Constraints

- Read only standard input and write only standard output.
- All arithmetic fits in a signed 64 bit integer.
- The output must be byte exact.
