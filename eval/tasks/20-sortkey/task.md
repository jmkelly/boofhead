# Task: sort records by three keys

Write a program that sorts records by three keys and reports the extremes.

## Input

Line 1 is a decimal count `N` between 1 and 200. The next `N` lines each hold a
record:

```
<name> <score> <time>
```

The fields are separated by one space. `name` is one to 20 printable ASCII bytes
with no space. `score` is a decimal integer from -1000 to 1000. `time` is a
decimal integer from 0 to 1000000.

## Output

Print the records in this order: `score` from largest to smallest, then `time`
from smallest to largest, then `name` in ascending byte order. Print each record
as:

```
<name> <score> <time>
```

Then print one summary line:

```
first <name> last <name> sumscore <sum>
```

`first` is the name of the first printed record and `last` is the name of the
last one. `sum` is the sum of all scores.

Every line ends with a newline.

## Example

Input:

```
4
bob 10 5
amy 20 9
carl 10 2
dan 20 1
```

Output:

```
dan 20 1
amy 20 9
carl 10 2
bob 10 5
first dan last bob sumscore 60
```

## Constraints

- Read only standard input and write only standard output.
- The input is valid; no error reporting is needed.
- No arithmetic overflows.
- The output must be byte exact.
