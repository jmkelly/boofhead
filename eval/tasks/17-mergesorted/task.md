# Task: merge sorted lists

Write a program that merges two sorted integer lists into their union.

## Input

Four lines:

```
<n>
<n integers separated by one space>
<m>
<m integers separated by one space>
```

`n` and `m` are decimal counts from 0 to 1000. Each list is strictly increasing:
there are no duplicate values inside one list. Every value is between -1000000000
and 1000000000. When a count is 0, its list line is empty.

## Output

Print the union of the two lists, strictly increasing, on one line, with one
space between values and no trailing space. If the union is empty, print
`empty`.

Then print:

```
union <U> intersection <I> left <n> right <m>
```

`U` is the number of values in the union and `I` is the number of values that
appear in both lists.

Every line ends with a newline.

## Example

Input:

```
3
1 3 5
3
2 3 4
```

Output:

```
1 2 3 4 5
union 5 intersection 1 left 3 right 3
```

## Constraints

- Read only standard input and write only standard output.
- The input is valid; no error reporting is needed.
- No arithmetic overflows.
- The output must be byte exact.
