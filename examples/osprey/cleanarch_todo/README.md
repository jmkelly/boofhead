# Osprey cleanarch_todo port

Boofhead port of the Osprey `cleanarch_todo` example
(`src/osprey/examples/cleanarch_todo`): the same Clean Architecture todo
backend (requests, dispatch, validation, authorization, logging/timing,
transactions with retry/rollback, pagination, the what-if probes, and the
JSON/HTTP-route status behavior exercised as functions), expressed with
Boofhead structs, enums, `Opt`, `Res`, `Vec`, `Buf`, `str`, `regions`, and
ordinary functions.

The Osprey example's algebraic effects, handlers, closures, modules/imports,
string interpolation, `ui::Doc` JSON library, HTTP socket server, and test
runner are not Boofhead features. They are replaced by an explicit mutable
`World` state machine, function-pointer-free loops, explicit request/response
helpers, a small JSON-subset parser/encoder, and a deterministic TAP-style
driver.

## Run

From the repository root:

```bash
./boofhead run examples/osprey/cleanarch_todo/main.bh
```

The program runs all **104** tests from Osprey's `test/cases/*.osp` in order,
prints one TAP-style `ok N - <Osprey test name>` line per test, then:

```text
# tests=104 passed=104 failed=0 skipped=0
```

and exits 0. Expected stdout is in `main.expectedoutput`. An assertion failure
prints a diagnostic to stderr and traps via `test.fail` (exit 101).

You can also check the program with:

```bash
./boofhead check examples/osprey/cleanarch_todo/main.bh
./boofhead test examples/osprey/cleanarch_todo/main.bh
```

## Parity

Covered and verified by the 104 tests:

- Todo list and item create/update/detail/delete/purge use cases
- Validation messages and order (empty title, 200-char title, unique list title,
  supported-colour set, blank colour means grey)
- Authorization rules (`MustSignIn`, `Administrator` role, `CanPurge` policy)
  and denial ladder
- Request naming and logging lines, quiet rescue faults, 500 ms warning
- Event publication once per false-to-true item completion
- Pagination (page/offset arithmetic, title sorting, totals and flags)
- Retry transactions after lost commits, event rewind, conflict text and
  three-attempt exhaustion
- What-if probes: `whoMayRun` (3 principals), `whichFixesWork` (4 fixes),
  `pagePlan` (4 page shapes), plus the equivalence matrices including the
  original matrix assertion counts (10938 checks across tests 95-104)
- Edge route behavior (method/route/id statuses, JSON bodies, validation
  problem details, route 404/405/400) over the same seeded stores, with no
  socket

Gaps / deliberate differences:

- `edge_server.osp` is not applicable: Boofhead has no HTTP/network API. The
  route/JSON/status layer of `edge_todo.osp` is implemented as functions and
  tested directly; no server listens.
- No algebraic effects or closures: handlers are explicit `World` state and
  ordinary functions; higher-order Osprey helpers are unrolled/looped.
- String interpolation is replaced by `Buf`/`concat*` helpers.
- No generic structural `toString`; canonical outcome text and typed equality
  helpers are used for comparisons. The TAP output is the Boofhead driver's
  equivalent, not Osprey's exact runner output format.
- Test files are ported into one `main.bh` module (Boofhead has modules, but
  one file keeps the 29-source mapping straightforward); see
  `../manifests/cleanarch.json` for per-source mappings.
