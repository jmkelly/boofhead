# Task: merge INI sections

Write a program that reads an INI style configuration and prints it in a
canonical, merged form.

## Input

The input is ASCII text with LF line endings, at most 1000 lines. Each line is
one of:

- a comment: after leading spaces and tabs, the first byte is `;` or `#`
- a blank line: spaces and tabs only
- a section header: `[name]`, where name is zero to 64 bytes with no `]`
- a key line: `key=value`, where key is one to 64 bytes, has no `=` and is not
  empty after trimming, and value is zero to 200 bytes and may contain `=`

Spaces and tabs around a key and a value are removed. A value is everything
after the first `=`, trimmed at both ends; it may be empty, and it may contain
spaces, `#`, and `;`. Keys before the first header belong to the section named
`global`.

The same section header may appear more than once and its keys merge. A repeated
key keeps the last value. Section and key order in the input does not matter.

## Output

Print every section sorted by name in ascending byte order, and inside each
section print every key sorted by name in ascending byte order:

```
[section]
key=value
```

Then print one summary line:

```
sections <count> keys <count>
```

The counts are distinct sections and distinct key names after merging. If the
input defines no sections and no keys, print only `sections 0 keys 0`.

Every line ends with a single newline. Values are printed exactly as trimmed,
including an empty value after `=`.

## Example

Input:

```
; settings
[server]
port = 8080
name = main
[database]
host = localhost
port=5432
[server]
name = backup
```

Output:

```
[database]
host=localhost
port=5432
[server]
name=backup
port=8080
sections 2 keys 4
```

## Constraints

- Read only standard input and write only standard output.
- The input is valid under these rules; lines that are not comments, sections,
  or key lines do not occur.
- The output must be byte exact.
