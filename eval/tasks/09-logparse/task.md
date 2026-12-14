# Task: log summary

Write a program that summarizes a list of log lines.

## Input

Line 1 is a decimal count `N` between 0 and 1000. The next `N` lines each have
exactly three fields separated by one space:

```
<seconds> <LEVEL> <code>
```

`seconds` is a decimal integer from 0 to 1000000000 and lines are not
necessarily sorted. `LEVEL` is exactly `INFO`, `WARN`, or `ERROR`. `code` is one
to 40 bytes of ASCII letters, digits, underscore, and hyphen.

## Output

Print three level lines, in the order INFO, WARN, ERROR:

```
<LEVEL> count=<n> first=<t> last=<t>
```

`<n>` is how many lines have that level. `<t>` is the smallest or largest
`seconds` among them. When the level does not occur, print:

```
<LEVEL> count=0 first=- last=-
```

Then print:

```
total=<N> span=<S>
```

`S` is the largest `seconds` minus the smallest among all lines, or 0 when there
are no lines.

Finally print the most frequent code:

```
top=<code> <count>
```

Break ties by choosing the code that is smallest in ascending byte order. When
there are no lines, print `top=- 0`.

Every line ends with a single newline.

## Example

Input:

```
5
100 INFO start
105 WARN slow
110 ERROR crash
115 INFO retry
120 INFO done
```

Output:

```
INFO count=3 first=100 last=120
WARN count=1 first=105 last=105
ERROR count=1 first=110 last=110
total=5 span=20
top=crash 1
```

## Constraints

- Read only standard input and write only standard output.
- The input is valid; no error reporting is needed.
- No arithmetic overflows.
- The output must be byte exact.
