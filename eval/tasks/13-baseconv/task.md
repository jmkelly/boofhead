# Task: base conversion

Write a program that converts unsigned integers between bases 2 and 36.

## Input

Line 1 is a decimal count `N` between 0 and 200. The next `N` lines each hold:

```
<value> <from> <to>
```

The three fields are separated by one space. `from` and `to` are decimal
integers from 2 to 36. `value` is a nonempty run of digits `0` to `9` and `a` to
`z`, each standing for its usual value, 0 to 35. The value fits in 64 unsigned
bits. It has no sign, no prefix, and no leading zero unless it is `0`.

## Output

For each line, print the value in the target base: lowercase digits `0` to `9`
and `a` to `z`, no prefix, no leading zeros except for the value zero which
prints as `0`.

If `value` contains a digit that is not valid in the source base, print
`invalid` instead. The other fields are always valid.

Every output line ends with a newline.

## Example

Input:

```
3
255 10 16
ff 16 10
1010 2 10
```

Output:

```
ff
255
10
```

## Constraints

- Read only standard input and write only standard output.
- `18446744073709551615` is a valid input value and prints as itself in base 10.
- No arithmetic overflows; the value fits in 64 unsigned bits.
- The output must be byte exact.
