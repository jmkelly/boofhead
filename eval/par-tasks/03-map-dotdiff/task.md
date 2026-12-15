# Task: dot product and absolute differences

Write a program that pairs two equal-length lists of integers and reports their
dot product, total absolute difference, and largest absolute difference.

Use the language's L0 concurrency. In Boofhead, freeze the second vector and
pass it as the context of `par.map` over the first vector with a `pure` kernel.
In Rust, use scoped threads over chunks. The result must be deterministic and
race-free.

## Input

Line 1 is a decimal count `N` between 1 and 2000. Line 2 holds `N` integers
`a_i`. Line 3 holds `N` integers `b_i`. Every value is between -1000 and 1000.

## Output

Print exactly one line:

```
dot <D> l1 <L> maxdiff <M>
```

`D` is `sum a_i * b_i`, `L` is `sum |a_i - b_i|`, and `M` is the largest
`|a_i - b_i|`. Every line ends with a newline.

## Example

Input:

```
3
1 2 3
4 -1 2
```

Output:

```
dot 8 l1 7 maxdiff 3
```

## Constraints

- Read only standard input and write only standard output.
- All arithmetic fits in a signed 64 bit integer.
- The output must be byte exact.
