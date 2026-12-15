# Task: indexed affine transform

Write a program that transforms every element of a list of integers and reports
summary values for the transformed list.

Use the language's L0 concurrency. In Boofhead, call `par.map` with a small
copy-shaped context carrying the two coefficients and a `pure` kernel that also
uses the element index. In Rust, use scoped threads over index chunks. The
output must be identical for every worker count and scheduling order.

## Input

Line 1 holds three decimal integers separated by one space: `N`, `a`, and `b`.
`N` is between 1 and 500, and `a` and `b` are between -100 and 100. The next `N`
lines each hold one integer `x` between -1000 and 1000.

## Output

Print the transformed values in index order on one line, separated by single
spaces and ending with a newline. For each index `i` from 0 to `N-1`, the value is

```
y_i = a * x_i + b + (i mod 7)
```

Then print one summary line:

```
sum <S> max <mx> min <mn>
```

`S` is the sum of all `y_i`, and `mx` and `mn` are the largest and smallest
transformed values.

## Example

Input:

```
3 2 1
1
2
3
```

Output:

```
3 6 9
sum 18 max 9 min 3
```

## Constraints

- Read only standard input and write only standard output.
- All arithmetic fits in a signed 64 bit integer.
- The output must be byte exact.
