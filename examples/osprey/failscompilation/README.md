# Osprey failscompilation negatives in Boofhead

This directory ports Osprey's compile-failure fixtures (`failscompilation`) into
Boofhead negative checks, and records every Osprey fixture that has no Boofhead
equivalent as `not-applicable`.

## Scope and counts

The read-only Osprey source is
`src/osprey/examples/failscompilation`. Every fixture source file there is
represented in
[`../manifests/failscompilation.json`](../manifests/failscompilation.json):

- **331 fixtures**: 319 `.ospo`, 1 `.ospml` (`ml_ffi_record_non_c_field.ospml`),
  and 11 `.osp` files under `ownership/`.
- **89 `rejected-by-boofhead`**, mapped to **41 referenced Boofhead cases**.
- **242 `not-applicable`**, each with a feature-gap reason and the first Osprey
  diagnostic line (plus the Osprey tag/category).
- **62 Boofhead negative cases** total under `cases/`: the 41 mapped cases plus
  21 supplemental cases for related Boofhead checks that have no one-to-one
  Osprey fixture (bad cast, bad escape, array length, region escape, deep store,
  alias/mut, view let/return, frozen assignment/freezing, par result pointer,
  pure function-pointer call, etc.).

Excluded from the 331 fixture count and listed under `excluded` in the manifest:
`infinite_handler_recursion.notimplemented` (no `.expectedoutput`; placeholder)
and `.cursor/rules/compilationfailurerules.mdc` (editor rule documentation).

### Category breakdown

| Category | Fixtures | Rejected by Boofhead | Not applicable |
| --- | ---: | ---: | ---: |
| `any-and-erasure` | 7 | 0 | 7 |
| `arithmetic-and-numerics` | 24 | 20 | 4 |
| `builtins` | 1 | 0 | 1 |
| `closures-and-lambdas` | 3 | 0 | 3 |
| `collections-and-builtins` | 3 | 0 | 3 |
| `comments-and-docs` | 4 | 0 | 4 |
| `concurrency-and-purity` | 7 | 7 | 0 |
| `control-flow-and-syntax` | 16 | 16 | 0 |
| `effects-and-handlers` | 97 | 0 | 97 |
| `equality-and-builtins` | 6 | 0 | 6 |
| `ffi-modules-and-ownership` | 26 | 0 | 26 |
| `flavors` | 19 | 0 | 19 |
| `functions-and-arity` | 10 | 10 | 0 |
| `generics-and-variance` | 29 | 0 | 29 |
| `gpu-and-staging` | 24 | 0 | 24 |
| `maps-and-collections` | 2 | 0 | 2 |
| `ownership-and-memory` | 9 | 6 | 3 |
| `patterns-and-syntax` | 8 | 0 | 8 |
| `strings-and-builtins` | 4 | 0 | 4 |
| `types-and-bindings` | 32 | 30 | 2 |
| **Total** | **331** | **89** | **242** |

## Method

- Each mapped case is a small single-concept `.bh` program in `cases/`.
- Each case has a sibling `.expected` JSON record pinning `"exit": 1` and the
  exact sorted multiset of Boofhead error diagnostic codes from
  `boofhead check --format=json`. Warnings are ignored. For example:

  ```json
  {
    "exit": 1,
    "codes": ["E0108"],
    "description": "boofhead check must reject this case; error codes are pinned exactly."
  }
  ```

  The `.expected` records were recorded from this checkout's compiler and are
  reverified by the tool on every run, not trusted blindly.
- The manifest records two independent things for each Osprey fixture:
  `source` + `osprey_expected`/`osprey_diagnostics`/`osprey_category` for the
  Osprey side, and `status` + `boofhead_case` + `notes` for the Boofhead side.
- Shared rejection concepts (for example wrong builtin arity, field access on a
  scalar, missing match cases, constant overflow, literal range, width mismatch)
  map several Osprey fixtures to one Boofhead case. ML duplicate fixtures of a
  general concept map to the default-syntax Boofhead case; ML-only syntax is
  `not-applicable`.
- No compiler, corpus, workflow, or central document files are modified. The
  cases live under `examples/` so central corpus counts do not change.

## Running

```sh
python3 tools/osprey_negatives.py --check
python3 tools/osprey_negatives.py --check --verbose
```

The normal check reads the committed manifest, validates its structure and
counts, checks that every mapped case exists with an `.expected` record, runs
`./boofhead check --format=json` on every `.bh` case in `cases/`, and fails if
any case does not exit 1 with the pinned error-code multiset. It does not need
the Osprey repository.

To also verify the manifest against an Osprey checkout (no omissions and matching
first-line summaries and diagnostic counts):

```sh
python3 tools/osprey_negatives.py --check --osprey-repo /tmp/opencode/osprey
```

The tool prints total fixture counts, rejected/not-applicable counts, category
counts, cases checked, and `OK` or a list of discrepancies with nonzero exit.

## Limitations

- Boofhead does not implement most of Osprey's surface: effects/handlers,
  capabilities, static/staged discharge, multiplicities/rows, generics/variance/
  turbofish, `any` erasure, closures, FFI/extern, modules/signatures/opaque
  types, GPU/staging, lazy iterator pipelines, doc-comment sigils, list/tuple/or
  patterns, or Dart/ML/Python/TypeScript flavor syntax. Those fixtures are
  recorded with precise `not-applicable` reasons rather than invented features.
- Some mapped entries are partial conceptual analogues and say so in `notes`:
  for example Boofhead has no managed-GC ownership mode, so only the clear
  move/field-move Osprey `ownership/` fixtures map to affine `Vec` move cases;
  GPU/staging kernel-purity fixtures map to Boofhead's `par`/`pure` kernel
  checks; record-update fixtures map only their duplicate-field portion.
- Out-of-range float literals are `not-applicable`: under Boofhead's
  `compiler/DECISIONS.md`, an over-range float literal becomes `inf` or `0`
  rather than a compile diagnostic.
- The suite checks rejection exit status and diagnostic codes, not exact message
  wording, source spans, or snapshots. Central `tools/corpus.py` snapshot
  integration is intentionally not used.
