# Task: duration text

Write a program that formats whole seconds as a duration and parses that form
back.

## Input

Line 1 is one word, either `fmt` or `parse`, followed by a newline.

Line 2 is a decimal count `N` between 1 and 200, followed by a newline. The next
`N` lines each hold one value.

For `fmt`, a value is a decimal integer from 0 to 3599999999 seconds.

For `parse`, a value is a duration in exactly this form:

```
[d"d "]<hh>:<mm>:<ss>
```

`d` is one or more decimal digits with no leading zero and names whole days. It
and the following space are present only when there is at least one day. `hh`,
`mm`, and `ss` are exactly two decimal digits each. `hh` is at most 23, `mm` and
`ss` are at most 59. The total is at most 3599999999 seconds.

## Output

For each input line print one line.

For `fmt`, print the duration in the input form of `parse`, with no leading zero
on the day count and two digits on each other field. Zero prints as
`00:00:00`.

For `parse`, print the total number of seconds as a decimal integer.

Every output line ends with a newline.

## Example

Input:

```
fmt
3
0
61
90061
```

Output:

```
00:00:00
00:01:01
1d 01:01:01
```

## Constraints

- Read only standard input and write only standard output.
- The input is valid for the chosen mode; no error reporting is needed.
- No arithmetic overflows.
- The output must be byte exact.
