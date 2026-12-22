/- Boofhead-0 operational semantics.

   This file gives an executable small-step operational semantics for a stated
   core of Boofhead-0 (ROADMAP.md, "Boofhead-0 subset"; SPEC.md sections 4-11)
   and proves its basic metatheory:

   * values: integers at their declared widths, `bool`, `unit`, and arrays;
   * expressions: literals, variable reads, checked and wrapping integer
     arithmetic, shifts, comparisons, short-circuit `and`/`or`/`not`, array
     literals, indexing, and calls;
   * statements: `let`, `set`, `if`/`else`, `while`, `ret`, `call`, `region`
     and `match` over the modelled patterns;
   * a store with a stack of call frames, per-frame region depth, and
     bindings declared inside a region dropped at its exit;
   * the fixed trap results of SPEC.md section 11: T0002 overflow, T0003
     division by zero or `min / -1`, T0006 shift amount, T0001 bounds, T0004
     explicit, T0005 stack exhausted.

   The control machine keeps an explicit continuation stack, so expressions
   are evaluated one step at a time (left to right, SPEC.md 6.1), not by a
   recursive host-language evaluator.

   Proved here:

   * `step_deterministic`: the step relation is a function, so a configuration
     has at most one successor;
   * `step_preserves_storeWellFormed`: every step preserves the store
     invariant (one frame per active call, each binding no deeper than its
     frame);
   * `progress`: for the typed subset below, every well-typed configuration
     takes a step, possibly into a defined trap; `trap` and `halt` are final
     and are never the source of a step;
   * trap lemmas pinning the exact result of the checked operations:
     `div_zero_traps`, `min_div_neg_one_traps`, `shift_width_traps`,
     `index_out_of_bounds_traps`, `call_depth_traps`.

   Typed subset and honest limits (see `HasType`, `BlockTyped`, `KontVal`,
   `KontStmt`):

   * calls (`call f(...)` statement and call expressions) and `match` are in
     the machine but outside the typed-progress subset: their typing needs a
     whole-program signature and frame-stack invariant this milestone does not
     build;
   * the typed subset assumes globally distinct variable ids: a `let` is
     required to bind a name absent from the environment, so nested blocks do
     not shadow;
   * the store is a flat map per frame (no per-block scope chain); region exit
     drops bindings declared at a deeper depth, which is the SPEC.md 5.3
     lifetime rule, but the typed-progress theorem does not claim typed
     preservation across that drop;
   * affine moves, views, exclusivity, containers (`Vec`, `Buf`, `Map`,
     `str`, `Opt`, `Res`), floats, `break`/`cont`/`for`, `par` and `task` are
     modelled by the other modules of this gate or are outside this core;
   * T0005 is modelled by a call-depth limit (`Program.maxDepth`), not by the
     runtime's byte guard.
-/
namespace BoofheadLean.Semantics

set_option linter.unusedSimpArgs false

/-! ## Integer types and their ranges -/

/-- The eight Boofhead-0 integer types (SPEC.md 4.1). -/
inductive IntTy where
  | i8 | i16 | i32 | i64 | u8 | u16 | u32 | u64
  deriving DecidableEq, Repr

/-- Bit width of the type. -/
def IntTy.width : IntTy → Nat
  | .i8 | .u8 => 8
  | .i16 | .u16 => 16
  | .i32 | .u32 => 32
  | .i64 | .u64 => 64

/-- Whether the type is signed (two's complement, SPEC.md 4.1). -/
def IntTy.signed : IntTy → Bool
  | .i8 | .i16 | .i32 | .i64 => true
  | .u8 | .u16 | .u32 | .u64 => false

/-- Least representable value. -/
def IntTy.lo : IntTy → Int
  | .i8 => -128
  | .i16 => -32768
  | .i32 => -2147483648
  | .i64 => -9223372036854775808
  | .u8 | .u16 | .u32 | .u64 => 0

/-- Greatest representable value. -/
def IntTy.hi : IntTy → Int
  | .i8 => 127
  | .i16 => 32767
  | .i32 => 2147483647
  | .i64 => 9223372036854775807
  | .u8 => 255
  | .u16 => 65535
  | .u32 => 4294967295
  | .u64 => 18446744073709551615

/-- Range check: is `v` representable at this width? -/
def IntTy.inRange (ty : IntTy) (v : Int) : Bool :=
  decide (ty.lo ≤ v ∧ v ≤ ty.hi)

/-- `2 ^ width` as an `Int`: the modulus of the bit pattern. -/
def IntTy.modulus (ty : IntTy) : Int := (2 : Int) ^ ty.width

/-- Reinterpret the low `width` bits of `v` at this type: reduce modulo
    `2 ^ width`, then fold a sign-bit pattern down by `2 ^ width`. This is the
    result of a wrapping operation or a shift (SPEC.md 6.2). -/
def IntTy.wrap (ty : IntTy) (v : Int) : Int :=
  let m := ty.modulus
  let r := v % m
  if ty.signed = true ∧ m / 2 ≤ r then r - m else r

/-- `v % m` lies in `[0, m)` for a positive modulus. -/
private theorem emod_mem (m : Int) (hm : 0 < m) (v : Int) :
    0 ≤ v % m ∧ v % m < m :=
  ⟨Int.emod_nonneg v (Int.ne_of_gt hm), Int.emod_lt_of_pos v hm⟩

/-- A wrapped value is always in range. -/
theorem IntTy.wrap_inRange (ty : IntTy) (v : Int) : ty.inRange (ty.wrap v) = true := by
  have hm : 0 < ty.modulus := by
    unfold IntTy.modulus
    have hp : ∀ n, (0 : Int) < (2 : Int) ^ n := by
      intro n
      have h : (0 : Int) < ((2 ^ n : Nat) : Int) := by
        exact_mod_cast Nat.pow_pos (by decide : 0 < 2)
      rwa [Int.natCast_pow] at h
    exact hp _
  obtain ⟨h1, h2⟩ := emod_mem ty.modulus hm v
  cases ty <;>
    simp [IntTy.wrap, IntTy.inRange, IntTy.signed, IntTy.modulus,
      IntTy.width, IntTy.lo, IntTy.hi, Int.reducePow,
      decide_eq_true_eq] at * <;>
    (repeat' split) <;> omega

/-! ## Traps and results -/

/-- The trap kinds of SPEC.md section 11 that this core can reach. Each ends
    the process; none is recoverable. -/
inductive Trap where
  /-- T0002: integer overflow. -/
  | overflow
  /-- T0003: division by zero or `min / -1`. -/
  | divzero
  /-- T0006: shift amount too large. -/
  | shift
  /-- T0001: index out of range. -/
  | bounds
  /-- T0004: explicit `os.trap`. -/
  | explicit
  /-- T0005: stack exhausted at the current task's stack limit. -/
  | stack
  deriving DecidableEq, Repr

/-- A checked evaluation either produces a value or a defined trap. -/
inductive EvalResult (α : Type) where
  | ok (v : α)
  | trapped (t : Trap)
  deriving DecidableEq, Repr

/-- The arithmetic operators of SPEC.md 6.2. `addWrap`, `subWrap` and
    `mulWrap` are `+% -% *%`; `shl`/`shr` are `<<`/`>>`. -/
inductive ArithOp where
  | add | sub | mul | div | rem | addWrap | subWrap | mulWrap | shl | shr
  deriving DecidableEq, Repr

/-- Checked integer arithmetic with the fixed trap results. Operands are
    mathematical integers at the declared width `ty`.

    * `+ - *` trap T0002 when the exact result is out of range;
    * `/ %` trap T0003 on a zero divisor and on `min / -1`;
    * `+% -% *%` wrap to the width and never trap;
    * `<< >>` trap T0006 when the amount is negative or at least the width,
      and otherwise wrap (left) or floor-divide (right, arithmetic for signed,
      logical for unsigned because unsigned values are non-negative). -/
def evalArith (op : ArithOp) (ty : IntTy) (a b : Int) : EvalResult Int :=
  match op with
  | .add => if ty.inRange (a + b) then .ok (a + b) else .trapped .overflow
  | .sub => if ty.inRange (a - b) then .ok (a - b) else .trapped .overflow
  | .mul => if ty.inRange (a * b) then .ok (a * b) else .trapped .overflow
  | .div =>
    if b = 0 ∨ (ty.signed = true ∧ a = ty.lo ∧ b = -1) then .trapped .divzero
    else if ty.inRange (a.tdiv b) then .ok (a.tdiv b) else .trapped .overflow
  | .rem =>
    if b = 0 ∨ (ty.signed = true ∧ a = ty.lo ∧ b = -1) then .trapped .divzero
    else if ty.inRange (a.tmod b) then .ok (a.tmod b) else .trapped .overflow
  | .addWrap => .ok (ty.wrap (a + b))
  | .subWrap => .ok (ty.wrap (a - b))
  | .mulWrap => .ok (ty.wrap (a * b))
  | .shl =>
    if 0 ≤ b ∧ b < (ty.width : Int) then .ok (ty.wrap (a * (2 : Int) ^ b.toNat))
    else .trapped .shift
  | .shr =>
    if 0 ≤ b ∧ b < (ty.width : Int) then .ok (ty.wrap (a / (2 : Int) ^ b.toNat))
    else .trapped .shift

/-- Checked unary negation: `-min` traps T0002. -/
def evalNeg (ty : IntTy) (a : Int) : EvalResult Int :=
  if ty.inRange (-a) then .ok (-a) else .trapped .overflow

/-- A successful checked arithmetic result is always in range. -/
theorem evalArith_ok_inRange {op : ArithOp} {ty : IntTy} {a b r : Int}
    (h : evalArith op ty a b = .ok r) : ty.inRange r = true := by
  have key : ∀ x, evalArith op ty a b = .ok x → ty.inRange x = true := by
    intro x hx
    cases op with
    | add =>
      simp only [evalArith] at hx
      split at hx
      · cases hx; assumption
      · cases hx
    | sub =>
      simp only [evalArith] at hx
      split at hx
      · cases hx; assumption
      · cases hx
    | mul =>
      simp only [evalArith] at hx
      split at hx
      · cases hx; assumption
      · cases hx
    | div =>
      simp only [evalArith] at hx
      split at hx
      · cases hx
      · split at hx
        · cases hx; assumption
        · cases hx
    | rem =>
      simp only [evalArith] at hx
      split at hx
      · cases hx
      · split at hx
        · cases hx; assumption
        · cases hx
    | addWrap =>
      simp only [evalArith] at hx
      cases hx
      exact IntTy.wrap_inRange ty _
    | subWrap =>
      simp only [evalArith] at hx
      cases hx
      exact IntTy.wrap_inRange ty _
    | mulWrap =>
      simp only [evalArith] at hx
      cases hx
      exact IntTy.wrap_inRange ty _
    | shl =>
      simp only [evalArith] at hx
      split at hx
      · cases hx
        exact IntTy.wrap_inRange ty _
      · cases hx
    | shr =>
      simp only [evalArith] at hx
      split at hx
      · cases hx
        exact IntTy.wrap_inRange ty _
      · cases hx
  exact key r h

/-- A successful negation is in range. -/
theorem evalNeg_ok_inRange {ty : IntTy} {a r : Int} (h : evalNeg ty a = .ok r) :
    ty.inRange r = true := by
  simp only [evalNeg] at h
  split at h
  · cases h
    assumption
  · cases h

/-- Every checked arithmetic call returns a value or a trap; there is no third
    outcome. -/
theorem evalArith_total (op : ArithOp) (ty : IntTy) (a b : Int) :
    (∃ r, evalArith op ty a b = .ok r) ∨
      ∃ t, evalArith op ty a b = .trapped t := by
  cases h : evalArith op ty a b with
  | ok r => exact Or.inl ⟨r, rfl⟩
  | trapped t => exact Or.inr ⟨t, rfl⟩

/-- Comparison operators of SPEC.md 6.3. -/
inductive CmpOp where
  | eq | ne | lt | le | gt | ge
  deriving DecidableEq, Repr


/-! ## Values and types -/

/-- Runtime values: an integer carrying its declared width, a boolean, unit,
    or an array of values. Structs, enums and the builtin containers are not
    modelled in this core (see the limits in the file header). -/
inductive Value where
  | int (ty : IntTy) (v : Int)
  | bool (b : Bool)
  | unit
  | array (elems : List Value)
  deriving Repr

/-- Static types of the core: scalars and arrays. -/
inductive Ty where
  | int (ty : IntTy)
  | bool
  | unit
  | array (elem : Ty)
  deriving DecidableEq, Repr

/-- A value inhabits a type. Integer values must be in range at their
    declared width; every element of an array inhabits the element type. -/
inductive Value.HasType : Value → Ty → Prop
  | int (ty : IntTy) (v : Int) (h : ty.inRange v = true) :
    HasType (.int ty v) (.int ty)
  | bool (b : Bool) : HasType (.bool b) .bool
  | unit : HasType .unit .unit
  | array (T : Ty) (vs : List Value) (h : ∀ v ∈ vs, HasType v T) :
    HasType (.array vs) (.array T)

/-- Inversion of integer typing: the value's width is the type's, and it is
    in range. -/
theorem Value.hasType_int_inv {ty : IntTy} {v : Int} {T : Ty}
    (h : Value.HasType (.int ty v) T) : T = .int ty ∧ ty.inRange v = true := by
  cases h with
  | int _ _ hr => exact ⟨rfl, hr⟩

/-- Inversion of array typing: every element inhabits the element type. -/
theorem Value.hasType_array_inv {vs : List Value} {U : Ty}
    (h : Value.HasType (.array vs) U) :
    ∃ E, U = .array E ∧ ∀ v ∈ vs, Value.HasType v E := by
  cases h with
  | array E _ hall => exact ⟨E, rfl, hall⟩

/-- Comparisons are defined on scalars (SPEC.md 6.3). `eq`/`ne` work on every
    scalar, ordered comparisons only on integers: `<` on `bool` is an error,
    and arrays have no comparison at all. -/
def CmpOp.okFor : CmpOp → Ty → Bool
  | .eq, .array _ => false
  | .ne, .array _ => false
  | .eq, _ => true
  | .ne, _ => true
  | _, .int _ => true
  | _, _ => false

/-- Comparison of two values of one scalar type; `none` when the pair is not
    comparable (which the type checker rejects). -/
def evalCmp : CmpOp → Value → Value → Option Bool
  | .eq, .int _ a, .int _ b => some (decide (a = b))
  | .ne, .int _ a, .int _ b => some (decide (a ≠ b))
  | .lt, .int _ a, .int _ b => some (decide (a < b))
  | .le, .int _ a, .int _ b => some (decide (a ≤ b))
  | .gt, .int _ a, .int _ b => some (decide (a > b))
  | .ge, .int _ a, .int _ b => some (decide (a ≥ b))
  | .eq, .bool a, .bool b => some (decide (a = b))
  | .ne, .bool a, .bool b => some (decide (a ≠ b))
  | .eq, .unit, .unit => some true
  | .ne, .unit, .unit => some false
  | _, _, _ => none

/-- Arrays are never comparable, for any operator. -/
theorem CmpOp.okFor_array (op : CmpOp) (T : Ty) : op.okFor (.array T) = false := by
  cases op <;> rfl

/-- Every well-typed comparison of a supported operator yields a result. -/
theorem evalCmp_isSome {op : CmpOp} {T : Ty} {a b : Value}
    (hok : op.okFor T = true) (ha : Value.HasType a T)
    (hb : Value.HasType b T) : ∃ c, evalCmp op a b = some c := by
  cases ha with
  | int _ =>
    cases hb with
    | int _ => cases op <;> exact ⟨_, rfl⟩
  | bool =>
    cases hb with
    | bool =>
      cases op <;> first | exact ⟨_, rfl⟩ | simp [CmpOp.okFor] at hok
  | unit =>
    cases hb with
    | unit =>
      cases op <;> first | exact ⟨_, rfl⟩ | simp [CmpOp.okFor] at hok
  | array _ =>
    cases hb with
    | array _ =>
      cases op <;> simp [CmpOp.okFor] at hok

/-! ## Abstract syntax -/

/-- A local binding is named by a number; Boofhead's name resolution is
    assumed to have already assigned distinct ids to distinct bindings. -/
abbrev Var := Nat

/-- A function is named by its index in the program table. -/
abbrev FuncId := Nat

mutual

  /-- Expressions of the core. `arith` carries the operand type (there are no
      implicit conversions, SPEC.md 6.5); `neg` carries it too; `call` carries
      the function's table index. -/
  inductive Expr where
    | litInt (ty : IntTy) (v : Int)
    | litBool (b : Bool)
    | litUnit
    | var (x : Var)
    | arith (op : ArithOp) (ty : IntTy) (a b : Expr)
    | neg (ty : IntTy) (a : Expr)
    | cmp (op : CmpOp) (a b : Expr)
    | and (a b : Expr)
    | or (a b : Expr)
    | not (a : Expr)
    | call (f : FuncId) (args : List Expr)
    | array (elems : List Expr)
    | index (a i : Expr)

  /-- Statements of the core: eight of the eleven forms (`break`, `cont` and
      `for` are left to a later milestone), with blocks as statement lists. -/
  inductive Stmt where
    | letE (x : Var) (ty : Ty) (e : Expr)
    | setE (x : Var) (e : Expr)
    | ite (c : Expr) (th el : List Stmt)
    | whileE (c : Expr) (body : List Stmt)
    | ret (e : Expr)
    | callS (f : FuncId) (args : List Expr)
    | region (body : List Stmt)
    | matchE (scrut : Expr) (arms : List (Pattern × List Stmt))

  /-- Patterns of `match` over the modelled values. -/
  inductive Pattern where
    | wild
    | intPat (ty : IntTy) (v : Int)
    | boolPat (b : Bool)
    | bind (x : Var)

end

/-- A block is a statement list. -/
abbrev Block := List Stmt

/-- Collect the bindings a pattern introduces when it matches. -/
def Pattern.bindings (v : Value) : Pattern → List (Var × Value)
  | .wild => []
  | .intPat _ _ => []
  | .boolPat _ => []
  | .bind x => [(x, v)]

/-- First-match selection: the bindings and body of the first arm whose pattern
    matches the subject, if any. -/
def selectArm : List (Pattern × Block) → Value → Option (List (Var × Value) × Block)
  | [], _ => none
  | (pat, body) :: rest, v =>
    match pat with
    | .wild => some ([], body)
    | .intPat ty n =>
      match v with
      | .int ty' n' => if ty = ty' ∧ n = n' then some ([], body) else selectArm rest v
      | _ => selectArm rest v
    | .boolPat b =>
      match v with
      | .bool b' => if b = b' then some ([], body) else selectArm rest v
      | _ => selectArm rest v
    | .bind x => some ([(x, v)], body)

/-- One declared function: parameter names with their types, the return type,
    and the body. The runtime only reads the parameter names and the body; the
    types are used by the static typing judgment. -/
structure Func where
  params : List (Var × Ty)
  retTy : Ty
  body : Block

/-- A whole program: the function table, the entry index, and the call-depth
    limit that models T0005 (SPEC.md 11). -/
structure Program where
  funcs : List Func
  main : FuncId
  maxDepth : Nat

/-! ## Continuations, control and the store

    The control machine is CEK-style: `eval` reduces an expression, `exec` runs a
    statement, `resume` continues a statement continuation after a statement,
    `call` invokes a function, `ret` returns from one, and `trap`/`halt` are
    final. `Kont` frames are the continuation stack; frames that receive a
    value (`arithL`, `letBind`, ...) and frames that receive no value (`seq`,
    `regionExit`, ...) share one type. -/

/-- One continuation frame. Value frames receive the result of the expression
    under evaluation; statement frames are consumed by `resume`. -/
inductive Kont where
  /-- Nothing left: the delivered value is the final result. -/
  | done
  /-- End of a function body: an explicit `ret` discards the rest, and falling
      off the end returns unit in this core. -/
  | retMark
  /-- The value of a `call f(...);` statement is discarded. -/
  | discard (k : Kont)
  /-- Normal completion of a `region` block: drop the region and continue. -/
  | regionExit (k : Kont)
  /-- The body of a `while` finished: test the condition again. -/
  | loopBack (cond : Expr) (body : Block) (k : Kont)
  /-- The rest of a block after the current statement. -/
  | seq (rest : Block) (k : Kont)
  /-- Bind the value of a `let` initialiser. -/
  | letBind (x : Var) (ty : Ty) (k : Kont)
  /-- Store the value of a `set` initialiser. -/
  | setBind (x : Var) (k : Kont)
  /-- Branch on an `if` condition. -/
  | ifGuard (th el : Block) (k : Kont)
  /-- Branch on a `while` condition. -/
  | whileGuard (cond : Expr) (body : Block) (k : Kont)
  /-- Left operand evaluated; evaluate the right. -/
  | arithL (op : ArithOp) (ty : IntTy) (b : Expr) (k : Kont)
  /-- Right operand is a value; apply the operator. -/
  | arithR (op : ArithOp) (ty : IntTy) (a : Value) (k : Kont)
  /-- Operand of unary negation. -/
  | negK (ty : IntTy) (k : Kont)
  /-- Left comparison operand evaluated. -/
  | cmpL (op : CmpOp) (b : Expr) (k : Kont)
  /-- Right comparison operand is a value. -/
  | cmpR (op : CmpOp) (a : Value) (k : Kont)
  /-- Left operand of `and`. -/
  | andK (b : Expr) (k : Kont)
  /-- Left operand of `or`. -/
  | orK (b : Expr) (k : Kont)
  /-- Operand of `not`. -/
  | notK (k : Kont)
  /-- Call arguments: evaluated left to right, then invoked. -/
  | callArgs (f : FuncId) (done : List Value) (todo : List Expr) (k : Kont)
  /-- Array literal elements: evaluated left to right. -/
  | arrayElems (done : List Value) (todo : List Expr) (k : Kont)
  /-- Index expression of an access is being evaluated. -/
  | indexL (i : Expr) (k : Kont)
  /-- Array is a value; evaluate the index and check bounds. -/
  | indexR (a : Value) (k : Kont)
  /-- Select an arm of a `match`. -/
  | matchArms (arms : List (Pattern × Block)) (k : Kont)

/-- The control component of a configuration. -/
inductive Control where
  /-- Evaluate an expression and deliver its value to a continuation. -/
  | eval (e : Expr) (k : Kont)
  /-- Execute a statement. -/
  | exec (s : Stmt) (k : Kont)
  /-- Continue a statement continuation (no value). -/
  | resume (k : Kont)
  /-- Invoke a function with evaluated arguments. -/
  | call (f : FuncId) (args : List Value) (k : Kont)
  /-- Return a value from the current frame. -/
  | ret (v : Value)
  /-- A defined trap has been reached. -/
  | trap (t : Trap)
  /-- The program produced a final value. -/
  | halt (v : Value)

/-- `trap` and `halt` are final: no step applies. -/
def Control.isFinal : Control → Bool
  | .trap _ => true
  | .halt _ => true
  | _ => false

/-- A local binding: its value and the region depth at which it was declared.
    Region exit drops bindings declared deeper than the enclosing depth. -/
structure Binding where
  val : Value
  depth : Nat

/-- One active call: its local map, its current region depth, and the
    continuation to deliver the return value to in the caller. -/
structure Frame where
  locals : Var → Option Binding
  depth : Nat
  retK : Kont

/-- The store is a nonempty stack of call frames; the head is the current
    call. -/
structure Store where
  frames : List Frame

/-- A configuration is a store plus a control state. -/
structure Config where
  store : Store
  control : Control

/-! ## Store operations -/

/-- Drop bindings declared deeper than `d`. -/
def pruneLocals (locals : Var → Option Binding) (d : Nat) : Var → Option Binding :=
  fun x =>
    match locals x with
    | some b => if b.depth > d then none else some b
    | none => none

/-- A binding that survives pruning was declared at or above the new depth. -/
theorem pruneLocals_survives {locals : Var → Option Binding} {d : Nat} {x : Var}
    {b : Binding} (h : pruneLocals locals d x = some b) : b.depth ≤ d := by
  unfold pruneLocals at h
  cases hx : locals x with
  | none => simp [hx] at h
  | some old =>
    by_cases hdeep : old.depth > d
    · simp [hx, hdeep] at h
    · simp only [hx, if_neg hdeep, Option.some.injEq] at h
      subst h
      omega

/-- A frame is well formed when every binding is no deeper than the frame's
    region depth. -/
def Frame.WellFormed (f : Frame) : Prop :=
  ∀ x b, f.locals x = some b → b.depth ≤ f.depth

/-- Bind a value in a frame, replacing any binding of the same name. -/
def Frame.bind (f : Frame) (x : Var) (b : Binding) : Frame :=
  { f with locals := fun y => if y = x then some b else f.locals y }

/-- Enter a region: one level deeper. -/
def Frame.enterRegion (f : Frame) : Frame :=
  { f with depth := f.depth + 1 }

/-- Leave a region: one level shallower, and every binding declared inside is
    dropped (SPEC.md 5.3). The root level cannot be left. -/
def Frame.exitRegion (f : Frame) : Frame :=
  if f.depth = 0 then f
  else { f with depth := f.depth - 1, locals := pruneLocals f.locals (f.depth - 1) }

theorem Frame.bind_wellFormed {f : Frame} (h : f.WellFormed) {x : Var}
    {b : Binding} (hb : b.depth ≤ f.depth) : (f.bind x b).WellFormed := by
  intro y c hy
  unfold Frame.bind at hy
  by_cases hxy : y = x
  · subst hxy
    simp at hy
    cases hy
    exact hb
  · simp [hxy] at hy
    exact h y c hy

theorem Frame.enterRegion_wellFormed {f : Frame} (h : f.WellFormed) :
    f.enterRegion.WellFormed := by
  intro x b hb
  exact Nat.le_trans (h x b hb) (Nat.le_succ _)

theorem Frame.exitRegion_wellFormed {f : Frame} (h : f.WellFormed) :
    f.exitRegion.WellFormed := by
  by_cases hd : f.depth = 0
  · have hsame : f.exitRegion = f := by
      unfold Frame.exitRegion
      rw [if_pos hd]
    rw [hsame]
    exact h
  · have hexit : f.exitRegion =
        { f with depth := f.depth - 1, locals := pruneLocals f.locals (f.depth - 1) } := by
      unfold Frame.exitRegion
      rw [if_neg hd]
    rw [hexit]
    intro x b hb
    exact pruneLocals_survives hb

/-- Every frame of the stack is well formed. -/
def Store.WellFormed (st : Store) : Prop :=
  ∀ f ∈ st.frames, f.WellFormed

/-- Read a local from the current frame. -/
def Store.lookup (st : Store) (x : Var) : Option Binding :=
  match st.frames with
  | [] => none
  | f :: _ => f.locals x

/-- Region depth of the current frame. -/
def Store.depth (st : Store) : Nat :=
  match st.frames with
  | [] => 0
  | f :: _ => f.depth

/-- Write a local in the current frame. -/
def Store.bind (st : Store) (x : Var) (b : Binding) : Store :=
  match st.frames with
  | [] => st
  | f :: rest => { frames := f.bind x b :: rest }

/-- Overwrite an existing local; `none` when the name is unbound. -/
def Store.update (st : Store) (x : Var) (b : Binding) : Option Store :=
  match st.lookup x with
  | none => none
  | some _ => some (st.bind x b)

/-- Enter a region in the current frame. -/
def Store.enterRegion (st : Store) : Store :=
  match st.frames with
  | [] => st
  | f :: rest => { frames := f.enterRegion :: rest }

/-- Leave a region in the current frame, dropping its bindings. -/
def Store.exitRegion (st : Store) : Store :=
  match st.frames with
  | [] => st
  | f :: rest => { frames := f.exitRegion :: rest }

/-- Push a call frame with its parameters bound at depth 0; the return value
    goes to `retK` in the caller. -/
def Store.pushFrame (st : Store) (locals : Var → Option Binding) (retK : Kont) :
    Store :=
  { frames := { locals := locals, depth := 0, retK := retK } :: st.frames }

/-- Pop the current call frame, returning its continuation. -/
def Store.popFrame (st : Store) : Store × Kont :=
  match st.frames with
  | [] => (st, .done)
  | f :: rest => ({ frames := rest }, f.retK)

theorem Store.bind_wellFormed {st : Store} (h : st.WellFormed) {x : Var}
    {b : Binding} (hb : b.depth ≤ st.depth) : (st.bind x b).WellFormed := by
  intro f hf
  cases hs : st.frames with
  | nil => simp [Store.bind, hs] at hf
  | cons f0 rest =>
    simp only [Store.bind, hs, List.mem_cons] at hf
    unfold Store.WellFormed at h
    rw [hs] at h
    rcases hf with rfl | hf
    · exact Frame.bind_wellFormed (h f0 (List.mem_cons_self)) (by simpa [Store.depth, hs] using hb)
    · exact h f (List.mem_cons_of_mem f0 hf)

theorem Store.update_wellFormed {st st' : Store} (h : st.WellFormed) {x : Var}
    {b : Binding} (hb : b.depth ≤ st.depth) (hup : st.update x b = some st') :
    st'.WellFormed := by
  unfold Store.update at hup
  split at hup
  · cases hup
  · cases hup
    exact Store.bind_wellFormed h hb

theorem Store.enterRegion_wellFormed {st : Store} (h : st.WellFormed) :
    st.enterRegion.WellFormed := by
  intro f hf
  cases hs : st.frames with
  | nil => simp [Store.enterRegion, hs] at hf
  | cons f0 rest =>
    simp only [Store.enterRegion, hs, List.mem_cons] at hf
    unfold Store.WellFormed at h
    rw [hs] at h
    rcases hf with rfl | hf
    · exact Frame.enterRegion_wellFormed (h f0 (List.mem_cons_self))
    · exact h f (List.mem_cons_of_mem f0 hf)

theorem Store.exitRegion_wellFormed {st : Store} (h : st.WellFormed) :
    st.exitRegion.WellFormed := by
  intro f hf
  cases hs : st.frames with
  | nil => simp [Store.exitRegion, hs] at hf
  | cons f0 rest =>
    simp only [Store.exitRegion, hs, List.mem_cons] at hf
    unfold Store.WellFormed at h
    rw [hs] at h
    rcases hf with rfl | hf
    · exact Frame.exitRegion_wellFormed (h f0 (List.mem_cons_self))
    · exact h f (List.mem_cons_of_mem f0 hf)

theorem Store.pushFrame_wellFormed {st : Store} (h : st.WellFormed)
    {locals : Var → Option Binding} {retK : Kont}
    (hlocals : ∀ x b, locals x = some b → b.depth ≤ 0) :
    (st.pushFrame locals retK).WellFormed := by
  intro f hf
  unfold Store.pushFrame at hf
  simp only [List.mem_cons] at hf
  rcases hf with rfl | hf
  · intro x b hb
    exact hlocals x b hb
  · exact h f hf

theorem Store.popFrame_wellFormed {st : Store} (h : st.WellFormed) :
    st.popFrame.1.WellFormed := by
  unfold Store.popFrame
  split
  · exact h
  · rename_i f rest hframes
    intro g hg
    exact h g (by rw [hframes]; exact List.mem_cons_of_mem f hg)

/-! ## The step function -/

/-- Bind call arguments to parameter names in a fresh local map. Parameters
    live at depth 0 (the call's own region). -/
def bindParams : List (Var × Ty) → List Value → Var → Option Binding
  | [], _ => fun _ => none
  | _, [] => fun _ => none
  | (x, _) :: xs, v :: vs => fun y => if y = x then some ⟨v, 0⟩ else bindParams xs vs y

/-- Every parameter binding is at depth 0. -/
theorem bindParams_depth {params : List (Var × Ty)} {args : List Value} {y : Var}
    {b : Binding} (h : bindParams params args y = some b) : b.depth = 0 := by
  induction params generalizing args y b with
  | nil => simp [bindParams] at h
  | cons p ps ih =>
    obtain ⟨x, ty⟩ := p
    cases args with
    | nil => simp [bindParams] at h
    | cons v vs =>
      simp only [bindParams] at h
      by_cases hy : y = x
      · subst hy
        simp at h
        cases h
        rfl
      · simp [hy] at h
        exact ih h

/-- Start executing a block with continuation `k`. -/
def resumeBlock (rest : Block) (k : Kont) : Control :=
  match rest with
  | [] => .resume k
  | s :: tail => .exec s (.seq tail k)

/-- Deliver a value to a continuation frame. Administrative steps that would
    start evaluating a subexpression return an `eval` configuration instead of
    calling the evaluator, so this function recurses only on the continuation. -/
  def deliver (st : Store) (v : Value) : Kont → Option Config
    | .done => some ⟨st, .halt v⟩
    | .retMark => some ⟨st, .ret v⟩
    | .discard k => some ⟨st, .resume k⟩
    | .regionExit k => some ⟨st.exitRegion, .resume k⟩
    | .loopBack cond body k => some ⟨st, .exec (.whileE cond body) k⟩
    | .seq rest k => some ⟨st, resumeBlock rest k⟩
    | .letBind x _ k => some ⟨st.bind x ⟨v, st.depth⟩, .resume k⟩
    | .setBind x k =>
      match st.lookup x with
      | none => none
      | some b => some ⟨st.bind x ⟨v, b.depth⟩, .resume k⟩
    | .ifGuard th el k =>
      match v with
      | .bool true => some ⟨st, resumeBlock th k⟩
      | .bool false => some ⟨st, resumeBlock el k⟩
      | _ => none
    | .whileGuard cond body k =>
      match v with
      | .bool true => some ⟨st, resumeBlock body (.loopBack cond body k)⟩
      | .bool false => some ⟨st, .resume k⟩
      | _ => none
    | .arithL op ty b k => some ⟨st, .eval b (.arithR op ty v k)⟩
    | .arithR op ty a k =>
      match a, v with
      | .int _ x, .int _ y =>
        match evalArith op ty x y with
        | .ok r => deliver st (.int ty r) k
        | .trapped t => some ⟨st, .trap t⟩
      | _, _ => none
    | .negK ty k =>
      match v with
      | .int _ x =>
        match evalNeg ty x with
        | .ok r => deliver st (.int ty r) k
        | .trapped t => some ⟨st, .trap t⟩
      | _ => none
    | .cmpL op b k => some ⟨st, .eval b (.cmpR op v k)⟩
    | .cmpR op a k =>
      match evalCmp op a v with
      | some c => deliver st (.bool c) k
      | none => none
    | .andK b k =>
      match v with
      | .bool true => some ⟨st, .eval b k⟩
      | .bool false => deliver st (.bool false) k
      | _ => none
    | .orK b k =>
      match v with
      | .bool true => deliver st (.bool true) k
      | .bool false => some ⟨st, .eval b k⟩
      | _ => none
    | .notK k =>
      match v with
      | .bool b => deliver st (.bool (!b)) k
      | _ => none
    | .callArgs f done todo k =>
      match todo with
      | [] => some ⟨st, .call f (done ++ [v]) k⟩
      | e :: rest => some ⟨st, .eval e (.callArgs f (done ++ [v]) rest k)⟩
    | .arrayElems done todo k =>
      match todo with
      | [] => deliver st (.array (done ++ [v])) k
      | e :: rest => some ⟨st, .eval e (.arrayElems (done ++ [v]) rest k)⟩
    | .indexL i k => some ⟨st, .eval i (.indexR v k)⟩
    | .indexR a k =>
      match a, v with
      | .array elems, .int _ idx =>
        if h : 0 ≤ idx ∧ idx.toNat < elems.length then
          deliver st (elems[idx.toNat]'h.2) k
        else some ⟨st, .trap .bounds⟩
      | _, _ => none
    | .matchArms arms k =>
      match selectArm arms v with
      | none => none
      | some (binds, body) =>
        let st' := binds.foldl (fun s xv => s.bind xv.1 ⟨xv.2, s.depth⟩) st
        some ⟨st', resumeBlock body k⟩

  /-- One step of expression evaluation. -/
  def stepEval (st : Store) : Expr → Kont → Option Config
    | .litInt ty v, k => deliver st (.int ty v) k
    | .litBool b, k => deliver st (.bool b) k
    | .litUnit, k => deliver st .unit k
    | .var x, k =>
      match st.lookup x with
      | none => none
      | some b => deliver st b.val k
    | .arith op ty a b, k => some ⟨st, .eval a (.arithL op ty b k)⟩
    | .neg ty a, k => some ⟨st, .eval a (.negK ty k)⟩
    | .cmp op a b, k => some ⟨st, .eval a (.cmpL op b k)⟩
    | .and a b, k => some ⟨st, .eval a (.andK b k)⟩
    | .or a b, k => some ⟨st, .eval a (.orK b k)⟩
    | .not a, k => some ⟨st, .eval a (.notK k)⟩
    | .call f args, k =>
      match args with
      | [] => some ⟨st, .call f [] k⟩
      | e :: rest => some ⟨st, .eval e (.callArgs f [] rest k)⟩
    | .array elems, k =>
      match elems with
      | [] => deliver st (.array []) k
      | e :: rest => some ⟨st, .eval e (.arrayElems [] rest k)⟩
    | .index a i, k => some ⟨st, .eval a (.indexL i k)⟩

/-- One step of statement execution. -/
def stepExec (st : Store) : Stmt → Kont → Option Config
  | .letE x ty e, k => some ⟨st, .eval e (.letBind x ty k)⟩
  | .setE x e, k => some ⟨st, .eval e (.setBind x k)⟩
  | .ite c th el, k => some ⟨st, .eval c (.ifGuard th el k)⟩
  | .whileE c body, k => some ⟨st, .eval c (.whileGuard c body k)⟩
  | .ret e, _ => some ⟨st, .eval e .retMark⟩
  | .callS f args, k => some ⟨st, .eval (.call f args) (.discard k)⟩
  | .region body, k => some ⟨st.enterRegion, resumeBlock body (.regionExit k)⟩
  | .matchE scrut arms, k => some ⟨st, .eval scrut (.matchArms arms k)⟩

/-- One step of a statement continuation. -/
def stepResume (st : Store) : Kont → Option Config
  | .done => some ⟨st, .halt .unit⟩
  | .retMark => some ⟨st, .ret .unit⟩
  | .discard k => some ⟨st, .resume k⟩
  | .regionExit k => some ⟨st.exitRegion, .resume k⟩
  | .loopBack cond body k => some ⟨st, .exec (.whileE cond body) k⟩
  | .seq rest k => some ⟨st, resumeBlock rest k⟩
  | _ => none

/-- The small-step transition relation of Boofhead-0, as a function: `none`
    means the configuration is final (trap or halt) or stuck (an ill-typed or
    ill-formed configuration the type checker rejects). -/
def step (p : Program) (cfg : Config) : Option Config :=
  match cfg.control with
  | .eval e k => stepEval cfg.store e k
  | .exec s k => stepExec cfg.store s k
  | .resume k => stepResume cfg.store k
  | .call f args k =>
    match p.funcs[f]? with
    | none => none
    | some fn =>
      if fn.params.length = args.length then
        if p.maxDepth ≤ cfg.store.frames.length then
          some ⟨cfg.store, .trap .stack⟩
        else
          some ⟨cfg.store.pushFrame (bindParams fn.params args) k,
            resumeBlock fn.body .retMark⟩
      else none
  | .ret v =>
    match cfg.store.frames with
    | [] => some ⟨cfg.store, .halt v⟩
    | f :: rest => deliver { frames := rest } v f.retK
  | .trap _ => none
  | .halt _ => none

/-! ## Metatheory: determinism and store well-formedness -/

/-- The step relation is a function: a configuration has at most one
    successor. -/
theorem step_deterministic {p : Program} {cfg cfg₁ cfg₂ : Config}
    (h₁ : step p cfg = some cfg₁) (h₂ : step p cfg = some cfg₂) : cfg₁ = cfg₂ := by
  rw [h₁] at h₂
  cases h₂
  rfl

/-- A local read from a well-formed store is no deeper than the frame. -/
theorem Store.lookup_depth {st : Store} (h : st.WellFormed) {x : Var}
    {b : Binding} (hl : st.lookup x = some b) : b.depth ≤ st.depth := by
  cases hs : st.frames with
  | nil => simp [Store.lookup, hs] at hl
  | cons f rest =>
    simp only [Store.lookup, hs] at hl
    have hf : f.WellFormed := h f (by rw [hs]; exact List.mem_cons_self)
    have hdepth : st.depth = f.depth := by simp [Store.depth, hs]
    rw [hdepth]
    exact hf x b hl

/-- Binding a list of values at the current depth keeps the store well formed. -/
theorem fold_binds_wellFormed {st : Store} (h : st.WellFormed) :
    ∀ binds : List (Var × Value),
      (binds.foldl (fun s xv => s.bind xv.1 ⟨xv.2, s.depth⟩) st).WellFormed
  | [] => h
  | _ :: rest => by
    simp only [List.foldl_cons]
    exact fold_binds_wellFormed (Store.bind_wellFormed h (Nat.le_refl _)) rest

/-- Delivering a value to a continuation preserves store well-formedness. -/
theorem deliver_wellFormed {st : Store} (h : st.WellFormed) {v : Value}
    {k : Kont} {cfg : Config} (hd : deliver st v k = some cfg) :
    cfg.store.WellFormed := by
  induction k generalizing v cfg with
  | done =>
    simp only [deliver] at hd
    cases hd
    exact h
  | retMark =>
    simp only [deliver] at hd
    cases hd
    exact h
  | discard k ih =>
    simp only [deliver] at hd
    cases hd
    exact h
  | regionExit k ih =>
    simp only [deliver] at hd
    cases hd
    exact Store.exitRegion_wellFormed h
  | loopBack cond body k ih =>
    simp only [deliver] at hd
    cases hd
    exact h
  | seq rest k ih =>
    simp only [deliver] at hd
    cases hd
    exact h
  | letBind x ty k ih =>
    simp only [deliver] at hd
    cases hd
    exact Store.bind_wellFormed h (Nat.le_refl _)
  | setBind x k ih =>
    simp only [deliver] at hd
    split at hd
    · cases hd
    · rename_i b hlookup
      cases hd
      have hd' : b.depth ≤ st.depth := Store.lookup_depth h hlookup
      exact Store.bind_wellFormed h hd'
  | ifGuard th el k ih =>
    simp only [deliver] at hd
    split at hd
    · cases hd
      exact h
    · cases hd
      exact h
    · cases hd
  | whileGuard cond body k ih =>
    simp only [deliver] at hd
    split at hd
    · cases hd
      exact h
    · cases hd
      exact h
    · cases hd
  | arithL op ty b k ih =>
    simp only [deliver] at hd
    cases hd
    exact h
  | arithR op ty a k ih =>
    simp only [deliver] at hd
    split at hd
    · split at hd
      · exact ih hd
      · cases hd
        exact h
    · cases hd
  | negK ty k ih =>
    simp only [deliver] at hd
    split at hd
    · split at hd
      · exact ih hd
      · cases hd
        exact h
    · cases hd
  | cmpL op b k ih =>
    simp only [deliver] at hd
    cases hd
    exact h
  | cmpR op a k ih =>
    simp only [deliver] at hd
    split at hd
    · exact ih hd
    · cases hd
  | andK b k ih =>
    simp only [deliver] at hd
    split at hd
    · cases hd
      exact h
    · exact ih hd
    · cases hd
  | orK b k ih =>
    simp only [deliver] at hd
    split at hd
    · exact ih hd
    · cases hd
      exact h
    · cases hd
  | notK k ih =>
    simp only [deliver] at hd
    split at hd
    · exact ih hd
    · cases hd
  | callArgs f done todo k ih =>
    simp only [deliver] at hd
    split at hd
    · cases hd
      exact h
    · cases hd
      exact h
  | arrayElems done todo k ih =>
    simp only [deliver] at hd
    split at hd
    · exact ih hd
    · cases hd
      exact h
  | indexL i k ih =>
    simp only [deliver] at hd
    cases hd
    exact h
  | indexR a k ih =>
    simp only [deliver] at hd
    split at hd
    · split at hd
      · exact ih hd
      · cases hd
        exact h
    · cases hd
  | matchArms arms k ih =>
    simp only [deliver] at hd
    split at hd
    · cases hd
    · rename_i binds body hsel
      cases hd
      exact fold_binds_wellFormed h binds

/-- Expression evaluation preserves store well-formedness. -/
theorem stepEval_wellFormed {st : Store} (h : st.WellFormed) {e : Expr}
    {k : Kont} {cfg : Config} (hs : stepEval st e k = some cfg) :
    cfg.store.WellFormed := by
  cases e with
  | litInt | litBool | litUnit => exact deliver_wellFormed h hs
  | var x =>
    simp only [stepEval] at hs
    split at hs
    · cases hs
    · exact deliver_wellFormed h hs
  | arith | neg | cmp | and | or | not | index =>
    simp only [stepEval] at hs
    cases hs
    exact h
  | call f args =>
    simp only [stepEval] at hs
    split at hs <;> (cases hs; exact h)
  | array elems =>
    simp only [stepEval] at hs
    split at hs
    · exact deliver_wellFormed h hs
    · cases hs
      exact h

/-- Statement execution preserves store well-formedness. -/
theorem stepExec_wellFormed {st : Store} (h : st.WellFormed) {s : Stmt}
    {k : Kont} {cfg : Config} (hs : stepExec st s k = some cfg) :
    cfg.store.WellFormed := by
  cases s with
  | letE | setE | ite | whileE | ret | callS | matchE =>
    simp only [stepExec] at hs
    cases hs
    exact h
  | region body =>
    simp only [stepExec] at hs
    cases hs
    exact Store.enterRegion_wellFormed h

/-- Resuming a statement continuation preserves store well-formedness. -/
theorem stepResume_wellFormed {st : Store} (h : st.WellFormed) {k : Kont}
    {cfg : Config} (hs : stepResume st k = some cfg) :
    cfg.store.WellFormed := by
  cases k with
  | done | retMark | discard | loopBack | seq =>
    simp only [stepResume] at hs
    cases hs
    exact h
  | regionExit k =>
    simp only [stepResume] at hs
    cases hs
    exact Store.exitRegion_wellFormed h
  | _ => simp [stepResume] at hs

/-- Every step preserves the store invariant: each frame is well formed,
    every binding is no deeper than its frame's region depth. -/
theorem step_preserves_storeWellFormed {p : Program} {cfg cfg' : Config}
    (h : cfg.store.WellFormed) (hs : step p cfg = some cfg') :
    cfg'.store.WellFormed := by
  obtain ⟨st, c⟩ := cfg
  cases c with
  | eval e k => exact stepEval_wellFormed h hs
  | exec s k => exact stepExec_wellFormed h hs
  | resume k => exact stepResume_wellFormed h hs
  | call f args k =>
    simp only [step] at hs
    split at hs
    · cases hs
    · split at hs
      · split at hs
        · cases hs
          exact h
        · cases hs
          apply Store.pushFrame_wellFormed h
          intro x b hb
          simp [bindParams_depth hb]
      · cases hs
  | trap | halt => simp [step] at hs
  | ret v =>
    simp only [step] at hs
    split at hs
    · cases hs
      exact h
    · rename_i f rest hframes
      have hrest : Store.WellFormed { frames := rest } := by
        intro g hg
        exact h g (by rw [hframes]; exact List.mem_cons_of_mem f hg)
      exact deliver_wellFormed hrest hs

/-! ## Static typing and progress

    The typed subset is deliberately smaller than the machine: no calls and no
    `match`, so no whole-program signature or frame-stack invariant is needed.
    `HasType` types expressions, `BlockTyped`/`StmtTyped` type statements, and
    `KontVal`/`KontStmt` record what a continuation expects. `EnvMatch` connects
    the static environment to the runtime frame.

    The subset also assumes globally distinct variable ids: a `let` requires
    its name to be absent from the environment (`hfresh`), so a nested block
    cannot shadow an outer binding. Renaming makes this assumption free. -/

/-- Extend a type environment with one binding. -/
def extendEnv (Γ : Var → Option Ty) (x : Var) (T : Ty) : Var → Option Ty :=
  fun y => if y = x then some T else Γ y

@[simp] theorem extendEnv_same (Γ : Var → Option Ty) (x : Var) (T : Ty) :
    extendEnv Γ x T x = some T := by simp [extendEnv]

@[simp] theorem extendEnv_ne (Γ : Var → Option Ty) (x : Var) (T : Ty) {y : Var}
    (h : y ≠ x) : extendEnv Γ x T y = Γ y := by simp [extendEnv, h]

/-- `Γ'` extends `Γ`: every static binding survives. -/
def Extends (Γ' Γ : Var → Option Ty) : Prop :=
  ∀ x T, Γ x = some T → Γ' x = some T

theorem Extends.refl (Γ : Var → Option Ty) : Extends Γ Γ := fun _ _ h => h

theorem Extends.trans {Γ'' Γ' Γ : Var → Option Ty}
    (h1 : Extends Γ'' Γ') (h2 : Extends Γ' Γ) : Extends Γ'' Γ :=
  fun x T h => h1 x T (h2 x T h)

theorem Extends.extendEnv {Γ : Var → Option Ty} {x : Var} {T : Ty}
    (h : Γ x = none) : Extends (extendEnv Γ x T) Γ := by
  intro y U hy
  by_cases hyx : y = x
  · subst hyx
    rw [h] at hy
    cases hy
  · simp [extendEnv, hyx, hy]

/-- Expression typing for the core. Integer operands of one arithmetic node
    share the node's declared width (there are no implicit conversions,
    SPEC.md 6.5); comparisons require a supported operator on the operand
    type; indexing requires a `u64` index (SPEC.md 6.6).

    There is no `call` rule: calls are outside the typed-progress subset. -/
inductive HasType (Γ : Var → Option Ty) : Expr → Ty → Prop
  | litInt (ty : IntTy) (v : Int) (h : ty.inRange v = true) :
    HasType Γ (.litInt ty v) (.int ty)
  | litBool (b : Bool) : HasType Γ (.litBool b) .bool
  | litUnit : HasType Γ .litUnit .unit
  | var {x : Var} {T : Ty} (h : Γ x = some T) : HasType Γ (.var x) T
  | arith {op : ArithOp} {ty : IntTy} {a b : Expr} :
    HasType Γ a (.int ty) → HasType Γ b (.int ty) →
    HasType Γ (.arith op ty a b) (.int ty)
  | neg {ty : IntTy} {a : Expr} :
    HasType Γ a (.int ty) → HasType Γ (.neg ty a) (.int ty)
  | cmp {op : CmpOp} {T : Ty} {a b : Expr} :
    HasType Γ a T → HasType Γ b T → op.okFor T = true →
    HasType Γ (.cmp op a b) .bool
  | and {a b : Expr} : HasType Γ a .bool → HasType Γ b .bool →
    HasType Γ (.and a b) .bool
  | or {a b : Expr} : HasType Γ a .bool → HasType Γ b .bool →
    HasType Γ (.or a b) .bool
  | not {a : Expr} : HasType Γ a .bool → HasType Γ (.not a) .bool
  | array (elems : List Expr) (T : Ty) :
    (∀ e ∈ elems, HasType Γ e T) → HasType Γ (.array elems) (.array T)
  | index {a i : Expr} {T : Ty} :
    HasType Γ a (.array T) → HasType Γ i (.int .u64) → HasType Γ (.index a i) T

/-- Block typing: statements in order, with `let` extending the environment
    for the rest of the block. A block is typed under its entry environment;
    bindings declared inside do not escape it (SPEC.md 7.1). -/
inductive BlockTyped : (Var → Option Ty) → Block → Prop
  | nil {Γ : Var → Option Ty} : BlockTyped Γ []
  | letE {Γ : Var → Option Ty} {x : Var} {ty : Ty} {e : Expr} {rest : Block}
    (hfresh : Γ x = none) (he : HasType Γ e ty) :
    BlockTyped (extendEnv Γ x ty) rest → BlockTyped Γ (.letE x ty e :: rest)
  | setE {Γ : Var → Option Ty} {x : Var} {T : Ty} {e : Expr} {rest : Block} :
    Γ x = some T → HasType Γ e T → BlockTyped Γ rest →
    BlockTyped Γ (.setE x e :: rest)
  | ite {Γ : Var → Option Ty} {c : Expr} {th el rest : Block} :
    HasType Γ c .bool → BlockTyped Γ th → BlockTyped Γ el → BlockTyped Γ rest →
    BlockTyped Γ (.ite c th el :: rest)
  | whileE {Γ : Var → Option Ty} {c : Expr} {body rest : Block} :
    HasType Γ c .bool → BlockTyped Γ body → BlockTyped Γ rest →
    BlockTyped Γ (.whileE c body :: rest)
  | ret {Γ : Var → Option Ty} {e : Expr} {T : Ty} {rest : Block} :
    HasType Γ e T → BlockTyped Γ rest → BlockTyped Γ (.ret e :: rest)
  | region {Γ : Var → Option Ty} {body rest : Block} :
    BlockTyped Γ body → BlockTyped Γ rest → BlockTyped Γ (.region body :: rest)

/-- Statement typing (the machine's `exec` form). -/
inductive StmtTyped (Γ : Var → Option Ty) : Stmt → Prop
  | letE {x : Var} {ty : Ty} {e : Expr} (hfresh : Γ x = none) (he : HasType Γ e ty) :
    StmtTyped Γ (.letE x ty e)
  | setE {x : Var} {T : Ty} {e : Expr} (hx : Γ x = some T) (he : HasType Γ e T) :
    StmtTyped Γ (.setE x e)
  | ite {c : Expr} {th el : Block} (hc : HasType Γ c .bool)
    (hth : BlockTyped Γ th) (hel : BlockTyped Γ el) : StmtTyped Γ (.ite c th el)
  | whileE {c : Expr} {body : Block} (hc : HasType Γ c .bool)
    (hbody : BlockTyped Γ body) : StmtTyped Γ (.whileE c body)
  | ret {e : Expr} {T : Ty} (he : HasType Γ e T) : StmtTyped Γ (.ret e)
  | region {body : Block} (hbody : BlockTyped Γ body) : StmtTyped Γ (.region body)

/-- Statement-continuation typing: what `resume` may be handed. -/
inductive KontStmt (Γ : Var → Option Ty) : Kont → Prop
  | done : KontStmt Γ .done
  | retMark : KontStmt Γ .retMark
  | discard {k : Kont} : KontStmt Γ k → KontStmt Γ (.discard k)
  | regionExit {k : Kont} : KontStmt Γ k → KontStmt Γ (.regionExit k)
  | loopBack {cond : Expr} {body : Block} {k : Kont} :
    HasType Γ cond .bool → BlockTyped Γ body → KontStmt Γ k →
    KontStmt Γ (.loopBack cond body k)
  | seq {rest : Block} {k : Kont} :
    BlockTyped Γ rest → KontStmt Γ k → KontStmt Γ (.seq rest k)

/-- Value-continuation typing: what `deliver` may be handed, indexed by the
    type of the delivered value. -/
inductive KontVal (Γ : Var → Option Ty) : Kont → Ty → Prop
  | done {T : Ty} : KontVal Γ .done T
  | retMark {T : Ty} : KontVal Γ .retMark T
  | discard {k : Kont} : KontStmt Γ k → KontVal Γ (.discard k) T
  | letBind {x : Var} {ty : Ty} {k : Kont} {T : Ty} :
    T = ty → KontStmt (extendEnv Γ x ty) k → KontVal Γ (.letBind x ty k) T
  | setBind {x : Var} {k : Kont} {T : Ty} :
    Γ x = some T → KontStmt Γ k → KontVal Γ (.setBind x k) T
  | ifGuard {th el : Block} {k : Kont} :
    BlockTyped Γ th → BlockTyped Γ el → KontStmt Γ k →
    KontVal Γ (.ifGuard th el k) .bool
  | whileGuard {cond : Expr} {body : Block} {k : Kont} :
    BlockTyped Γ body → KontStmt Γ k → KontVal Γ (.whileGuard cond body k) .bool
  | arithL {op : ArithOp} {ty : IntTy} {b : Expr} {k : Kont} :
    HasType Γ b (.int ty) → KontVal Γ k (.int ty) →
    KontVal Γ (.arithL op ty b k) (.int ty)
  | arithR (op : ArithOp) (ty : IntTy) (a : Value) (k : Kont) :
    Value.HasType a (.int ty) → KontVal Γ k (.int ty) →
    KontVal Γ (.arithR op ty a k) (.int ty)
  | negK (ty : IntTy) (k : Kont) :
    KontVal Γ k (.int ty) → KontVal Γ (.negK ty k) (.int ty)
  | cmpL {op : CmpOp} {b : Expr} {k : Kont} {T : Ty} :
    HasType Γ b T → op.okFor T = true → KontVal Γ k .bool →
    KontVal Γ (.cmpL op b k) T
  | cmpR {op : CmpOp} {a : Value} {k : Kont} {T : Ty} :
    Value.HasType a T → op.okFor T = true → KontVal Γ k .bool →
    KontVal Γ (.cmpR op a k) T
  | andK {b : Expr} {k : Kont} :
    HasType Γ b .bool → KontVal Γ k .bool → KontVal Γ (.andK b k) .bool
  | orK {b : Expr} {k : Kont} :
    HasType Γ b .bool → KontVal Γ k .bool → KontVal Γ (.orK b k) .bool
  | notK {k : Kont} : KontVal Γ k .bool → KontVal Γ (.notK k) .bool
  | arrayElems (done : List Value) (todo : List Expr) (k : Kont) (T : Ty) :
    (∀ v ∈ done, Value.HasType v T) → (∀ e ∈ todo, HasType Γ e T) →
    KontVal Γ k (.array T) → KontVal Γ (.arrayElems done todo k) T
  | indexL {i : Expr} {k : Kont} {T : Ty} :
    HasType Γ i (.int .u64) → KontVal Γ k T → KontVal Γ (.indexL i k) (.array T)
  | indexR {a : Value} {k : Kont} {T : Ty} :
    Value.HasType a (.array T) → KontVal Γ k T → KontVal Γ (.indexR a k) (.int .u64)

/-- The static environment is realized by the current runtime frame: each
    typed variable has a live binding whose value inhabits its type. -/
def EnvMatch (Γ : Var → Option Ty) (st : Store) : Prop :=
  match st.frames with
  | [] => False
  | f :: _ => ∀ x T, Γ x = some T → ∃ b, f.locals x = some b ∧ Value.HasType b.val T

/-- Well-typed configurations of the typed subset. -/
inductive ConfigTyped (st : Store) : Control → Prop
  | eval {Γ : Var → Option Ty} {e : Expr} {k : Kont} {T : Ty} :
    EnvMatch Γ st → HasType Γ e T → KontVal Γ k T → ConfigTyped st (.eval e k)
  | exec {Γ : Var → Option Ty} {s : Stmt} {k : Kont} :
    EnvMatch Γ st → StmtTyped Γ s → KontStmt Γ k → ConfigTyped st (.exec s k)
  | resume {Γ : Var → Option Ty} {k : Kont} :
    EnvMatch Γ st → KontStmt Γ k → ConfigTyped st (.resume k)
  | ret {Γ : Var → Option Ty} (v : Value) (T : Ty) (f : Frame) :
    EnvMatch Γ st → st.frames = [f] → f.retK = .done → Value.HasType v T →
    ConfigTyped st (.ret v)

/-! ### Progress -/

/-- A static binding is realized by a runtime local of the same type. -/
theorem EnvMatch.lookup {Γ : Var → Option Ty} {st : Store} {x : Var} {T : Ty}
    (h : EnvMatch Γ st) (hx : Γ x = some T) :
    ∃ b, st.lookup x = some b ∧ Value.HasType b.val T := by
  cases hframes : st.frames with
  | nil => simp [EnvMatch, hframes] at h
  | cons f rest =>
    simp only [EnvMatch, hframes] at h
    obtain ⟨b, hb, hbty⟩ := h x T hx
    exact ⟨b, by simp [Store.lookup, hframes, hb], hbty⟩

/-- A `set` continuation accepts any value once its target is bound. -/
theorem deliver_setBind_some {st : Store} {v : Value} {x : Var} {k : Kont}
    {b : Binding} (hb : st.lookup x = some b) :
    ∃ cfg, deliver st v (.setBind x k) = some cfg :=
  ⟨⟨st.bind x ⟨v, b.depth⟩, .resume k⟩, by simp [deliver, hb]⟩

/-- Delivering a well-typed value to a well-typed continuation takes a step.
    Recursive deliveries are on the continuation, and administrative steps
    return an `eval` configuration, so this does not depend on expression
    progress. -/
theorem deliver_progress {st : Store} {Γ : Var → Option Ty} {v : Value}
    {k : Kont} {T : Ty} (henv : EnvMatch Γ st) (hk : KontVal Γ k T)
    (hv : Value.HasType v T) : ∃ cfg, deliver st v k = some cfg := by
  induction hk generalizing v with
  | done => exact ⟨_, rfl⟩
  | retMark => exact ⟨_, rfl⟩
  | discard _ => exact ⟨_, rfl⟩
  | letBind _ _ => exact ⟨_, rfl⟩
  | setBind hx _ =>
    obtain ⟨b, hb, _⟩ := EnvMatch.lookup henv hx
    exact deliver_setBind_some hb
  | ifGuard _ _ _ =>
    cases hv with
    | bool b =>
      cases b <;> exact ⟨_, rfl⟩
  | whileGuard _ _ =>
    cases hv with
    | bool b =>
      cases b <;> exact ⟨_, rfl⟩
  | arithL _ _ => exact ⟨_, rfl⟩
  | arithR op ty a k' ha hk ih =>
    cases ha with
    | int _ aval _ =>
      cases hv with
      | int _ vval _ =>
        simp only [deliver]
        cases hstep : evalArith op ty aval vval with
        | ok r =>
          exact ih (v := .int ty r) (Value.HasType.int ty r (evalArith_ok_inRange hstep))
        | trapped t => exact ⟨_, rfl⟩
  | negK ty k' hk ih =>
    cases hv with
    | int _ vval _ =>
      simp only [deliver]
      cases hstep : evalNeg ty vval with
      | ok r =>
        exact ih (v := .int ty r) (Value.HasType.int ty r (evalNeg_ok_inRange hstep))
      | trapped t => exact ⟨_, rfl⟩
  | cmpL _ _ _ => exact ⟨_, rfl⟩
  | cmpR ha hok hk ih =>
    obtain ⟨c, hc⟩ := evalCmp_isSome hok ha hv
    cases ha with
    | int _ _ _ =>
      cases hv with
      | int _ _ _ =>
        simp only [deliver, hc]
        exact ih (Value.HasType.bool c)
    | bool _ =>
      cases hv with
      | bool _ =>
        simp only [deliver, hc]
        exact ih (Value.HasType.bool c)
    | unit =>
      cases hv with
      | unit =>
        simp only [deliver, hc]
        exact ih (Value.HasType.bool c)
    | array _ _ _ =>
      cases hv with
      | array _ _ _ =>
        rw [CmpOp.okFor_array] at hok
        cases hok
  | andK _ hk ih =>
    cases hv with
    | bool b =>
      cases b
      · simp only [deliver]
        exact ih (Value.HasType.bool false)
      · simp only [deliver]
        exact ⟨_, rfl⟩
  | orK _ hk ih =>
    cases hv with
    | bool b =>
      cases b
      · simp only [deliver]
        exact ⟨_, rfl⟩
      · simp only [deliver]
        exact ih (Value.HasType.bool true)
  | notK hk ih =>
    cases hv with
    | bool b =>
      simp only [deliver]
      exact ih (Value.HasType.bool (!b))
  | arrayElems done todo k' T hdone htodo hk ih =>
    cases todo with
    | nil =>
      simp only [deliver]
      apply ih
      exact Value.HasType.array T (done ++ [v]) (by
        intro x hx
        rcases List.mem_append.mp hx with h | h
        · exact hdone x h
        · simp only [List.mem_singleton] at h
          subst h
          exact hv)
    | cons e rest => exact ⟨_, rfl⟩
  | indexL _ _ => exact ⟨_, rfl⟩
  | indexR ha hk ih =>
    cases ha with
    | array T vs hall =>
      cases hv with
      | int ity idx hrange =>
        simp only [deliver]
        split
        · rename_i hbounds
          apply ih
          exact hall _ (List.getElem_mem hbounds.2)
        · exact ⟨_, rfl⟩

/-- Evaluating a well-typed expression against a matching environment takes a
    step, for any well-typed continuation. -/
theorem stepEval_progress {st : Store} {Γ : Var → Option Ty} {e : Expr}
    {T : Ty} {k : Kont} (henv : EnvMatch Γ st) (he : HasType Γ e T)
    (hk : KontVal Γ k T) : ∃ cfg, stepEval st e k = some cfg := by
  induction he with
  | litInt ty v hrange => exact deliver_progress henv hk (Value.HasType.int ty v hrange)
  | litBool b => exact deliver_progress henv hk (Value.HasType.bool b)
  | litUnit => exact deliver_progress henv hk Value.HasType.unit
  | var hx =>
    obtain ⟨b, hb, hbty⟩ := EnvMatch.lookup henv hx
    simp only [stepEval, hb]
    exact deliver_progress henv hk hbty
  | arith _ _ => exact ⟨_, rfl⟩
  | neg _ => exact ⟨_, rfl⟩
  | cmp _ _ _ => exact ⟨_, rfl⟩
  | and _ _ => exact ⟨_, rfl⟩
  | or _ _ => exact ⟨_, rfl⟩
  | not _ => exact ⟨_, rfl⟩
  | array elems T hmem =>
    cases elems with
    | nil => exact deliver_progress henv hk (Value.HasType.array T [] (by simp))
    | cons e rest => exact ⟨_, rfl⟩
  | index _ _ => exact ⟨_, rfl⟩

/-- Executing a well-typed statement takes a step. -/
theorem stepExec_progress {st : Store} {Γ : Var → Option Ty} {s : Stmt}
    {k : Kont} (hs : StmtTyped Γ s) : ∃ cfg, stepExec st s k = some cfg := by
  cases hs with
  | letE _ _ => exact ⟨_, rfl⟩
  | setE _ _ => exact ⟨_, rfl⟩
  | ite _ _ _ => exact ⟨_, rfl⟩
  | whileE _ _ => exact ⟨_, rfl⟩
  | ret _ => exact ⟨_, rfl⟩
  | region _ => exact ⟨_, rfl⟩

/-- Resuming a well-typed statement continuation takes a step. -/
theorem stepResume_progress {st : Store} {Γ : Var → Option Ty} {k : Kont}
    (hk : KontStmt Γ k) : ∃ cfg, stepResume st k = some cfg := by
  cases hk with
  | done => exact ⟨_, rfl⟩
  | retMark => exact ⟨_, rfl⟩
  | discard _ => exact ⟨_, rfl⟩
  | regionExit _ => exact ⟨_, rfl⟩
  | loopBack _ _ _ => exact ⟨_, rfl⟩
  | seq _ _ => exact ⟨_, rfl⟩

/-- Progress for the typed subset: every well-typed configuration takes a step,
    and the step may land in a defined trap (T0001, T0002, T0003, T0005 or
    T0006) but never in an undefined stuck state.

    The subset excludes calls and `match`, assumes globally distinct variable
    ids, and models only scalar and array values; see the file header. -/
theorem progress {p : Program} {st : Store} {c : Control}
    (h : ConfigTyped st c) : ∃ cfg, step p ⟨st, c⟩ = some cfg := by
  cases h with
  | eval henv he hk => exact stepEval_progress henv he hk
  | exec _ hs _ => exact stepExec_progress hs
  | resume _ hk => exact stepResume_progress hk
  | ret v _ f _ hframes hret _ =>
    cases st with
    | mk frames =>
      simp only at hframes
      subst hframes
      exact ⟨⟨{ frames := [] }, .halt v⟩, by simp [step, hret, deliver]⟩


/-! ## Trap and store lemmas

    These pin the exact trap results and the region-exit lifetime rule, so a
    change to a guard or to pruning fails a named theorem. -/

/-- Division and remainder by zero trap T0003 at every width. -/
theorem div_zero_traps (ty : IntTy) (a : Int) :
    evalArith .div ty a 0 = .trapped .divzero ∧
    evalArith .rem ty a 0 = .trapped .divzero := by
  constructor <;> rfl

/-- `min / -1` and `min % -1` trap T0003 for every signed width: the exact
    quotient is not representable. -/
theorem min_div_neg_one_traps (ty : IntTy) (hs : ty.signed = true) :
    evalArith .div ty ty.lo (-1) = .trapped .divzero ∧
    evalArith .rem ty ty.lo (-1) = .trapped .divzero := by
  have hguard : ty.signed = true ∧ ty.lo = ty.lo ∧ (-1 : Int) = -1 := ⟨hs, rfl, rfl⟩
  constructor <;> simp [evalArith, hguard]

/-- A shift amount at or beyond the operand width traps T0006 for `<<` and
    `>>` at every width. -/
theorem shift_width_traps (ty : IntTy) (a b : Int) (hb : (ty.width : Int) ≤ b) :
    evalArith .shl ty a b = .trapped .shift ∧
    evalArith .shr ty a b = .trapped .shift := by
  have h : ¬ (0 ≤ b ∧ b < (ty.width : Int)) := by omega
  constructor <;> simp [evalArith, h]

/-- A negative shift amount also traps T0006. -/
theorem shift_negative_traps (ty : IntTy) (a b : Int) (hb : b < 0) :
    evalArith .shl ty a b = .trapped .shift ∧
    evalArith .shr ty a b = .trapped .shift := by
  have h : ¬ (0 ≤ b ∧ b < (ty.width : Int)) := by omega
  constructor <;> simp [evalArith, h]

/-- A successful left shift is in range at the operand width: it wraps. -/
theorem shl_inRange {ty : IntTy} {a b r : Int} (h : evalArith .shl ty a b = .ok r) :
    ty.inRange r = true :=
  evalArith_ok_inRange h

/-- An out-of-bounds index traps T0001, whatever the continuation. -/
theorem index_out_of_bounds_traps {st : Store} {k : Kont} {elems : List Value}
    {idx : Int} (h : ¬ (0 ≤ idx ∧ idx.toNat < elems.length)) :
    deliver st (.int .u64 idx) (.indexR (.array elems) k) =
      some ⟨st, .trap .bounds⟩ := by
  simp only [deliver]
  split
  · rename_i hb
    exact absurd hb h
  · rfl

/-- An in-bounds index delivers the selected element. -/
theorem index_in_bounds_delivers {st : Store} {k : Kont} {elems : List Value}
    {idx : Int} (h : 0 ≤ idx ∧ idx.toNat < elems.length) :
    deliver st (.int .u64 idx) (.indexR (.array elems) k) =
      deliver st (elems[idx.toNat]'h.2) k := by
  simp only [deliver]
  rw [dif_pos h]

/-- A call at the depth limit traps T0005 before pushing a frame. -/
theorem call_depth_traps {p : Program} {st : Store} {f : FuncId} {args : List Value}
    {k : Kont} {fn : Func} (hfn : p.funcs[f]? = some fn)
    (hlen : fn.params.length = args.length)
    (hdeep : p.maxDepth ≤ st.frames.length) :
    step p ⟨st, .call f args k⟩ = some ⟨st, .trap .stack⟩ := by
  simp [step, hfn, hlen, hdeep]

/-- Region exit drops a binding declared inside the region. -/
theorem region_exit_drops_deep_binding {st : Store} {f : Frame} {rest : List Frame}
    (hframes : st.frames = f :: rest) {x : Var} {v : Value} {d : Nat}
    (hdepth : f.depth = d + 1) (hb : f.locals x = some ⟨v, d + 1⟩) :
    (st.exitRegion).lookup x = none := by
  simp [Store.exitRegion, Store.lookup, hframes, Frame.exitRegion, hdepth,
    pruneLocals, hb]

/-- Region exit keeps a binding declared outside the region. -/
theorem region_exit_keeps_shallow_binding {st : Store} {f : Frame} {rest : List Frame}
    (hframes : st.frames = f :: rest) {x : Var} {v : Value} {d : Nat}
    (hdepth : f.depth = d + 1) (hb : f.locals x = some ⟨v, d⟩) :
    (st.exitRegion).lookup x = some ⟨v, d⟩ := by
  simp [Store.exitRegion, Store.lookup, hframes, Frame.exitRegion, hdepth,
    pruneLocals, hb]

/-- A return with the root continuation halts with the returned value. -/
theorem root_return_halts {p : Program} {st : Store} {f : Frame} {v : Value}
    (hframes : st.frames = [f]) (hret : f.retK = .done) :
    step p ⟨st, .ret v⟩ = some ⟨{ frames := [] }, .halt v⟩ := by
  cases st with
  | mk frames =>
    simp only at hframes
    subst hframes
    simp [step, hret, deliver]

