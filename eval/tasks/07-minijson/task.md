# Task: inspect a small JSON document

Write a program that parses one JSON document from a restricted subset and
reports what it contains.

## Input

The whole of standard input is one JSON value, optionally surrounded by
whitespace. Whitespace is space, tab, newline, or carriage return. The grammar:

```
value   = object | array | string | number | "true" | "false" | "null"
object  = "{" (member ("," member)*)? "}"
member  = string ":" value
array   = "[" (value ("," value)*)? "]"
string  = '"' printable* '"'
number  = ["-"] digit+
```

A string contains only printable ASCII bytes from 0x20 to 0x7e, and neither a
double quote nor a backslash, so there are no escapes. A number has no leading
plus, no leading zero unless it is exactly `0`, and no fraction or exponent. The
document is valid under these rules.

## Output

Print exactly one line:

```
ok objects=A arrays=B strings=C numbers=D bools=E nulls=F depth=G strbytes=H
```

- `objects`, `arrays`, `strings`, `numbers`, `bools`, `nulls` count the values
  of that kind. Object keys are not strings for this count.
- `strbytes` is the total number of bytes inside string values. Keys are not
  included.
- `depth` is the maximum number of containing arrays and objects on the path
  from the root to any value. A root scalar has depth 0, `{}` has depth 0, and
  `{"a": 1}` has depth 1.

## Example

Input:

```
{"a": 1, "b": [true, false, null]}
```

Output:

```
ok objects=1 arrays=1 strings=0 numbers=1 bools=2 nulls=1 depth=2 strbytes=0
```

## Constraints

- Read only standard input and write only standard output.
- The input is valid under this grammar; no error reporting is needed.
- The document is at most 100000 bytes and nesting is at most 200 levels.
- The output must be byte exact.
