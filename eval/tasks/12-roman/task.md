# Task: Roman numerals both ways

Write a program that converts between decimal integers and canonical Roman
numerals.

## Input

Line 1 is a decimal count `N` between 1 and 200. The next `N` lines each hold one
token with no spaces.

A token is either a decimal integer from 1 to 3999 with no leading zero and no
sign, or an uppercase Roman numeral. Roman numerals use `I`, `V`, `X`, `L`,
`C`, `D`, `M` and standard subtractive notation for 1 to 3999, for example
`IV`, `IX`, `XL`, `XC`, `CD`, and `CM`.

## Output

For each token, print the same value in the other form: a decimal token prints
as its canonical Roman numeral, and a Roman token prints as its decimal value.

If a Roman token is not a canonical numeral for a value from 1 to 3999, print
`invalid`. Decimal tokens are always valid.

Every output line ends with a newline.

## Example

Input:

```
4
XIV
1994
MCMXCIV
9
```

Output:

```
14
MCMXCIV
1994
IX
```

## Constraints

- Read only standard input and write only standard output.
- Non-canonical forms such as `IIII`, `IC`, `VX`, and `MMMM` print `invalid`.
- No arithmetic overflows.
- The output must be byte exact.
