# Task: CSV totals

Write a program that reads a two column CSV file, sums a column per id, and
reports the totals.

## Input

The input is a header line followed by zero or more data rows, each ending with
a newline except possibly the last. The header is exactly:

```
id,amount
```

Every data row has two fields separated by a comma.

The id field is either unquoted or quoted. An unquoted id runs from the start of
the row to the next comma and may contain spaces. A quoted id starts and ends
with a double quote, may contain commas, and writes a literal double quote as
two double quotes (`""`). A quoted id is never empty unless the quotes enclose
nothing.

The amount field is never quoted. It is a decimal integer with an optional
leading minus sign, no plus sign, and no spaces. Its absolute value is at most
1000000000. A row never has leading or trailing spaces.

The input holds at most 500 data rows. Every sum fits in a signed 64 bit
integer. Duplicate ids are allowed and their amounts are added.

## Output

For each distinct id, print:

```
<id> <total>
```

Print ids in ascending byte order, case sensitive. `total` is the sum as a
decimal integer with a minus sign when negative and no leading zero. Ids are
printed as they appeared inside the quotes, with `""` decoded to `"`, so an id
may contain spaces or commas.

After the id lines print one summary line:

```
total <grand total>
```

If there are no data rows, print only `total 0`.

Every line ends with a single newline.

## Example

Input:

```
id,amount
alpha,10
"Smith, John",100
alpha,-5
```

Output:

```
Smith, John 100
alpha 5
total 105
```

## Constraints

- Read only standard input and write only standard output.
- The input is valid CSV under these rules, so the program does not need to
  report parse errors.
- No arithmetic overflows. The output must be byte exact.
