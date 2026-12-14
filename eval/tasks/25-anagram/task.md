# Task: group anagrams

Write a program that groups words that are anagrams of each other.

## Input

Line 1 is a decimal count `N` between 1 and 200. The next `N` lines each hold one
word: one to 20 ASCII lowercase letters, `a` to `z`.

Two words belong to the same group when one is a rearrangement of the other.

## Output

Print one line per group. The words in a group are sorted in ascending byte
order and separated by one space, with no trailing space.

Order the groups by size from largest to smallest, then by the first word of the
group in ascending byte order.

Then print one summary line:

```
groups <G> words <N>
```

`G` is the number of groups.

Every line ends with a newline.

## Example

Input:

```
6
eat
tea
ate
tan
nat
bat
```

Output:

```
ate eat tea
nat tan
bat
groups 3 words 6
```

## Constraints

- Read only standard input and write only standard output.
- No arithmetic overflows.
- The output must be byte exact.
