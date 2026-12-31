# Boofhead Language Specification

Version 0.2.0
Status: normative. `boofhead-c`, the compiler written in Boofhead, is the only compiler
Editor: James

This document is the single source of truth for Boofhead. Where this document and any
other artifact disagree, this document wins. Where this document is silent, the
behaviour is unspecified and must be rejected by the conformance corpus rather than
invented by an implementation.

Keywords MUST, MUST NOT, SHOULD, MAY follow RFC 2119.

---

## 1. What Boofhead is

Boofhead is a statically typed, garbage-free systems language with no observable
thread whose
primary author is a language model and whose primary reader is another language model
or a compiler.

Boofhead is built on one claim. Most of the complexity in a systems language exists to
serve a human writer reading their own code across time. A language model does not
read code that way. It regenerates code. What a language model needs instead is a
compiler whose answer is cheap, complete, and identical every time it is asked.

The language therefore keeps these promises, and only these.

1. Every program that passes the checker is memory safe. There is no undefined
   behaviour and no escape hatch.
2. There is no garbage collector. Memory is owned by values and freed by scope.
3. Every error is reported before the program runs, with a stable code and a byte
   span.
4. The same source, the same flags, and the same compiler version produce the same
   diagnostics, the same binary, and the same program output.
5. The semantics fit in one sitting. A complete language summary is Section 4 through
   Section 11 of this document.

### 1.1 Explicit non-goals

Boofhead does not have, and by policy never has, the following. Section 16.3 gives the
rejection list with reasons.

Generics, traits, interfaces, inheritance, operator overloading, macros, compile time
evaluation, closures, exceptions, destructors, `unsafe`, null, implicit conversions,
type inference, thread handles, async, a package manager, build scripts, and FFI.

### 1.2 Who this is for

The consumer is an agent that writes code and then pays a tool call per compile. That
makes compile latency part of the language's API. It also makes diagnostic stability
part of the API, because an agent's repair loop depends on identical input producing
identical output.

A human can read Boofhead. A human will not enjoy writing it by hand. That trade is
taken deliberately.

---

## 2. Source text

A program is one or more files with the extension `.bh`. Files are UTF-8 with no byte
order mark. A file is rejected if it is not valid UTF-8 (`E0004`).

### 2.1 Characters and lines

Source may use any UTF-8 code point inside string literals and comments. Outside
those, only ASCII characters are permitted. This removes Unicode identifier
normalisation, bidi, and homoglyph ambiguity from the lexer.

Line endings are `\n`. A `\r` before `\n` is accepted and ignored. A lone `\r` is
rejected.

### 2.2 Comments

Only `//` comments exist. A `//` runs to the end of the line. There are no block
comments and no doc comments. Documentation lives in a `.md` file beside the module.

### 2.3 Identifiers and case

An identifier is `[A-Za-z_][A-Za-z0-9_]*`.

Case carries meaning and is checked.

- Lowercase first letter: binding, parameter, function, module, constant, field.
- Uppercase first letter: type, enum variant, builtin constructor.

`let Point: i64 = 1;` is an error (`E0208`), not a style warning.

This makes name resolution syntactic. `Foo(...)` is always a variant construction and
`foo(...)` is always a function call. There is no name space where both are legal.

### 2.4 Keywords

All keywords are reserved and cannot be identifiers.

```
and    as     break  call   const  cont   else   enum   false
fn     for    if     in     let    match  mut    not    or
provider pure  region ret    set    struct true   use    view   while
```

A second list of words is reserved but rejected with a specific message rather than
treated as identifiers. The list is in Section 16.3.

### 2.5 Literals

- Integer `42`, `1_000`, `0x2a`, `0o52`, `0b101010`. Underscores are permitted between
  digits only. A literal has no intrinsic type. Its type comes from the expected type
  at that position, or from an `as` cast. If no expected type exists the program is
  rejected (`E0101`).
- Float `1.5`, `1.0e9`, `2.5e-3`. A float literal requires a float expected type, which
  a cast to a non-float supplies as `f64`.
- String `"text"` is a `str`. Escapes are exactly `\\ \" \n \r \t \0 \xHH \u{...}`.
  Any other escape is `E0007`. `\xHH` is a single byte and MUST be less than `0x80`
  (use `\u{...}` for other code points).
- Byte `b'A'` is a `u8` equal to the ASCII code of the character. The character MUST
  be in `0x00` to `0x7f`, otherwise `E0005`.
- Boolean `true`, `false`.
- Unit `()`.

There is no character type. `b'A'` yields a byte.

---

## 3. Grammar

The grammar is LL(1) once the name based productions are factored, which a parser does
by looking at the token after a name. A name followed by `(` is a call, by `{` is a
struct literal, by `[` is an index or a builtin type, and by anything else is a plain
name. Three points need one further token, and none needs backtracking.

1. `for x in e .. f` versus `for x in place`. Distinguished by the token after the
   first expression.
2. `(` begins either the unit value or a parenthesised expression.
3. A leading `-` is unary minus, never part of a literal.

An implementation MUST reject input that the grammar does not derive. An implementation
MUST NOT accept extensions. A module-qualified call may name a function that is also a
keyword, which is how `map.set` is written. A call argument may carry a `mut` or `view`
marker (Section 5.5). The machine readable copy of this grammar is `grammar/boofhead.ebnf`.

```ebnf
program     = item* EOF .
item        = use_item | const_item | struct_item | enum_item | fn_item .
use_item    = "use" mod_path ";" .
mod_path    = IDENT ( "." IDENT )* .
const_item  = "const" IDENT ":" type "=" expr ";" .
struct_item = "struct" IDENT "{" field_list "}" .
field_list  = ( field "," )* .
field       = IDENT ":" type .
enum_item   = "enum" IDENT "{" variant_list "}" .
variant_list= ( variant "," )* .
variant     = IDENT | IDENT "(" type_list ")" .
type_list   = ( type "," )* .
fn_item     = "fn" IDENT "(" param_list ")" "->" type ( "pure" | "provider" )? block .
param_list  = ( param "," )* .
param       = IDENT ":" mode? type .
mode        = "view" | "mut" .
type        = "[" type ";" const_int "]" 
            | "[" "]" type
            | "fn" "(" fn_param_list ")" "->" type 
            | IDENT 
            | IDENT "[" type_list "]" .
fn_param_list = ( fn_param "," )* .
fn_param    = mode? type .
const_int   = INT | IDENT .

block       = "{" stmt* "}" .
stmt        = let_stmt | set_stmt | if_stmt | while_stmt | for_stmt 
            | match_stmt | ret_stmt | break_stmt | cont_stmt | call_stmt 
            | region_stmt .
let_stmt    = "let" IDENT ":" type "=" expr ";" .
set_stmt    = "set" place "=" expr ";" .
place       = IDENT ( "." IDENT | "[" expr "]" )* .
if_stmt     = "if" expr block ( "else" ( block | if_stmt ) )? .
while_stmt  = "while" expr block .
for_stmt    = "for" IDENT "in" for_src block .
for_src     = expr ".." expr | place .
match_stmt  = "match" expr "{" arm_list "}" .
arm_list    = ( arm "," )* .
arm         = pattern "=>" block .
ret_stmt    = "ret" expr ";" .
break_stmt  = "break" ";" .
cont_stmt   = "cont" ";" .
call_stmt   = "call" call_expr ";" .
region_stmt = "region" block .

expr        = or_expr .
or_expr     = and_expr ( "or" and_expr )* .
and_expr    = not_expr ( "and" not_expr )* .
not_expr    = "not"* cmp_expr .
cmp_expr    = bitor_expr ( cmp_op bitor_expr )? .
cmp_op      = "==" | "!=" | "<" | "<=" | ">" | ">=" .
bitor_expr  = bitxor_expr ( "|" bitxor_expr )* .
bitxor_expr = bitand_expr ( "^" bitand_expr )* .
bitand_expr = shift_expr ( "&" shift_expr )* .
shift_expr  = add_expr ( ( "<<" | ">>" ) add_expr )* .
add_expr    = mul_expr ( add_op mul_expr )* .
add_op      = "+" | "-" | "+%" | "-%" .
mul_expr    = cast_expr ( mul_op cast_expr )* .
mul_op      = "*" | "/" | "%" | "*%" .
cast_expr   = unary_expr ( "as" type )* .
unary_expr  = ( "-" | "~" )* postfix_expr .
postfix_expr= primary ( "." IDENT | "[" expr "]" )* .
primary     = INT | FLOAT | STR | BYTE | "true" | "false" | "()" 
            | "(" expr ")" 
            | call_expr | struct_lit | variant_lit | array_lit 
            | UIDENT | IDENT .
call_expr   = IDENT "." ( IDENT | "set" ) "(" arg_list ")"
            | IDENT "(" arg_list ")" .
arg_list    = ( arg "," )* .
arg         = mode? expr .
expr_list   = ( expr "," )* .
struct_lit  = UIDENT "{" field_init_list "}" .
field_init_list = ( ( IDENT ":" )? expr "," )* .
variant_lit = UIDENT "(" expr_list ")" .
array_lit   = "[" ( expr_list | expr ";" expr ) "]" .

pattern     = "_" | INT | STR | "true" | "false" 
            | IDENT 
            | UIDENT 
            | UIDENT "(" pattern_list ")" .
pattern_list= ( pattern "," )* .
```

### 3.1 Consequences of the grammar

Every statement begins with a keyword. A statement is a keyword plus a form, and there
is no other production at statement position. There is no expression statement, so a
call whose value is discarded is written `call f();` and a call whose value is used
appears inside an expression.

Every block is a statement list. A block has no value. There is no ternary, no
if-expression, no match-expression, and no tail expression. See Section 7.6 for why.

A comma separated list uses commas as separators. A comma before the closing
delimiter is permitted and ignored. The canonical form omits it, `boofhead fmt` removes
it, and `boofhead check --format` reports a file that keeps it. Zero elements are legal
(`[]i64`, `()`, `struct S { }`). The parser accepts both spellings so that a generated
trailing comma is never a syntax error. There is exactly one canonical shape, and it is
the one a model already produces.

There are no semicolon inference rules. Semicolons are mandatory.

A struct literal may not appear directly as the condition of `if` or `while`. It MUST
be parenthesised there (`E0006`). This is one line of syntax bought for an
unambiguous parser.

---

## 4. Types

### 4.1 Scalar types

```
i8 i16 i32 i64   signed, two's complement
u8 u16 u32 u64   unsigned
f32 f64          IEEE-754 binary32, binary64
bool             true, false
unit             ()
```

There is no `i128`, `u128`, `isize`, `usize`, or `char`.

### 4.2 Composite types

```
[T; N]        array of N values, N a constant integer expression
[]T           run of T, parameter position only (Section 5.5)
struct S      nominal product
enum E        nominal sum with explicit, ordered variants
fn(A, B) -> R function pointer, no captured state, no purity marker
```

### 4.3 Builtin container types

These eight are known to the compiler. They are not user definable and they are the
only parameterised types in the language.

```
Vec[T]      growable run, owned heap storage
Buf         growable bytes, owned heap storage
str         immutable bytes plus length
Opt[T]      None or Some(T)
Res[T, E]   Ok(T) or Err(E)
Map[K, V]   ordered key to value
Frozen[T]   immutable handle to a frozen container, made by mem.freeze
Task[T]     task handle, made by task.spawn
```

There is no single object heap allocation and no `Box`. Indirection is a container
holding the value, and the container is indexed. Recursive data is written as a
`Vec[Node]` plus integer indices, which is the representation that performs well and
the one this language is shaped around (Section 10.7).

`Opt` and `Res` are ordinary enums with fixed variants. Their constructors are `None`,
`Some(x)`, `Ok(x)`, `Err(x)` in expression position and the same names in patterns.

A constructor requires an expected type. `let x: Opt[i64] = Some(1);` is legal.
`let v: Vec[Opt[i64]] = vec.init(); call vec.push(mut v, Some(1));` is legal because the
parameter type supplies the expectation. A bare `Some(1)` with no expected type is
`E0101`. There is no inference beyond this.

### 4.4 Copy-shaped types

A type is copy-shaped when its value can be duplicated bit for bit without violating
ownership. The definition is recursive and total.

- Scalars are copy-shaped.
- `fn(...)` is copy-shaped.
- `str` is copy-shaped. It points only at immutable memory.
- `Frozen[T]` is copy-shaped. It points only at memory `mem.freeze` consumed.
- `Task[T]` is affine and counts as pointer carrying for depth, like `File`. The handle
  is consumed by `task.join` or `task.join_all`; a second join is `E0410`.
- `[T; N]` is copy-shaped when `T` is.
- A struct is copy-shaped when every field is.
- An enum is copy-shaped when every variant payload is.
- `Vec`, `Buf`, `Map`, `Opt[affine]`, and `Res[affine, E]` are affine.

Binding or passing a copy-shaped value copies it. Binding or passing an affine value
moves it.

### 4.5 No other types

There are no type aliases, no generic parameters on user items, no subtyping, no
implicit coercions, and no type inference. A `let` MUST carry a type annotation. A
function parameter and return type MUST be annotated. The only place a type is derived
is the type of an expression, which is computed bottom up.

### 4.6 Layout

Layout is specified, not chosen by the compiler. `size(a)` is the size of a value and `align(a)` its alignment. Scalars use their width and alignment. `bool` is one byte with valid values `0` and `1`; `unit` occupies one byte in layout.

A struct places its fields in canonical order: nonincreasing alignment, ties by declaration order. Each field starts at the next multiple of its own alignment. The struct's alignment is the maximum field alignment. Its size is the offset after the last field rounded up to that alignment.

An array is its element repeated with no padding between elements.

An enum is a `u32` tag followed by the payload area, aligned to the maximum payload alignment. The tag value of a variant is its zero-based declaration index, and variant payload fields keep declaration order. The payload area is sized for the largest variant. `Opt[T]` and `Res[T, E]` follow the same rule, with `None` as tag 0 and `Some` as tag 1, and `Ok` as tag 0 and `Err` as tag 1, except for the two permitted niches.

The permitted niche encodings are exhaustive: `Opt[bool]` is one byte, align one, with `None` as value `2`, `Some(false)` as `0`, and `Some(true)` as `1`; `Opt[str]` is the 16-byte `str` with align eight, with `None` as a null `data` pointer and `Some(s)` as `str` `s`, whose valid `data` pointer is never null. No other type uses a niche and no other packing exists, so `size` and `align` are computable from the declaration alone.

`Vec`, `Buf`, `str`, and `Map` have a specified header size in Section 10.1. Their headers are the value; `Vec`, `Buf`, and `Map` own storage outside the region arena.

---

## 5. Memory model

This section is the whole safety argument. Every other section is syntax or library.

### 5.1 Ownership

Every value is owned by exactly one binding, or by one container slot, or is a
temporary within a statement. Ownership of an affine value transfers on move. A move
leaves the source binding *moved*, and using a moved binding is an error (`E0410`).

There is no pointer type at the source level. `Vec`, `Buf`, `str`, and `Map` are the
only types that refer to other memory; containers own their storage, `str` does not.

### 5.2 No holes

A value is never partially moved. Moving a field out of a struct or an element out of a
container is an error (`E0411`). Two operations exist to move something out of a slot
while leaving the slot valid.

- `vec.take(mut v, i) -> Opt[T]` removes element `i` by swapping in the last element
  and shrinking.
- `mem.swap(mut a, mut b)` exchanges two places of the same type.

The invariant this buys is worth its cost. There are no drop flags, no partially
initialised values, no "use of moved value in a branch that did not run" cascade, and
no case where a container holds a hole. An affine field cannot be lifted out by name; the fix is a swap, which is one line.

### 5.3 Regions

Region memory is allocated by a bump allocator with a list of open resources. A
region is created by a `region` block and destroyed when that block exits.

- Without an enclosing `region` block, the region is the one belonging to the current
  call, which lives as long as the caller's innermost region.
- Every region allocation during a call, including allocations by nested calls, goes to
  the innermost region active at that point.
- Leaving a `region` block frees all its memory at once and closes, in reverse order,
  every resource opened in it.

`Vec`, `Buf`, and `Map` own their storage outside the bump allocator. Growth and
`shrink` release the old run, and consuming `release` operations return storage at once.
A backing run is linked to its current region, so region exit returns any storage still
owned. `str` points only at region memory. There is no destructor or automatic ordinary
scope release; use `vec.release`, `buf.release`, or `map.release` to reclaim early.

The three allocation patterns are:

1. Per-iteration region. `while c { region { ... } }` bounds memory at one iteration.
2. Retained container. A `Vec` or `Map` declared outside the loop, reused with
   `vec.clear` and `map.clear`, which keep capacity. Growing or shrinking it inside a deeper
   `region` is rejected (`E0302`), because its elements can carry pointers from the
   current depth and one symbolic depth is cheaper than per-element comparison.
3. Program region. One long lived arena for data that lives for the whole run.

### 5.4 Depth and escape

A value's depth is the depth of the memory its pointers reach, not the depth of the
binding that holds it. A scalar has no pointers, so its depth is 0 and it can be stored
anywhere. A `str` over a literal has depth 0. A `str` copied out of a `Buf` inside a
region block has that block's depth. A `Vec` has the depth of its allocation site plus
the maximum depth of the values it holds.

Depth 0 is program memory, meaning literals and `const` values. Entering a `region`
block increases the depth by one for that block. A function body is checked at a single
symbolic depth `d`, and every call returns a value at depth at most `d`. This is sound
because a callee can allocate only in its own innermost region, which is the region it
was called in, and its own escape check forbids returning anything deeper.

The rule is one comparison. A value of depth `k` may be stored into, passed to, or
returned as a destination of depth `j` when `k <= j`. Otherwise the program is
rejected with `E0301` (escape) or `E0302` (deep value into shallow place).

Depths join with `max` at `if`/`else`, `match`, and loop back edges. A binding's depth
is the depth of the memory it may hold, and its contents are tracked transitively, so
`vec.push(mut v, x)` requires the depth of `x` to be at most the depth of `v`.

There are no lifetime annotations, no region names, and no inference. The checker
carries one integer per binding.

### 5.5 Views

A parameter may be prefixed with a mode.

- `mut T` gives exclusive access for the duration of the call.
- `view T` gives read-only access for the duration of the call.
- `[]T` is the read-only run type. It plays the role of `view` for contiguous data and
  is written without the keyword. `[]T` is not storable.

At a call, an argument bound to a `mut` parameter MUST carry the `mut` marker, as in
`call vec.push(mut v, x);`. The marker is part of the call syntax and is what makes a
mutation visible in the caller. An argument bound to `view` or `[]T` is written without
a marker and converts implicitly from a place. A `mut` or `view` marker on an argument
whose parameter is not that mode is `E0101`.

A view CANNOT be stored. Specifically, a `let` whose type is `view T`, `mut T`, or
`[]T` is rejected (`E0312`), and a view cannot be returned by a function. A view
therefore lives for exactly one statement, which is why no lifetime analysis exists.

Places convert implicitly where a view is expected. A place is a name, a field access,
an index, or a chain of those. Given `let v: Vec[Point]`, all of these are legal when
the callee takes `view Point`, `[]Point`, or `Point` where `Point` is copy-shaped:

```
call f(v);            // []Point
call f(v[i]);         // view Point
call f(v[i].name);    // str, copy
```

An affine element cannot be copied out. `let p: Point = v[i];` is `E0412` when `Point`
is affine. Take a view, or use `vec.take`.

A function-pointer type MAY give a parameter type a mode, as in `fn(view T) -> U` or
`fn(mut T) -> U`. An indirect call through it applies the same call-scoped borrow rules
as a direct call: a `mut` parameter needs a mutable place and the `mut` argument marker,
a `view` parameter takes a place without a marker, and one call cannot combine a `mut`
argument with a view of the same root (`E0401`, `E0402`, `E0101`). The borrow ends with
that call, and a view is still never storable or returnable.

### 5.6 Exclusivity

Aliasing hazards are local to one statement, so the rules are local to one call.

- A statement MUST NOT contain two `mut` arguments whose access root is the same
  binding (`E0401`). The access root is the leftmost identifier of a place.
- A call MUST NOT combine a `mut` argument with an argument that converts the same
  root to a view (`E0402`). Reads that copy out are not views and are unrestricted,
  which is why `set v[i] = v[j];` is legal.

Evaluation order is left to right, always (Section 6.1). Combined with the two rules
above, no `mut` reference can be live at the same time as another reference to the
same root.

### 5.7 Why this is safe

Each hazard has exactly one mechanism that removes it.

| Hazard | Mechanism |
| --- | --- |
| Dangling pointer | Region memory outlives every value that can reach it (5.4) |
| Double free | Release consumes the header once; moves reject a second use (`E0410`) |
| Use after move | Move state per binding, joined at control flow (5.1) |
| Null dereference | No null exists |
| Uninitialised read | Every binding requires an initialiser |
| Out of bounds | Checked index, trap, elided only when proven (11) |
| Data race | No mutable location is reachable from two live workers; kernels are `pure` and results carry no pointer (9.1, 10.2) |
| Aliased mutation | Statement scoped `mut`, one root per statement (5.6) |
| Stale view of mutable bytes | `str` points only at immutable memory, and bytes are copied out of a `Buf` (10.3) |
| Undefined behaviour | No `unsafe`, no pointer arithmetic, every trap specified (11) |
| Stack overflow | Defined trap (11) |

There is no unsafe block. There is no FFI in version 1. Therefore every Boofhead program
is memory safe, and this is not an aspiration but a consequence of the absence of a
primitive that could break it.

---

## 6. Expressions

### 6.1 Order

All expressions evaluate left to right, including arguments, operands, index
expressions, and the subject of an assignment. Optimisation MUST NOT reorder an
observable effect across another.

### 6.2 Arithmetic

`+ - * / %` apply to integers and, except `%`, to floats. Integer `+ - *` trap on
overflow (`T0002`). Integer `/` and `%` trap on a zero divisor and on
`min_value / -1` (`T0003`). Float division follows IEEE-754 and does not trap.

`+% -% *%` are wrapping integer arithmetic and never trap. An integer expression
whose operands are all literals or `const` values is evaluated at check time, and the
program is rejected (`E0108`) if it would trap. Code generation is unchanged.

`~` is bitwise not on integers. `<<` and `>>` shift; a shift amount greater than or
equal to the bit width traps (`T0006`). `>>` on a signed value is arithmetic.
`~`, `&`, `|`, `^`, `<<`, `>>` are not defined on `f32`/`f64`.

Unary `-` on an unsigned value is an error.

### 6.3 Comparison

`== != < <= > >=` are defined on scalars only. Structs, arrays, enums, `Vec`, `Map`,
and `str` have no comparison operators. Use the library functions (`str.eq`,
`str.cmp`). There is no operator overloading, so this list is closed.

`<` on `bool` is an error. Float comparisons follow IEEE-754, including that `NaN` is
unequal to everything.

A comparison is non-associative. `a < b < c` is a parse error (`E0001`), not a chain.

### 6.4 Logical operators

`and`, `or`, `not`. They are not interchangeable with `&`, `|`, `~`. `and` and `or`
short circuit and take `bool` operands.

### 6.5 Casts

`e as T` is defined only between numeric scalar types and `bool` to and from `u8`.

- integer to integer truncates to the target width, then reinterprets.
- integer to float rounds to nearest, ties to even.
- float to integer truncates toward zero and traps if the value is outside the target
  range or is `NaN` (`T0007`).
- `bool as u8` yields 0 or 1. `u8 as bool` yields false for 0 and true otherwise.

Any other cast is `E0103`. There are no implicit numeric conversions anywhere, so
`i32 + i64` is `E0102`.

### 6.6 Places

A place is `name`, `name.field`, `name[i]`, or a chain. A place used as a value copies
when copy-shaped and is an error when affine (`E0412`), except in the positions that
want a view (Section 5.5).

Indexing requires a `u64` index and an array, `Vec`, `[]T`, `str`, `Buf`, or
`Frozen[T]`. The result of indexing `str` or `[]u8` is a `u8` copy. Indexing a
`Frozen[T]` reads one element of the frozen container after a bounds check, and the
result is a copy, not a place: it is not an assignment target, not a `mut` argument,
and not a destination of `mem.fill` or `mem.copy`.

### 6.7 Constructors

```
let p: Point = Point { x: 1, y: 2, };
let s: Shape = Circle(4);
let o: Opt[i64] = None;
let a: [i64; 3] = [1, 2, 3,];
let z: [u8; 64] = [0; 64,];
```

Zero field struct literals are `S { }`. The struct shorthand `Point { x, y }` exists
and means `Point { x: x, y: y }`. Array repeat requires a copy-shaped value.

### 6.8 Function values

A function name used without a call is a `fn(...) -> T` value: `let cmp: fn(i64, i64)
-> i32 = cmp_i64;`. There are no closures. Captured state is passed as an explicit
parameter or stored in a struct.

A call written `a.b(args)` is a module-qualified call when `a` does not resolve to a
local binding or parameter in scope. When `a` resolves to a local binding or parameter,
it is a callable field access: `b` MUST name a function-pointer field of the struct type
of `a`, and the call follows the indirect-call rules, including parameter modes,
argument markers, exclusivity, view escape, and `pure` restrictions. A local binding
shadows a module of the same name in call position, and a failed field lookup never
falls back to a module call.

---

## 7. Statements

A statement is one of the eleven forms. Every one ends with `;` except the block forms
(`if`, `while`, `for`, `match`, `region`).

```
let
set
if / else
while
for
match
ret
break
cont
call
region
```

### 7.1 let, set

`let name: T = expr;` declares a binding in the current block. Redeclaration in the
same block is `E0207`. A binding is mutable for its whole scope; there is no `mut`
marker on bindings, because no reference to a binding can outlive a statement and
therefore no aliasing can be created.

`set place = expr;` assigns. The root place must be a live local or a `mut` parameter
(`E0311`). The expression is evaluated first, then the index expressions, then the
store. Assigning a place that holds an affine value discards the old value without
freeing it, which returns that memory to the region at region exit.

`set` does not return a value and is not an expression.

### 7.2 Control flow

```
if cond { ... } else { ... }
if cond { ... } else if cond2 { ... } else { ... }
while cond { ... }
for i in 0..n { ... }
for x in v { ... }
```

`break` exits the innermost loop. `cont` continues it. There are no labels and no
`loop` keyword.

`for x in place` iterates a `[T; N]`, `Vec[T]`, or `[]T` by copying one element per
iteration, and requires a copy-shaped `T` (`E0412`). For affine elements, write the
index loop.

```
for i in 0..v.len { call f(v[i]); }
```

The loop variable is `u64` for ranges and `T` for elements. The range is exclusive of
its upper bound and traps nothing; `a..b` with `a > b` iterates zero times.

### 7.3 ret

`ret expr;` returns from the enclosing function. Every function returns a value, so
`-> unit` functions write `ret ();`.

### 7.4 call

`call f(a, b);` evaluates the call and discards its value. A `Res` or `Opt` result is
`E0109`; bind it, match it, or bind it to a `_` name. Any other value may be discarded,
and the formatter does not introduce a binding for it.

### 7.5 region

`region { ... }` opens a scope with its own allocator and resource list. Values allocated
in the block cannot escape it (`E0301`). Resources opened in the block are closed when it
exits, in reverse order, even when the block exits through `ret` or `break`.

### 7.6 No block values

Blocks have no value, so `let x: T = if c { 1 } else { 2 };` is not a program in this
language. The forms are:

```
let x: i64 = 0;
if c { set x = 1; } else { set x = 2; }
```

or a helper function that returns the value. This removes block typing, tail expression
rules, never-type coercion, and the distinction between statement and expression
position from the checker. What it costs is one `let` and one `set`, which is cheap to
generate and trivial to read.

---

## 8. Patterns

```
_
42
"text"
true
false
name          // binding, lowercase, always matches, moves or copies the subject
Variant       // payload free variant, uppercase
Variant(a, b)
```

There are no range patterns, no struct patterns, no tuple patterns, no guards, and no
or-patterns. Nested payload patterns are allowed to any depth.

The subject of `match` MUST be an enum, `Opt`, `Res`, `bool`, or an integer scalar.
`str`, floats, structs, and containers are not matchable (`E0503`).

A `match` on an enum, `Opt`, `Res`, or `bool` MUST cover every variant or supply `_`
(`E0501`). A `match` on an integer MUST supply `_`, because integers are not
exhaustively matchable. A pattern that can never be reached is `E0502`. `_` must be
last.

Arms are blocks and consecutive arms are separated by a comma.

```
match shape {
  Circle(r) => { set area = 3 * r * r; },
  Rect(w, h) => { set area = w * h; },
}
```

`match` consumes an affine subject. Binding a payload moves it into the binding.

---

## 9. Declarations

### 9.1 Functions

```
fn name(a: T, b: mut U, c: []V) -> R { ... }
```

A function name is lowercase. The return type is mandatory. Parameter modes are
mandatory where needed and are the only mode syntax in the language. Functions are top
level only. There are no nested functions and no function values with captured state.

Recursion is allowed at any depth within and across modules. Mutual recursion inside a
module is fine. Import cycles between modules are not (Section 9.3).

The check for `pure` is local. A function MAY be declared `pure` after its return type.
Inside such a body a direct call is legal only when the callee is `pure` or is a
builtin on the list in Section 10.2, and any other function is `E0604`. Calling through
a function value is `E0605`. The callee's declaration settles recursion, so a `pure`
function may call itself and no fixpoint is needed. A `pure` function that is never
called is still checked.

A function MAY instead be declared `provider` after its return type. A `provider`
function is a trusted adapter boundary. A direct call to a builtin in `io`, `os`,
`time`, `rand`, `par`, or `task` is legal only inside `main` or a `provider` body
(`E0210`). A `provider` function name may be called or used as a function value only
from `main` or another `provider` body (`E0211`). Root `main` is the composition root
and may use host effects directly; ordinary functions reach capabilities only through
injected values such as parameters or struct fields. No function body, including
`main`, may call the root `main` or use it as a function value (`E0212`). `provider`
on root `main` is accepted and redundant, because `main` already has the provider
rights. `provider` and `pure` are alternative suffixes; a declaration has at most one.
These checks are always active.

### 9.2 Structs and enums

```
struct Point {
  x: i64,
  y: i64,
}

enum Shape {
  Circle(i64),
  Rect(i64, i64),
  Empty,
}
```

Structs are nominal. There are no inheritance, no embedded structs, no defaults, and no
private fields. Enums are nominal and their tag values are their declaration order,
which makes them stable across recompilation and safe to store.

### 9.3 Modules

One file is one module. The module's name is the file stem. `use a.b;` makes module
`a/b.bh` available, resolved from the directory of the root file.

- A call is qualified by the module's leaf name. `use a.b;` makes `b.f(x)` the call
  form. There are no selective imports, no aliases, and no glob imports, and a full
  path is never valid in a call.
- A module's leaf name MUST be unique across the program (`E0204`). Two files named
  `vec.bh` in different directories cannot both be reachable.
- An unused `use` is an error (`E0205`).
- Import cycles are an error (`E0206`). Modules form a DAG, which is what allows the
  compiler to type check files in parallel.
- Using a module without importing it is `E0203`.
- A type name MUST be unique across the whole program. Types are never qualified in
type position, so `ParseErr` names exactly one type everywhere (`E0204`).

These rules exist so that a name always resolves to exactly one definition without
searching, and so that no file needs another file's bodies to check.

### 9.4 Constants

`const N: u64 = 64;` is a program-memory value of a scalar or `str` type. It may be
used as an array length or a literal position. Constant expressions are literals and
references to other constants. There is no constant folding of function calls.

### 9.5 Program entry

The root file passed to the compiler MUST define `fn main() -> i32`. The return value
is the process exit code. There is exactly one `main` in a program. Arguments come
from `os.args()`.

---

## 10. Builtin types and library surface

Version 1 has fifteen builtin modules and no external dependencies. There is no package
manager.

### 10.1 Representations

```
Vec[T]   { data: *T, len: u64, cap: u64 }     24 bytes
Buf      { data: *u8, len: u64, cap: u64 }    24 bytes
str      { data: *u8, len: u64 }              16 bytes
Map      { root: *Node, len: u64 }             16 bytes
[]T      { data: *T, len: u64 }               16 bytes, parameter position only
```

Read-only intrinsic fields: `v.len` and `v.cap` on `Vec` and `Buf`, `v.len` on `[]T`,
`s.len` on `str`, `m.len` on `Map`. Assigning them is `E0311`. They are the only
intrinsic fields, and they exist so that indexing loops do not need a call.

### 10.2 Modules

Signatures use `T`-free monomorphic forms. A builtin whose type depends on its
arguments is resolved from the expected type or the argument types, and never from
inference across statements.

```
vec   init, with_cap, push, pop, clear, insert, remove, take, copy, reserve, shrink, release
map   init, get, set, del, has, clear, keys, shrink, release
buf   init, push, push_str, push_u64, push_i64, push_f64, clear, str, shrink, release, take_str
str   eq, cmp, sub, from_bytes, find, scan, trim, lines, split, parse_i64,
      parse_u64, parse_f64, hash, utf8_valid
byte  is_digit, is_alpha, is_alnum, is_space, is_upper, is_lower, to_lower,
      to_upper, hex_value
io    print, eprint, open, close, read_all, read_str, read_deadline, read_chunk, write_all, stdin_bytes, tcp_listen, tcp_accept, gzip
os    args, env, exit, trap, spawn, listdir, lstat, mkdir, makedirs, remove, rename, rmdir
time  mono, wall
rand  pcg32, next
sort  by, u64, i64, str
math  abs, min, max, sqrt, floor, ceil, trunc, fmod, sin, cos, tan, ln, exp
mem   swap, copy, fill, eq_bytes, freeze
par   map, update, chunks
task  spawn, join, join_all
test  assert, eq_i64, eq_u64, eq_str, eq_bytes, fail
```

The three `par` calls run a `pure` kernel over a fixed partition of a range. Each one
takes a per-call context, which is passed back to the kernel as its first argument,
and the kernel argument is the last.

```
par.map(ctx, src, grain, k)       -> Vec[U]   k: fn(C, u64, T) -> U
par.update(ctx, mut v, grain, k)  -> unit     k: fn(C, u64, T) -> T
par.chunks(ctx, lo, hi, grain, k) -> Vec[U]   k: fn(C, u64, u64) -> U
```

`C`, `T`, and `U` come from the kernel's own declared type, so no annotation is needed
for the result. The language has no `pure` marker on a function-pointer type, so the
rule is local to the call site: `k` MUST be a direct reference to a function declared
`pure` whose parameters are copies, or the call is `E0604`. A kernel held in a variable
is `E0604`, a kernel whose result is affine is `E0412`, and a kernel whose result
carries a pointer is `E0607`. A `pure` body cannot call `par`, so a kernel can never
start or nest one.

The work partition is fixed by the source. Chunk `j` is the range
`[lo + j*grain, min(lo + (j+1)*grain, hi))`, and the count is `ceil((hi - lo) / grain)`
from source values on the calling thread before any worker starts. Chunk `j` writes result slot `j` and nothing else, or for
`par.update` only its own element range, so two kernels never share a slot or an
element. Results are in chunk order whatever order they finish in, and the join is a
barrier before the vector is returned. `grain` zero is a division trap at the call
site. A trap in any chunk records that chunk's line, the run finishes every chunk, and
the lowest recorded chunk index is reported with its line and exit status 101, so a
failing program fails identically at every worker count. Traps inside a chunk report
their message line without a frame chain, because only the calling thread's chain
describes the program.

The three task calls move work across a task boundary. `task.spawn(f, arg)` starts
`f(arg)` on another task and returns `Task[U]`, where `f: fn(A) -> U` and `A` is
copy-shaped (otherwise `E0412`). `task.join(t)` consumes the handle and yields `U`.
`task.join_all(ts)` consumes `Vec[Task[U]]`, joins the handles in index order, and returns
`Vec[U]` in the same order. A depth-0 handle MUST be joined or moved onward; abandoning it is `E0412`, and a handle inside a `region` is joined when the region exits.

`io.read_deadline(f, deadline) -> Res[Buf, IoErr]` reads like `io.read_all` with an absolute `CLOCK_MONOTONIC` deadline in `time.mono()` nanoseconds; if EOF has not arrived when the deadline passes it returns `Err(IoErr { kind: 110 })`, the `Timeout` kind, otherwise any failure carries the errno value or 1 for an unsupported operation. `io.read_str(f) -> Res[str, IoErr]` reads a whole file into a `str` by adopting the read buffer without copying it. chunk(f, mut b, cap) -> Res[u64, IoErr]` clears `b`, reads at most `cap` bytes into it, returns the count (`0` at EOF), and reuses its capacity. `io.tcp_listen(port) -> Res[File, IoErr]` returns `Err(IoErr { kind: 22 })` when `port > 65535`, allows `0` for an OS-chosen ephemeral IPv4 port, and listens on loopback `127.0.0.1`; `io.tcp_accept(listener) -> Res[File, IoErr]` accepts one connection, and platforms without sockets return `1`.

A builtin module is imported like any other: `use sort;`.

The builtin modules `buf`, `byte`, `map`, `math`, `mem`, `sort`, `str`, `test`, and
`vec` are pure, because nothing in them reads or writes outside the program's own
memory. `io`, `os`, `par`, `task`, `time`, and `rand` are not. Section 9.1 measures a
`pure` body against this list.

A builtin function may accept more than one scalar type, selected by the exact type of
its arguments. This is the only overloading in the language, it exists only for
builtins, and it never converts. `io.print` is the only form that accepts a variable
number of arguments.

The library also reserves these type names, so a program cannot shadow them: `File`, `OpenMode`, `IoErr`, `OsErr`, `ParseErr`, `Rng`, `Stat`, `DirEnt`, and `DirStat`.
`os.lstat(path) -> Res[Stat, OsErr]` returns entry metadata without following symlinks; `Stat` has `is_file` and `is_dir` (bool) and `blocks`, `size`, `dev`, `ino`, `nlink` (u64), with `blocks` in 512-byte units. `os.mkdir(path)`, `os.makedirs(path)`, `os.remove(path)`, `os.rename(from, to)`, and `os.rmdir(path)` mutate the filesystem and return `Res[unit, OsErr]` carrying the errno in `e.kind` on failure.
`os.listdir(path) -> Res[Vec[DirEnt], OsErr]` returns entries without `.` or `..` in directory order, each `DirEnt { name: str, kind: u8 }` with kind 0 unknown, 1 regular, 2 directory, 3 symlink, 4 other, and `Err(OsErr)` carries the errno; `os.listdir_stat(path) -> Res[Vec[DirStat], OsErr]` returns the same order with `DirStat { name: str, blocks, dev, ino, nlink: u64, is_file, is_dir: bool }`; `os.listdir_stat_range(path, start, limit)` returns a slice of at most `limit` entries after skipping `start`; `os.cpus() -> u64` is the online affinity count; everything else is declared by the program.

`io.print` and `io.eprint` are the only variadic forms in the language. They accept any
number of `str`, integer, `bool`, and float arguments and write their canonical text.
Formatting is by type, never by a format string. There is no format string parser in
the language, the standard library, or the runtime.

### 10.3 Strings

`str` points only at immutable memory, except that `buf.view(b)` lends a `str` view of a live `Buf` for one expression or statement; the buffer must not be mutated or released while that view is used, and storing the view across a mutation is not allowed. That invariant is what removes every
use-after-free question from the language.

- A literal is program memory, depth 0.
- `buf.str(b)` copies the bytes into the current region and returns a `str` over them.
- `buf.view(b)` returns a `str` over `b`'s bytes without copying, scoped to the current statement; `buf.truncate(b, n)` shortens `b` to `n` when `n < b.len`.
- `str.sub(s, a, b)` returns a `str` over the same immutable memory. It does not copy.
- `str.trim(s)` drops space, tab, CR, and LF from both ends and returns a view, so it
  copies nothing.
- `str.scan(s, from, end, stop)` returns the first index in `[from, end)` whose byte is
  `stop`, else `end`. `from > end` or `end > s.len` traps T0001, as any index does.
- `str.lines(s)` splits on `\n` and removes one trailing `\r` from each piece. The last
  piece is dropped when it is empty, so `"a\n"` is one line, `"a\n\n"` is two, and
  `""` is none. Each line is a view.
- `str.split(s, sep)` returns the pieces between non-overlapping matches, searching left
  to right, and keeps the empty pieces, so `",a,"` is three. An empty `sep` yields an
  empty piece, then one piece per byte, then an empty piece.
- Bytes are never mutated through a `str`. To build bytes, use `Buf`.

`str` is indexable and has `len`. Comparison is `str.eq`. There is no `+` on strings
and no string interpolation. Build output with `Buf`, or write it with `io.print`.

`byte` classifies one byte, and ASCII is the whole alphabet. `is_digit` is `0x30` to
`0x39`, `is_alpha` is `A` to `Z` or `a` to `z`, `is_alnum` is either, `is_space` is
space, tab, LF, or CR, and `is_upper` and `is_lower` are the two letter ranges.
`to_lower` and `to_upper` change the case of a letter and return every other byte
unchanged. `hex_value` returns `Some` of `0` to `15` for a hex digit in either case and
`None` for any other byte, and a byte at or above `0x80` is not a letter, a digit, or a
space.

### 10.4 Containers

`Vec`, `Map`, and `Buf` own their storage in a heap run outside the region. Growth
allocates a new run, copies, and releases the old run. `vec.clear`, `map.clear`, and
`buf.clear` keep capacity; `vec.shrink`, `map.shrink`, and `buf.shrink` release spare
capacity; consuming `vec.release(v)`, `map.release(m)`, and `buf.release(b)` return all
storage at once. `buf.take_str(b)` copies bytes to the current region and consumes the
buffer. Elements keep the depth and escape rules, and region exit releases owned runs.

`Map` iteration order is key order, always. Keys are integers, `str`, or `bool`. There
is no hash ordering, no randomised seed, and no user-defined hash. `map.keys(m: view
Map[K, V]) -> Vec[K]` is the only way to iterate a map, and it returns the keys in
ascending order. `map.get(m: view Map[K, V], k: K) -> Opt[V]` requires a copy-shaped
`V`. `map.del(m: mut Map[K, V], k: K) -> Opt[V]` removes the entry and returns any `V`.
A lookup that misses allocates nothing.

### 10.5 Numeric text

`sort.by(v: mut Vec[T], cmp: fn(T, T) -> i32)` is a stable merge sort. The algorithm
is part of the specification so that the output is deterministic even when a comparator
is not a strict weak ordering.

`str.parse_i64` and friends return `Res[T, ParseErr]`. `ParseErr` is a declared struct
with a `kind` field holding `1` for malformed text and `2` for a value out of range.
There is no locale, no thousands separator, and no leading `+`.

Float text is the shortest digit string that reads back as the same value, so no
digit is printed that the reader would round away. The decimal point is positional
when the exponent of the leading digit is in `-6` to `20`, and exponential otherwise,
which gives `0.1`, `1`, `1e300`, and `5e-324`. The values with no digits print `nan`,
`inf`, `-inf`, and `-0`. Every target prints the same text for the same bits.
`str.parse_f64` reads that form back for every finite value, and rejects the rest.

### 10.6 Out of scope for version 1

Thread handles, signals, terminal control, decimal numbers, `i128` arithmetic, and
regular expressions are out. Child processes are in, as `os.spawn` only, and `io`
covers the three standard streams, whole-file reads and writes, loopback TCP, and gzip.

### 10.7 Recursive and graph shaped data

There is no boxed pointer, so a recursive type is built from a `Vec` plus integer
indices. This is not a workaround. It is the representation with the best cache
behaviour, the cheapest allocation, the simplest serialisation, and no ownership
question at all.

```
use vec;

struct Node {
  left: i32,
  right: i32,
  value: i64,
}

fn leaf() -> Node {
  ret Node { left: -1, right: -1, value: 0, };
}

fn add(nodes: mut Vec[Node], value: i64) -> u32 {
  call vec.push(mut nodes, Node { left: -1, right: -1, value: value, });
  ret nodes.len as u32 - 1;
}
```

A missing child is `-1` rather than `Opt[u32]` when the array is the only thing that
owns the nodes, because the sentinel costs nothing and the optional costs a tag. Both
are legal. Cycles, shared children, and topological order are all expressible this way
and none of them are expressible with owned pointers, which is the point.

---

## 11. Traps

A trap ends the process. It is not recoverable and it is not an exception. Every trap
is specified, so no trap is undefined behaviour.

Format on stderr, one trap line and then up to 15 frame lines, then flush and
exit code 101.

```
trap: T0001 bounds at src/main.bh:42:9 (index 9, len 8)
frame: at src/main.bh:31:1
frame: at src/main.bh:55:1
```

Each function pushes its declaration file and line at entry and pops at return. The push is two stores on the existing call depth. The name is omitted.
File and line name the declaration. The column prints as 1. Frames print innermost caller first with the trapping function excluded. The runtime keeps up to 16 entries including the trapping function, so at most 15 caller frames are printed. One function prints no frames.
`os.trap` and `test.fail` use the same chain. Frames are per process; a trap inside a `par` chunk reports its message line without a frame chain (10.2). If the loop budget breaks, keep frames at `--opt=0`.

| Code | Cause | Message tail |
| --- | --- | --- |
| T0001 | index out of range | `(index I, len N)` |
| T0002 | integer overflow | `(op OP)` |
| T0003 | division by zero or overflow | `(op OP)` |
| T0004 | explicit trap | the message argument |
| T0005 | stack exhausted at the current task's stack limit | `(function NAME)` |
| T0006 | shift amount too large | `(amount A, width W)` |
| T0007 | float to integer out of range | `(value V)` |

`os.trap(msg)` raises T0004. `test.fail(msg)` is `os.trap(msg)` plus the test prefix.

Stack exhaustion is a trap (T0005) rather than a signal death, so recursion overflow is
deterministic and reportable.

---

## 12. Determinism

Determinism is a language property, not a runtime hope. Each row has exactly one
mechanism.

| Property | Mechanism |
| --- | --- |
| Evaluation order | Left to right, specified, not reordered (6.1) |
| Struct and enum layout | Canonical field order and permitted niches (4.6) |
| Integer overflow | Traps in every build mode, never wraps silently (6.2) |
| Float results | Strict IEEE-754, no fast math, no reassociation, no contraction across statements |
| Transcendentals | The target C library's libm through `-lm`, one implementation per target; cross-target equality is measured by X2, not guaranteed |
| Map iteration | Key order (10.4) |
| Child processes | `os.spawn` only, excluded by `--deny=nondet` |
| Hash | FNV-1a 64, specified, no random seed (`str.hash`) |
| PRNG | PCG32, specified constants (`rand.pcg32`) |
| Resource close order | Reverse open order, per region (5.3) |
| Uninitialised memory | Impossible; no such value exists |
| Stack exhaustion | Trap, not a signal |
| Diagnostics | Sorted by file, then offset, then code |
| Compiler output | No timestamps, no random padding, no hash order in emitted artifacts |
| Environment | Program determinism treats the environment as a world input only through `os.env` (12); the compiler driver honors `BOOFHEAD_TMPDIR`, `TMPDIR`, `TEMP`, `TMP`, `OS`, `BOOFHEAD_CACHE`, `CC`, `BOOFHEAD_KEEP_C`, `BOOFHEAD_ASM_PARTS`, and `BOOFHEAD_WORKERS` |
| Par chunk partition | `[lo + j*grain, min(lo + (j+1)*grain, hi))`, from source values before any worker starts |
| Par results | Slot `j` written by chunk `j` only, read back in chunk order after a join barrier |
| Worker count | `BOOFHEAD_WORKERS` or the CPU affinity count, clamped to 1 to 256; it never changes program results or traps. The `--emit=asm` driver also reads `BOOFHEAD_WORKERS` for the assembly part count, which changes the emitted part text and the native cache key |
| Locale | Does not exist |

A program that imports none of `io`, `os`, `time`, or `rand` is L0: `par` calls, task
trees, and joined results give the same output and trap at every worker count. Importing
one of those modules makes it L1, where schedule-visible variation stays inside that
module's calls. `W=1` runs every chunk and task on the calling thread as the reference; a
task is stackful, so a blocking `io` call parks only that task until its descriptor is ready. World inputs are wall and monotonic time, arguments, environment, stdin, and child processes; `boofhead test --deny=nondet` rejects imports of `io`, `os`, `time`, and `rand`.

`task.spawn` and `task.join` are the only cross-task ordering edges. Spawn publishes the
copied argument with a release and join acquires the result, so a write before spawn is
visible in the task and a task's finished writes are visible to the caller after join. On
x86-64 thread create and join order the handoff without a fence; a weaker target needs an explicit release/acquire fence, and no weaker ordering is expressible.

The executable is reproducible. Two builds of the same sources with the same compiler
version and the same flags produce byte identical output. This is a target with a gate
in `ROADMAP.md` (G8), not a measured result.

---

## 13. Compilation model

### 13.1 Phases

1. Parse. No macros, no conditional compilation, no imports resolved during parse.
2. Signature extraction. Each file yields the types of its items. Bodies are not read.
3. Check. Each function is checked against the signature tables of its imports and its
   own module. Nothing else.
4. Lower. One function at a time to a simple IR.
5. Codegen. One function at a time.
6. Link.

No phase requires a whole-program analysis. Two checks do span every module. Module
leaf names and type names must be unique across the program, and each is a set
membership test over signature tables, so the cost is one insert per declaration.
Everything else is local. Name resolution is a lookup in one module and its direct
imports. Type checking is bottom up with a mandatory annotation at every
binding. Move checking is intraprocedural and structural. Depth checking is one integer
comparison. Match checking needs only the variant list.

### 13.2 What is absent, and what it would have cost

No macros, so the parser sees final text and there is no expansion phase.
No type inference, so there is no unification, no constraint solving, and no
error-cascade from an unconstrained variable.
No traits, so there is no impl search, no coherence check, and no monomorphisation
driven by resolution.
No user generics, so the only instantiation is the eight builtin containers, memoised
by element type and bounded by the program's own field types.
No build scripts or proc macros, so compilation reads source and nothing else.
No LTO decision and no codegen unit partitioning problem, because the unit is the
function.

### 13.3 Backends

A conforming implementation MUST provide a native backend and a C emitter.

- C emitter. `boofhead build --emit=c` writes one portable C file for the program and invokes
  the system C compiler. This is the bootstrap path, so it is implemented first, before
  the native backend exists. It is also the ceiling path and the portability path, and
  it makes the compiler's correctness testable against a second, independent lowering.
- Native. A hand-written x86-64 assembly emitter, one function at a time. Fast, and
  close to C for integer and array code. Any performance claim about it is a target
  until measured (Section 13.4).
  It ships after the compiler is self-hosted, because self-hosting is the goal and
  codegen quality is not.

### 13.4 Performance targets

These are targets; `ROADMAP.md` and `gates/` name the measurement for each.

| Target | Value | Gate |
| --- | --- | --- |
| Check throughput | 100k lines per second, single core | G6 |
| Self-compile of the compiler | under 2 seconds, native backend | G6 |
| Edit, rebuild, run the corpus | under 3 seconds | G6 |
| Runtime versus `clang -O2` | median within 20% on 7 benchmark pairs, native backend | bench-native |
| Binary reproducibility | byte identical across two builds | G8 |

The runtime target is where the design's costs show up: checked arithmetic, checked
bounds that are not always provably removable, no inlining across modules without an
IR-level step, and no profile guided optimisation. If it cannot be met, the C emitter
is the fallback for hot modules.

---

## 14. Command line

```
boofhead check <root.bh> [--format=json] [--format]
boofhead build <root.bh> [-o PATH] [--emit=c|asm|native] [--opt=0|1|2] [--cc CC]
                [--target=<arch>-<os>]
boofhead run   <root.bh> [--emit=c|asm|native] [--opt=0|1|2] [-- ARGS...]
boofhead test  [<root.bh>] [--deny=nondet] [--emit=c|asm|native] [--opt=0|1|2]
boofhead fmt   <root.bh> [--check]
boofhead new   <dir>
boofhead grammar
boofhead --version
```

Exit codes. 0 success, 1 diagnostics, 2 usage error, 3 internal error.

`--version` prints `boofhead <version>` on one line and builds nothing. `--target` names
the artifact `build` asks `--cc` for: only `x86_64-linux`, `aarch64-linux`, and `riscv64-linux` are
accepted, the linked output's ELF class, data, and machine MUST agree with it, and a
mismatch is `B0003` with nothing written to `-o`. The target joins the cache key, and
`run`, `test`, and `--emit=asm` take none.

`--opt` levels change code generation only. They MUST NOT change program output,
traps, or diagnostics. There is no `--release`; overflow traps at every level.
`--opt` names the native optimiser: a level with no `--emit` selects `--emit=asm`, and
one with `--emit=c` is `B0003`, since the C backend's level is `cc`'s. Level 0 is plain,
1 strength reduces `/` and `%` by a constant, and 2 drops a proven index bound.

`boofhead grammar` prints the EBNF, the keyword, code, and trap tables, and the version
as one JSON document, so a tool is generated from the spec rather than transcribed.

`boofhead fmt` has exactly one output for a given syntax tree. The canonical form is the
only accepted form for a formatting check; `boofhead check --format` reports a diff otherwise.

`boofhead test` runs the program's `main` once and treats exit code 0 as a pass. Without
a root file it discovers `*_test.bh` below the current directory, sorted by path, skipping
hidden directories and `build/`, prints `ok <path>` or `FAIL <path>` per file and a
summary, and exits 1 when one fails or 2 when none is found. There are no attributes and
no test framework. `test.eq_i64` and its siblings trap with the file, line, and both
values, which is the whole assertion mechanism. `--deny=nondet` rejects a program if it
imports `io`, `os`, `time`, or `rand`, because those modules are the only ones that touch
the outside world. The rejection is `E0209`, with a zero-length span on the root file.
The Section 9.1 provider and capability rules are always checked, with no flag; their
diagnostics are `E0210`, `E0211`, and `E0212` at the offending call or name.

`boofhead new <dir>` creates the directory and writes a starter `<dir>/main.bh` and `<dir>/main_test.bh`; an existing path is refused with exit 2 and nothing is overwritten.

---

## 15. Diagnostics

### 15.1 Text

```
error[E0301] src/main.bh:12:9: value escapes its region
  allocated at depth 2 (region block at 8:3), used at depth 1
  fix: move the allocation outside the region block, or return it from a function
  11 |   region {
  12 |     set out = v;
     |         ^
  13 |   }
```

Rules. Code first. Absolute or root relative path. Byte offsets are 1-based columns for
display and byte offsets for JSON. Every diagnostic has one primary span. Notes are
sorted by span. The `fix` line is optional prose and MAY be absent.

An exit 3 failure is not a diagnostic. It begins `boofhead <version>: internal error: `.

### 15.2 JSON

One object per diagnostic, newline delimited, stable key order, no trailing commas.

```json
{"code":"E0301","severity":"error","file":"src/main.bh","line":12,"col":9,
 "start":214,"end":221,"message":"value escapes its region",
 "notes":["allocated at depth 2 (region block at 8:3), used at depth 1"],
 "fix":"move the allocation outside the region block"}
```

Diagnostics are collected for the whole program and emitted in `(file, start, code)`
order. An implementation MUST NOT stop at the first error and MUST NOT emit the same
diagnostic twice.

### 15.3 Codes

The complete list is Appendix C. Codes are permanent. A code is never reused for a
different meaning, and never removed. Adding a code requires a minor version bump.

---

## 16. Conformance and evolution

### 16.1 The corpus

`corpus/` holds one directory per case with the source, the expected diagnostics as
`.jsonl`, and the expected program stdout and exit code where applicable. A conforming
implementation MUST pass every case in both directions: no diagnostic where none is
expected, and the exact code at the exact span where one is.

### 16.2 Stability

Within a major version, an accepted program stays accepted and keeps its behaviour.
A rejected program stays rejected. Diagnostics may improve in wording, and the
`message` field may change, but `code`, `file`, `start`, and `end` are stable. The major
version is the number `boofhead --version` prints.

### 16.3 Permanent rejections

These words are reserved now, so that adding one later is not a breaking change, and
so that a model that predicts a familiar construct gets a specific rejection instead of
a parse error.

```
async await unsafe impl trait dyn pub mod type loop do goto yield defer
try catch throw new self Self static extern macro gen var
```

The reasons are recorded in `DESIGN.md`. The short version is that each one buys
expressiveness a model does not need at a compile cost or a reasoning cost it cannot
afford.

### 16.4 What version 2 may add

Only under a gate that measures the cost. The candidate is generics as type parameters
with explicit instantiation, rejected for version 1 in `DESIGN.md`.

### 16.5 Self-hosting

The compiler MUST be written in Boofhead once the Boofhead-written compiler exists
(`ROADMAP.md` M3). The self-compiled build is then the primary conformance test, and
the compiler is the largest program in the language.

Three rules follow.

- Where the compiler and this document disagree, this document wins and the compiler is
  wrong.
- A change to this document MUST land with a compiler change that compiles itself. The
  fixpoint gate (`ROADMAP.md` G5) is run on every such change.
- The staged subset in `ROADMAP.md` is not part of this specification. It is a
  temporary restriction with its own diagnostic codes, and it disappears when its
  features land.

---

## Appendix A. Operator precedence

Highest binds tightest.

| Level | Operators | Associativity |
| --- | --- | --- |
| 1 | `()` `[]` `.` call | left |
| 2 | unary `-` `~` | right |
| 3 | `as` | left |
| 4 | `*` `/` `%` `*%` | left |
| 5 | `+` `-` `+%` `-%` | left |
| 6 | `<<` `>>` | left |
| 7 | `&` | left |
| 8 | `^` | left |
| 9 | `|` | left |
| 10 | `==` `!=` `<` `<=` `>` `>=` | none |
| 11 | `not` | right |
| 12 | `and` | left |
| 13 | `or` | left |

Parentheses are always available and are never removed by the formatter when they
change the grouping.

## Appendix B. Size and alignment

| Type | Size | Align |
| --- | --- | --- |
| `i8` `u8` `bool` | 1 | 1 |
| `i16` `u16` | 2 | 2 |
| `i32` `u32` `f32` | 4 | 4 |
| `i64` `u64` `f64` `fn` | 8 | 8 |
| `str` | 16 | 8 |
| `Vec` `Buf` | 24 | 8 |
| `Map` | 16 | 8 |
| `[T; N]` | `size(T) * N` | `align(T)` |
| struct | canonical field order | max field |
| enum | `4 + max payload`, rounded | max payload align |
| `Opt[bool]` / `Opt[str]` | 1 / 16 | 1 / 8 |
| `unit` | 1 | 1 |

## Appendix C. Diagnostic codes

### Syntax

| Code | Meaning |
| --- | --- |
| E0001 | unexpected token |
| E0002 | missing semicolon |
| E0003 | unterminated string |
| E0004 | source is not valid UTF-8 |
| E0005 | literal out of range for its type or character |
| E0006 | struct literal in a condition must be parenthesised |
| E0007 | unknown string escape |

### Types

| Code | Meaning |
| --- | --- |
| E0101 | type mismatch, or a value with no expected type |
| E0102 | implicit numeric conversion is not allowed |
| E0103 | invalid `as` cast |
| E0104 | array length does not match its type |
| E0105 | missing type annotation |
| E0106 | `unit` used where a value is required |
| E0107 | function pointer arity or type mismatch |
| E0108 | constant expression traps |
| E0109 | `Res` or `Opt` result discarded |

### Names

| Code | Meaning |
| --- | --- |
| E0201 | unresolved name |
| E0203 | module used without `use` |
| E0204 | duplicate module leaf name in one program |
| E0205 | unused `use` |
| E0206 | import cycle |
| E0207 | duplicate definition in one scope |
| E0208 | case rule violated |
| E0209 | nondeterminism rejected by `--deny=nondet` |
| E0210 | effectful builtin called outside `main` or a `provider` function |
| E0211 | `provider` function called or used outside `main` or a `provider` function |
| E0212 | root `main` called or used as a function value |

### Memory

| Code | Meaning |
| --- | --- |
| E0301 | value escapes its region |
| E0302 | value at a deeper depth stored into a shallower place |
| E0311 | assignment to a read-only place |
| E0312 | `let` of a view type |
| E0313 | view returned from a function |

### Ownership

| Code | Meaning |
| --- | --- |
| E0401 | two `mut` accesses to one root in one statement |
| E0402 | `mut` and a view of one root in one call |
| E0410 | use of a moved value |
| E0411 | move out of a field or element |
| E0412 | copy or iteration of an affine value, an affine `par` kernel result, an affine `task.spawn` argument, or an abandoned task handle |

### Control flow

| Code | Meaning |
| --- | --- |
| E0501 | non-exhaustive match |
| E0502 | unreachable pattern |
| E0503 | match subject type is not matchable |

### Concurrency

| Code | Meaning |
| --- | --- |
| E0604 | call to a function that is not `pure`, inside a `pure` function |
| E0605 | call through a function value inside a `pure` function |
| E0606 | `mem.freeze` on an element type that is not copy-shaped |
| E0607 | a `par` kernel result carries a pointer |

### Warnings

| Code | Meaning |
| --- | --- |
| W0001 | unused binding, unless its name begins with `_` |
| W0002 | unused constant |

## Appendix D. Example

`examples/parse.bh` walks the language end to end. The example set exercises every
statement form, every scalar family, every builtin container, function pointers,
`region`, and the ownership restrictions. `tools/speclint.py` checks that the examples
use only the keywords, modules, and forms defined here, and `tools/speclint.py
--selftest` proves the check fails when an example breaks a rule.
