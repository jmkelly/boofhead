# Task: single server queue

Write a program that simulates a first come, first served queue with one server.

## Input

Line 1 is a decimal count `N` between 1 and 200. The next `N` lines each hold two
decimal integers separated by one space:

```
<arrival> <service>
```

`arrival` is between 0 and 1000000 and does not decrease from one line to the
next. `service` is between 1 and 1000.

Customers are served in input order. A customer starts when the server is free
and the customer has arrived, whichever is later, and occupies the server for
its service time.

## Output

For each customer, numbered from 1, print:

```
<id> <start> <end> <wait>
```

`wait` is `start - arrival`. Then print one summary line:

```
end <time> total_wait <sum> max_wait <max>
```

`time` is when the last customer finishes. `sum` and `max` are over all waits.

Every line ends with a newline.

## Example

Input:

```
3
0 5
2 3
10 1
```

Output:

```
1 0 5 0
2 5 8 3
3 10 11 0
end 11 total_wait 3 max_wait 3
```

## Constraints

- Read only standard input and write only standard output.
- The input is valid; no error reporting is needed.
- No arithmetic overflows.
- The output must be byte exact.
