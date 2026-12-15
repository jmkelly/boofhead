# Task: parallel range accumulation

Write a program that sums a list of integers and a weighted checksum of the same
list.

Use the language's L0 task surface so the work runs in parallel. In Boofhead,
freeze the vector and split the index range with `task.spawn` and `task.join`;
a recursive task tree that stops at short ranges is a good shape. In Rust, use
scoped threads over index ranges. The result must be deterministic and
race-free.

## Input

Line 1 is a decimal count `N` between 1 and 5000. The next `N` lines each hold
one integer `x_i` between -1000 and 1000.

## Output

Print exactly one line:

```
sum <S> checksum <C>
```

`S` is `sum x_i` and `C` is `sum x_i * (i + 1)` with `i` starting at 0. Every
line ends with a newline.

## Example

Input:

```
4
3
-1
2
5
```

Output:

```
sum 9 checksum 27
```

## Constraints

- Read only standard input and write only standard output.
- All arithmetic fits in a signed 64 bit integer.
- The output must be byte exact.
