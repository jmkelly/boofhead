# Task: in-place modular update

Write a program that updates every element of an integer vector in place and
reports aggregate values of the updated vector.

Use the language's L0 concurrency. In Boofhead, call `par.update` on the vector
with a `pure` kernel; the kernel may only change the element at its own index.
In Rust, mutate disjoint chunks with scoped threads. The result must be
deterministic and race-free.

## Input

Line 1 holds three decimal integers separated by one space: `N`, `k`, and `m`.
`N` is between 1 and 2000, `k` between 1 and 50, and `m` between 2 and 10000.
Line 2 holds `N` integers `x_i` between 0 and 9999.

## Output

The updated value at index `i` is

```
y_i = (x_i * k + i) mod m
```

Print exactly one line:

```
sum <S> max <mx> min <mn> hash <H>
```

`S`, `mx`, and `mn` are the sum, largest, and smallest of the updated values.
`H` is computed in index order starting from `H = 0`:

```
H = (H * 131 + y_i) mod 1000000007
```

Every line ends with a newline.

## Example

Input:

```
4 3 10
1 2 3 4
```

Output:

```
sum 16 max 7 min 1 hash 6864536
```

## Constraints

- Read only standard input and write only standard output.
- All arithmetic fits in a signed 64 bit integer.
- The output must be byte exact.
