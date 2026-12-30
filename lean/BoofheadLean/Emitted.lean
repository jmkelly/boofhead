/- Reflected model for a clearly specified subset of Boofhead's emitted C.

   `tools/lean_check.py` compiles selected Boofhead programs with the checked-in
   `./boofhead` compiler, reads the emitted C, and generates Lean definitions
   from the scalar/checked-arithmetic/bounds/loop subset of the emitted program
   functions. This module defines the target language, its executable semantics
   and the static theorems that the generated module instantiates.

   The generated facts are:
   - `runFunc` on the reflected straight-line program from
     `corpus/traps/overflow/main.bh` reaches trap T0002 (overflow);
   - every reflected explicit bounds check from `corpus/traps/bounds/main.bh`
     guards its access with the `>=` trap condition, so the continued path has
     index < len;
   - the reflected loop of `examples/sum.bh` validates as `SumMachine` and, for
     every input slice whose prefix sums fit i64 and whose length is below
     2^64, returns the exact sum without a bounds trap or overflow.

   Model boundary and assumptions (stated here and in `lean/README.md`):
   - The translator accepts only the explicitly listed emitted-C subset;
     unsupported shapes raise a translation error rather than being guessed.
   - Opaque runtime calls, stack instrumentation (`boofhead_enter`/
     `boofhead_leave`), `memset` and other ignored statements are no-ops in the
     scalar model: they are assumed not to change reflected scalar bindings
     and not to trap before the reflected statements finish. Runtime traps
     such as OOM/allocation failure, the byte stack guard, scheduler effects
     and vec runtime side effects are therefore outside this scalar subset's
     theorems; call depth is modelled separately by `enterFunc`.
   - The abstract vec shape machine tracks only length/capacity/released, not
     element data or the real C runtime; the real Vec C bodies are covered
     separately by `BoofheadLean.VecRuntime`.
   - The string-scan, task-stack and float theorems are models of the emitted
     calls/guards, not proofs of the C helper implementations; the sum theorem
     requires length < 2^64 and i64-fitting prefix sums. -/
namespace BoofheadLean.Emitted

set_option linter.unusedSimpArgs false

/- Scalar types and checked arithmetic -/

inductive Ty where
  | i8 | i16 | i32 | i64 | u8 | u16 | u32 | u64
  deriving DecidableEq, Repr

def Ty.lo : Ty → Int
  | .i8 => -128
  | .i16 => -32768
  | .i32 => -2147483648
  | .i64 => -9223372036854775808
  | _ => 0

def Ty.hi : Ty → Int
  | .i8 => 127
  | .i16 => 32767
  | .i32 => 2147483647
  | .i64 => 9223372036854775807
  | .u8 => 255
  | .u16 => 65535
  | .u32 => 4294967295
  | .u64 => 18446744073709551615

/-- Bit width of the type; the T0006 shift guard compares the amount to this. -/
def Ty.width : Ty → Nat
  | .i8 => 8
  | .i16 => 16
  | .i32 => 32
  | .i64 => 64
  | .u8 => 8
  | .u16 => 16
  | .u32 => 32
  | .u64 => 64

def Ty.signed : Ty → Bool
  | .i8 => true
  | .i16 => true
  | .i32 => true
  | .i64 => true
  | _ => false

def inRange (ty : Ty) (v : Int) : Bool :=
  decide (ty.lo ≤ v ∧ v ≤ ty.hi)

inductive Trap where
  | overflow
  | bounds
  | divzero
  | shift
  | unbound
  | explicit
  | stack
  | stuck
  deriving DecidableEq, Repr

inductive EvalResult (α : Type) where
  | ok (v : α)
  | trapped (t : Trap)
  deriving DecidableEq, Repr

inductive ArithOp where
  | add
  | sub
  | mul
  | div
  | rem
  | shl
  | shr
  deriving DecidableEq, Repr

/-- The T0003 guard, mirroring the emitted runtime helpers (selfhost/runtime_text.bh):
    for signed types both `div` and `rem` trap on a zero divisor and on `MIN / -1`
    (the signed `boofhead_rem` carries the identical `a == MINV && b == -1` check,
    before the C `%`); for unsigned types only a zero divisor traps. -/
def divModTrap (ty : Ty) (a b : Int) : Bool :=
  decide (b = 0 ∨ (ty.signed = true ∧ a = ty.lo ∧ b = -1))

/-- The sign-bit value `2^(width-1)` for signed types, `2^width` otherwise:
    the threshold above which a bit pattern is negative. -/
def Ty.cut : Ty → Int
  | .i8 => 128
  | .i16 => 32768
  | .i32 => 2147483648
  | .i64 => 9223372036854775808
  | .u8 => 256
  | .u16 => 65536
  | .u32 => 4294967296
  | .u64 => 18446744073709551616

/-- The span subtracted when a pattern is negative: `2^width` for signed
    types (so the result lands in `[lo, 0)`), `0` for unsigned. -/
def Ty.base : Ty → Int
  | .i8 => 256
  | .i16 => 65536
  | .i32 => 4294967296
  | .i64 => 18446744073709551616
  | _ => 0

/-- Reinterpret the low `ty.width` bits of `v` as a `ty` value: reduce modulo
    `2^width` (result in `[0, 2^width)`), then fold a negative pattern down by
    `ty.base`. This is the model's version of the emitted cast back to the C
    type after an unsigned shift (selfhost/codegen.bh: `<<` shifts the
    unsigned reinterpretation, then casts). -/
def wrapToTy (ty : Ty) (v : Int) : Int :=
  let r := v % (2 : Int) ^ ty.width
  if ty.cut ≤ r then r - ty.base else r

/-- `<<`: amount outside `[0, width)` traps T0006 (the emitted guard casts the
    amount to `uint64_t`, so a negative amount traps as a huge one); otherwise
    the mathematical shift wrapped to the type width (shifts never trap
    overflow in Boofhead). -/
def evalShiftLeft (ty : Ty) (a b : Int) : EvalResult Int :=
  if 0 ≤ b ∧ b < (ty.width : Int) then .ok (wrapToTy ty (a * (2 : Int) ^ b.toNat))
  else .trapped .shift

/-- `>>`: amount outside `[0, width)` traps T0006; otherwise floor division by
    `2^b`. For signed values C's arithmetic `>>` on two's complement is exactly
    floor division, which is Lean's `Int` `/` (`ediv`) and `Int.shiftRight`
    (see `shr_eq_shiftRight`); for unsigned values (nonnegative here) floor and
    logical shift coincide. -/
def evalShiftRight (ty : Ty) (a b : Int) : EvalResult Int :=
  if 0 ≤ b ∧ b < (ty.width : Int) then .ok (a / (2 : Int) ^ b.toNat)
  else .trapped .shift

def evalArith (op : ArithOp) (ty : Ty) (a b : Int) : EvalResult Int :=
  match op with
  | .add => if inRange ty (a + b) then .ok (a + b) else .trapped .overflow
  | .sub => if inRange ty (a - b) then .ok (a - b) else .trapped .overflow
  | .mul => if inRange ty (a * b) then .ok (a * b) else .trapped .overflow
  | .div =>
      if divModTrap ty a b then .trapped .divzero
      else if inRange ty (a.tdiv b) then .ok (a.tdiv b) else .trapped .overflow
  | .rem =>
      if divModTrap ty a b then .trapped .divzero
      else if inRange ty (a.tmod b) then .ok (a.tmod b) else .trapped .overflow
  | .shl => evalShiftLeft ty a b
  | .shr => evalShiftRight ty a b

/-- `math.abs` for a signed type: the magnitude is checked against the type
    range, so the minimum value (`-2^(width-1)`, whose negation is not
    representable) traps T0002 instead of wrapping. Unsigned values are
    nonnegative and unchanged. -/
def evalAbs (ty : Ty) (v : Int) : EvalResult Int :=
  let a := if v < 0 then -v else v
  if inRange ty a then .ok a else .trapped .overflow

/- Expressions and statements of the supported emitted-C subset -/

inductive Cmp where
  | lt | le | gt | ge | eq | ne
  deriving DecidableEq, Repr

def Cmp.holds (c : Cmp) (a b : Int) : Bool :=
  match c with
  | .lt => decide (a < b)
  | .le => decide (a ≤ b)
  | .gt => decide (a > b)
  | .ge => decide (a ≥ b)
  | .eq => decide (a = b)
  | .ne => decide (a ≠ b)

def Cmp.holdsNat (c : Cmp) (a b : Nat) : Bool :=
  match c with
  | .lt => decide (a < b)
  | .le => decide (a ≤ b)
  | .gt => decide (a > b)
  | .ge => decide (a ≥ b)
  | .eq => decide (a = b)
  | .ne => decide (a ≠ b)

def Cmp.firesNat (c : Cmp) (index len : Nat) : Bool :=
  match c with
  | .lt => decide (index < len)
  | .le => decide (index ≤ len)
  | .gt => decide (index > len)
  | .ge => decide (index ≥ len)
  | .eq => decide (index = len)
  | .ne => decide (index ≠ len)

inductive Expr where
  | lit (n : Int)
  | var (id : Nat)
  | len (slice : Nat)
  | load (slice : Nat) (idx : Expr) (ty : Ty)
  | arith (op : ArithOp) (ty : Ty) (a b : Expr)
  | abs (ty : Ty) (e : Expr)
  | cmp (c : Cmp) (a b : Expr)
  | vecLen (vec : Nat)
  | vecLoad (vec : Nat) (idx : Expr) (ty : Ty)
  deriving DecidableEq, Repr

inductive Stmt where
  | decl (id : Nat) (e : Expr)
  | assign (id : Nat) (e : Expr)
  | guardTrap (cond : Expr) (trap : Trap)
  | whileLoop (pre : List Stmt) (cond : Expr) (body : List Stmt)
  /-- A direct call: invoke function `fn` with `arg`, bind its return value to
      `result`. `fn` indexes the enclosing `Program`'s function table. -/
  | call (fn : Nat) (arg : Expr) (result : Nat)
  | ret (e : Expr)
  | vecDecl (id : Nat) (cap : Nat)
  | vecPush (id : Nat)
  | vecRelease (id : Nat)
  deriving Repr

/-- One emitted function: its (optional) parameter variable id and body. -/
structure Func where
  param : Option Nat
  body : List Stmt
  deriving Repr

/-- A small table of emitted functions plus the entry function index. -/
structure Program where
  funcs : List Func
  main : Nat
  deriving Repr

def exprEq (a b : Expr) : Bool := decide (a = b)

mutual
  def stmtEq : Stmt → Stmt → Bool
    | .decl i e, .decl j f => i == j && exprEq e f
    | .assign i e, .assign j f => i == j && exprEq e f
    | .guardTrap c t, .guardTrap d u => exprEq c d && t == u
    | .whileLoop p c b, .whileLoop q d e =>
      stmtListEq p q && exprEq c d && stmtListEq b e
    | .call f a r, .call g b s => f == g && exprEq a b && r == s
    | .ret e, .ret f => exprEq e f
    | .vecDecl i c, .vecDecl j d => i == j && c == d
    | .vecPush i, .vecPush j => i == j
    | .vecRelease i, .vecRelease j => i == j
    | _, _ => false
  def stmtListEq : List Stmt → List Stmt → Bool
    | [], [] => true
    | x :: xs, y :: ys => stmtEq x y && stmtListEq xs ys
    | _, _ => false
end

abbrev Env := Nat → Option Int
abbrev Slices := Nat → List Int

def emptyEnv : Env := fun _ => none
def emptySlices : Slices := fun _ => []

def setVar (env : Env) (id : Nat) (v : Int) : Env :=
  fun x => if x = id then some v else env x

@[simp] theorem setVar_same (env : Env) (id : Nat) (v : Int) :
    setVar env id v id = some v := by
  simp [setVar]

@[simp] theorem setVar_ne (env : Env) (id : Nat) (v : Int) {w : Nat} (h : w ≠ id) :
    setVar env id v w = env w := by
  simp [setVar, h]

/- Abstract vector shape for the reflected vec operations.

   The bridge tracks only what the emitted bounds guard reads: the live length,
   the capacity and whether the handle was released. Element values are not
   modelled, so a successful indexed load yields an unconstrained `0`; the
   theorems here are about the guard and the shape, not the data. -/

structure VecEntry where
  len : Nat
  cap : Nat
  released : Bool
  deriving DecidableEq, Repr

abbrev Vecs := Nat → Option VecEntry

def emptyVecs : Vecs := fun _ => none

def setVec (vecs : Vecs) (id : Nat) (v : VecEntry) : Vecs :=
  fun x => if x = id then some v else vecs x

/-- `vec.with_cap n`: an empty, live vector with capacity `n`. -/
def VecEntry.fresh (cap : Nat) : VecEntry :=
  { len := 0, cap := cap, released := false }

/-- `vec.push`: one more element. The capacity grows only when the old one is
    too small, which is the runtime's reallocation-on-growth shape. A released
    handle is left unchanged; the emitted program never pushes one. -/
def VecEntry.push (e : VecEntry) : VecEntry :=
  if e.released then e else { e with len := e.len + 1, cap := max e.cap (e.len + 1) }

/-- `vec.release`: the handle is no longer live. -/
def VecEntry.release (e : VecEntry) : VecEntry :=
  { e with released := true }

theorem withCap_len (cap : Nat) : (VecEntry.fresh cap).len = 0 := rfl

theorem push_len_of_not_released {e : VecEntry} (h : e.released = false) :
    e.push.len = e.len + 1 := by
  simp [VecEntry.push, h]

/-- One push into a fresh vector leaves exactly one element. -/
theorem push_fresh_len (cap : Nat) : (VecEntry.fresh cap).push.len = 1 := by
  simp [VecEntry.fresh, VecEntry.push]

theorem release_marks {e : VecEntry} : e.release.released = true := rfl

/-- The emitted `index >= len` guard fires exactly on the out-of-range side. -/
theorem ge_guard_fires {index len : Int} (h : len ≤ index) :
    Cmp.holds .ge index len = true := by
  simp only [Cmp.holds, decide_eq_true_eq]
  exact h

def loadList (xs : List Int) (idx : Int) : EvalResult Int :=
  if h : 0 ≤ idx ∧ idx.toNat < xs.length then
    .ok (xs[idx.toNat]'(h.2))
  else
    .trapped .bounds

/-- Reflection state: scalar bindings and the abstract vector shapes. -/
structure State where
  env : Env
  vecs : Vecs

def emptyState : State := { env := emptyEnv, vecs := emptyVecs }

/-- Length of a live vector; a missing or released handle is unbound. -/
def vecLenOf (vecs : Vecs) (id : Nat) : EvalResult Nat :=
  match vecs id with
  | some e => if e.released then .trapped .unbound else .ok e.len
  | none => .trapped .unbound

def evalExpr (st : State) (slices : Slices) : Expr → EvalResult Int
  | .lit n => .ok n
  | .var id =>
    match st.env id with
    | some v => .ok v
    | none => .trapped .unbound
  | .len s => .ok (Int.ofNat (slices s).length)
  | .load s idx _ =>
    match evalExpr st slices idx with
    | .trapped t => .trapped t
    | .ok i =>
      let xs := slices s
      if h : 0 ≤ i ∧ i.toNat < xs.length then
        .ok (xs[i.toNat]'(h.2))
      else .trapped .bounds
  | .arith op ty a b =>
    match evalExpr st slices a with
    | .trapped t => .trapped t
    | .ok x =>
      match evalExpr st slices b with
      | .trapped t => .trapped t
      | .ok y => evalArith op ty x y
  | .abs ty e =>
    match evalExpr st slices e with
    | .trapped t => .trapped t
    | .ok v => evalAbs ty v
  | .cmp c a b =>
    match evalExpr st slices a with
    | .trapped t => .trapped t
    | .ok x =>
      match evalExpr st slices b with
      | .trapped t => .trapped t
      | .ok y => .ok (if Cmp.holds c x y then 1 else 0)
  | .vecLen id =>
    match vecLenOf st.vecs id with
    | .ok n => .ok (Int.ofNat n)
    | .trapped t => .trapped t
  | .vecLoad id idx _ =>
    match evalExpr st slices idx with
    | .trapped t => .trapped t
    | .ok i =>
      match st.vecs id with
      | some e =>
        if e.released then .trapped .unbound
        else if 0 ≤ i ∧ i.toNat < e.len then .ok 0
        else .trapped .bounds
      | none => .trapped .unbound

inductive BlockOutcome where
  | normal (st : State)
  | returned (v : Int)
  | trapped (t : Trap)
  | stuck

inductive Outcome where
  | returned (v : Int)
  | trapped (t : Trap)
  | stuck
  deriving DecidableEq, Repr

/-- Straight-line execution of the reflected statements, including the abstract
    vec shape machine (`with_cap`, `push`, `release`). Loops are validated
    separately as a SumMachine; encountering one here is `stuck`. -/
def execStmts (slices : Slices) (st : State) : List Stmt → BlockOutcome
  | [] => .normal st
  | .decl id e :: rest =>
    match evalExpr st slices e with
    | .ok v => execStmts slices { st with env := setVar st.env id v } rest
    | .trapped t => .trapped t
  | .assign id e :: rest =>
    match evalExpr st slices e with
    | .ok v => execStmts slices { st with env := setVar st.env id v } rest
    | .trapped t => .trapped t
  | .guardTrap cond trap :: rest =>
    match evalExpr st slices cond with
    | .ok v => if v ≠ 0 then .trapped trap else execStmts slices st rest
    | .trapped t => .trapped t
  | .whileLoop _ _ _ :: _ => .stuck
  | .call _ _ _ :: _ => .stuck
  | .ret e :: _ =>
    match evalExpr st slices e with
    | .ok v => .returned v
    | .trapped t => .trapped t
  | .vecDecl id cap :: rest =>
    execStmts slices { st with vecs := setVec st.vecs id (.fresh cap) } rest
  | .vecPush id :: rest =>
    match st.vecs id with
    | some e => execStmts slices { st with vecs := setVec st.vecs id e.push } rest
    | none => .trapped .unbound
  | .vecRelease id :: rest =>
    match st.vecs id with
    | some e => execStmts slices { st with vecs := setVec st.vecs id e.release } rest
    | none => .trapped .unbound

def runFunc (slices : Slices) (f : Func) : Outcome :=
  match execStmts slices emptyState f.body with
  | .returned v => .returned v
  | .trapped t => .trapped t
  | .normal _ => .stuck
  | .stuck => .stuck

/- Small-table call semantics with the runtime's stack guard.

   `enterFunc p limit slices depth arg f` models `boofhead_enter` at the top of
   `f`: the emitted runtime checks `boofhead_call_depth >= boofhead_stack_limit`
   (BOOFHEAD_STACK_LIMIT, 4000) and jumps to the T0005 stack-exhausted trap
   before incrementing the depth. `depth` is the number of active frames, so a
   body runs at `depth + 1` and a call inside it enters its callee at `depth`.
   A callee runs in a fresh environment with its parameter bound to `arg`; only
   its return value flows back, into the caller's `result` variable. -/

def bindParam (env : Env) : Option Nat → Int → Env
  | some id, v => setVar env id v
  | none, _ => env

/- Call semantics with the runtime's stack guard.

   `enterFunc p limit slices depth arg f` models `boofhead_enter` at the top of
   `f`: the emitted runtime checks `boofhead_call_depth >= boofhead_stack_limit`
   (BOOFHEAD_STACK_LIMIT, 4000) and jumps to the T0005 stack-exhausted trap
   before incrementing the depth. `depth` is the number of active frames, so a
   body runs at `depth + 1` and a call inside it enters its callee at `depth`.
   A callee runs in a fresh environment with its parameter bound to `arg`; only
   its return value flows back, into the caller's `result` variable.

   Each entered frame costs one unit of fuel, so `runProgram` supplies
   `limit + 1` and the guard at depth `limit` is reached before fuel runs out.

   `execCallStmts` takes the call handler as a parameter, so it recurses only on
   the statement list and `enterFunc` recurses only on fuel: both are structural,
   which keeps the kernel reduction of the reflected proofs small. -/
def execCallStmts (onCall : Nat → Int → Outcome) (slices : Slices) (st : State) :
    List Stmt → BlockOutcome
  | [] => .normal st
  | .decl id e :: rest =>
    match evalExpr st slices e with
    | .ok v => execCallStmts onCall slices { st with env := setVar st.env id v } rest
    | .trapped t => .trapped t
  | .assign id e :: rest =>
    match evalExpr st slices e with
    | .ok v => execCallStmts onCall slices { st with env := setVar st.env id v } rest
    | .trapped t => .trapped t
  | .guardTrap cond trap :: rest =>
    match evalExpr st slices cond with
    | .ok v => if v ≠ 0 then .trapped trap else execCallStmts onCall slices st rest
    | .trapped t => .trapped t
  | .whileLoop _ _ _ :: _ => .stuck
  | .call fn arg result :: rest =>
    match evalExpr st slices arg with
    | .trapped t => .trapped t
    | .ok v =>
      match onCall fn v with
      | .returned rv =>
        execCallStmts onCall slices { st with env := setVar st.env result rv } rest
      | .trapped t => .trapped t
      | .stuck => .stuck
  | .ret e :: _ =>
    match evalExpr st slices e with
    | .ok v => .returned v
    | .trapped t => .trapped t
  | .vecDecl id cap :: rest =>
    execCallStmts onCall slices { st with vecs := setVec st.vecs id (.fresh cap) } rest
  | .vecPush id :: rest =>
    match st.vecs id with
    | some e => execCallStmts onCall slices { st with vecs := setVec st.vecs id e.push } rest
    | none => .trapped .unbound
  | .vecRelease id :: rest =>
    match st.vecs id with
    | some e => execCallStmts onCall slices { st with vecs := setVec st.vecs id e.release } rest
    | none => .trapped .unbound

def enterFunc (p : Program) (limit : Nat) (slices : Slices) (depth : Nat)
    (arg : Int) (f : Func) : Nat → Outcome
  | 0 => .stuck
  | fuel + 1 =>
    if depth ≥ limit then .trapped .stack
    else
      match execCallStmts
          (fun fn v =>
            match p.funcs[fn]? with
            | none => .stuck
            | some callee => enterFunc p limit slices (depth + 1) v callee fuel)
          slices { emptyState with env := bindParam emptyEnv f.param arg } f.body with
      | .returned v => .returned v
      | .trapped t => .trapped t
      | .normal _ => .stuck
      | .stuck => .stuck

/-- Entry runs the main function at depth 0 with `limit + 1` fuel. -/
def runProgram (limit : Nat) (slices : Slices) (p : Program) : Outcome :=
  match p.funcs[p.main]? with
  | none => .stuck
  | some f => enterFunc p limit slices 0 0 f (limit + 1)

/-- Generic recursion-to-the-guard induction: if one step keeps the argument
    within u64 and descends one frame, and the guard traps at the limit, then
    every start at or below the limit traps. -/
theorem step_reaches_limit (step : Nat → Nat → Outcome) (limit : Nat)
    (hstep : ∀ d n, d < limit → n + (limit - d) < 18446744073709551616 →
      step d n = step (d + 1) (n + 1))
    (hbase : ∀ n, step limit n = .trapped .stack) :
    ∀ k d n, limit - d = k → d ≤ limit →
      n + (limit - d) < 18446744073709551616 → step d n = .trapped .stack := by
  intro k
  induction k with
  | zero =>
    intro d n hk hd _
    have : d = limit := by omega
    subst this
    exact hbase n
  | succ k ih =>
    intro d n hk hd hn
    have hlt : d < limit := by omega
    rw [hstep d n hlt hn]
    have hk' : limit - (d + 1) = k := by omega
    have hn' : n + 1 + (limit - (d + 1)) < 18446744073709551616 := by omega
    exact ih (d + 1) (n + 1) hk' (by omega) hn'

/- Explicit bounds-check sites reflected from emitted C -/

structure BoundsSite where
  cmp : Cmp
  guarded : Bool
  sameIndex : Bool
  sameLen : Bool
  deriving DecidableEq, Repr

def BoundsSite.safe (b : BoundsSite) : Bool :=
  b.guarded && b.sameIndex && b.sameLen && (b.cmp == .ge)

/-- If the emitted guard is `if (index >= len) boofhead_bounds(...)` and the
    access uses the same index and length, a continued execution has
    index < len. -/
theorem bounds_site_sound {b : BoundsSite} (hsafe : b.safe = true)
    {index len : Nat} (continues : Cmp.firesNat b.cmp index len = false) :
    index < len := by
  simp only [BoundsSite.safe, Bool.and_eq_true, beq_iff_eq] at hsafe
  obtain ⟨⟨⟨_, _⟩, _⟩, hcmp⟩ := hsafe
  rw [hcmp] at continues
  simp only [Cmp.firesNat, decide_eq_false_iff_not, Nat.not_le] at continues
  exact continues

/-- The conjunction of all reflected sites being safe. -/
def allBoundsSitesSafe (sites : List BoundsSite) : Bool :=
  sites.all BoundsSite.safe

theorem all_bounds_sites_sound {sites : List BoundsSite}
    (hs : allBoundsSitesSafe sites = true) {b : BoundsSite}
    (hmem : b ∈ sites) : b.safe = true := by
  simpa [allBoundsSitesSafe, List.all_eq_true] using (List.all_eq_true.mp hs) b hmem

/- Runtime string scan helper (`str.scan`, T0001)

   The helper is emitted by `emit_str_scan_fn` in selfhost/runtime_text.bh:

     uint64_t boofhead_str_scan(boofhead_str s, uint64_t from, uint64_t end,
                                uint8_t stop, const char *f, int l, int c) {
         const uint8_t *p;
         if (from > end || end > s.len) boofhead_bounds(end, s.len, f, l, c);
         if (from == end) return end;
         p = memchr(s.data + from, stop, (size_t)(end - from));
         return p ? (uint64_t)(p - s.data) : end;
     }

   The model below is of that guard and scan, not of the C implementation.
   tools/lean_check.py reflects the actual `boofhead_str_scan` call arguments
   (string length, from, end, stop) out of the emitted program so the
   generated theorem is about the emitted call, not hand-copied numbers. -/

/-- One emitted `boofhead_str_scan` call. `len` is the length of the string
    value passed as the first argument (resolved through the emitted literal
    and aliases); `from`, `end` and `stop` are the remaining arguments. The
    file/line/column arguments do not affect the bounds decision. -/
structure StrScanCall where
  len : Nat
  start : Nat
  stopAt : Nat
  stop : Int
  deriving DecidableEq, Repr

/-- The helper's guard `from > end || end > s.len`, as a pass condition.
    `true` means both comparisons hold and scanning may start. -/
def StrScanCall.inBounds (c : StrScanCall) : Bool :=
  decide (c.start ≤ c.stopAt) && decide (c.stopAt ≤ c.len)

/-- Bounded `memchr(data + from, stop, end - from)`, with `end - from` as fuel:
    the first index in `[from, end)` holding `stop`, or `end`. -/
def scanAux (data : List Int) (stop : Int) (stopAt : Nat) : Nat → Nat → Nat
  | 0, _ => stopAt
  | fuel + 1, start =>
    if h : start < stopAt ∧ start < data.length then
      if data[start]'(h.2) = stop then start
      else scanAux data stop stopAt fuel (start + 1)
    else stopAt

def scanIndex (data : List Int) (stop : Int) (start stopAt : Nat) : Nat :=
  scanAux data stop stopAt (stopAt - start) start

inductive StrScanOutcome where
  | trapped (t : Trap)
  | returned (v : Nat)
  deriving DecidableEq, Repr

/-- Executable model of `boofhead_str_scan`. The bounds guard runs first, so a
    failing guard traps T0001 before `memchr` is reached. -/
def runStrScan (c : StrScanCall) (data : List Int) : StrScanOutcome :=
  if c.inBounds then
    if c.start = c.stopAt then .returned c.stopAt
    else .returned (scanIndex data c.stop c.start c.stopAt)
  else .trapped .bounds

theorem str_scan_inBounds_iff (c : StrScanCall) :
    c.inBounds = true ↔ c.start ≤ c.stopAt ∧ c.stopAt ≤ c.len := by
  simp [StrScanCall.inBounds]

/-- The guard precedes the scan: if `end` exceeds the string length then the
    helper traps `.bounds` for every string contents. This is a theorem about
    the model above, not a proof of the C helper. -/
theorem str_scan_end_gt_len_traps (c : StrScanCall) (data : List Int)
    (h : c.len < c.stopAt) : runStrScan c data = .trapped .bounds := by
  have hle : ¬ c.stopAt ≤ c.len := by omega
  have hb : c.inBounds = false := by
    simp [StrScanCall.inBounds, hle]
  simp [runStrScan, hb]

/-- Symmetrically, `from` beyond `end` traps `.bounds` before scanning. -/
theorem str_scan_from_gt_end_traps (c : StrScanCall) (data : List Int)
    (h : c.stopAt < c.start) : runStrScan c data = .trapped .bounds := by
  have hle : ¬ c.start ≤ c.stopAt := by omega
  have hb : c.inBounds = false := by
    simp [StrScanCall.inBounds, hle]
  simp [runStrScan, hb]

/- Sum loop translation validation and semantics -/

structure SumMachine where
  slice : Nat
  accVar : Nat
  idxVar : Nat
  condIdxVar : Nat
  condLenVar : Nat
  condCmp : Cmp
  accLeftVar : Nat
  loadIdxVar : Nat
  loadElemVar : Nat
  loadTy : Ty
  accRightVar : Nat
  accOp : ArithOp
  accTy : Ty
  idxLeftVar : Nat
  idxRightVar : Nat
  idxOp : ArithOp
  idxTy : Ty
  idxStep : Int
  retCopyVar : Nat
  accInit : Int
  idxInit : Int
  deriving DecidableEq, Repr

def cmpExpr (c : Cmp) (x y : Expr) : Expr :=
  match c with
  | .lt => .cmp .lt x y
  | .le => .cmp .le x y
  | .gt => .cmp .gt x y
  | .ge => .cmp .ge x y
  | .eq => .cmp .eq x y
  | .ne => .cmp .ne x y

def arithExpr (op : ArithOp) (ty : Ty) (x y : Expr) : Expr :=
  .arith op ty x y

/-- Exact translation validation: the reflected AST is the expected statement
    list with the machine's extracted variable ids, expressions, types and
    operators. -/
def validateSumTranslation (f : Func) (m : SumMachine) : Bool :=
  stmtListEq f.body
    [ .decl m.accVar (.lit m.accInit),
      .decl m.idxVar (.lit m.idxInit),
      .whileLoop
        [ .decl m.condIdxVar (.var m.idxVar),
          .decl m.condLenVar (.len m.slice) ]
        (cmpExpr m.condCmp (.var m.condIdxVar) (.var m.condLenVar))
        [ .decl m.accLeftVar (.var m.accVar),
          .decl m.loadIdxVar (.var m.idxVar),
          .decl m.loadElemVar (.load m.slice (.var m.loadIdxVar) m.loadTy),
          .assign m.accVar
            (arithExpr m.accOp m.accTy (.var m.accLeftVar) (.var m.loadElemVar)),
          .decl m.idxLeftVar (.var m.idxVar),
          .decl m.idxRightVar (.lit m.idxStep),
          .assign m.idxVar
            (arithExpr m.idxOp m.idxTy (.var m.idxLeftVar) (.var m.idxRightVar)) ],
      .decl m.retCopyVar (.var m.accVar),
      .ret (.var m.retCopyVar) ]

def SumMachine.Valid (m : SumMachine) : Bool :=
  decide (m.condCmp = .lt) &&
  decide (m.accOp = .add) &&
  decide (m.accTy = .i64) &&
  decide (m.loadTy = .i64) &&
  decide (m.idxOp = .add) &&
  decide (m.idxTy = .u64) &&
  decide (m.idxStep = 1) &&
  decide (m.accInit = 0) &&
  decide (m.idxInit = 0)

def sumInt : List Int → Int
  | [] => 0
  | x :: xs => x + sumInt xs

/-- Every prefix sum of the slice fits in an i64. -/
def PrefixesFit (xs : List Int) : Prop :=
  ∀ k, k ≤ xs.length → inRange .i64 (sumInt (xs.take k)) = true

def sumMachineLoop (m : SumMachine) (xs : List Int) :
    Nat → Int → Nat → Outcome
  | 0, _, _ => .trapped .stuck
  | fuel + 1, acc, idx =>
    if m.condCmp.holdsNat idx xs.length then
      match xs[idx]? with
      | none => .trapped .bounds
      | some elem =>
        match evalArith m.accOp m.accTy acc elem with
        | .trapped t => .trapped t
        | .ok acc' =>
          match evalArith m.idxOp m.idxTy (Int.ofNat idx) m.idxStep with
          | .trapped t => .trapped t
          | .ok idxInt =>
            if 0 ≤ idxInt then
              sumMachineLoop m xs fuel acc' idxInt.toNat
            else .trapped .overflow
    else .returned acc

def runSumMachine (m : SumMachine) (xs : List Int) : Outcome :=
  sumMachineLoop m xs (xs.length + 2) m.accInit m.idxInit.toNat

private theorem sumInt_take_succ (xs : List Int) (n : Nat) (h : n < xs.length) :
    sumInt (xs.take (n + 1)) = sumInt (xs.take n) + xs[n]'h := by
  induction xs generalizing n with
  | nil => cases h
  | cons x rest ih =>
    cases n with
    | zero => simp [List.take, sumInt]
    | succ m =>
      simp only [List.length_cons, Nat.succ_lt_succ_iff] at h
      simp [List.take, sumInt, ih m h, Int.add_assoc]

private theorem sumInt_take_length (xs : List Int) : sumInt (xs.take xs.length) = sumInt xs := by
  induction xs with
  | nil => rfl
  | cons x rest ih =>
    simp [List.take, sumInt, ih]

private theorem inRange_u64_ofNat {n : Nat} (hlen : n < 18446744073709551616) :
    inRange .u64 (n : Int) = true := by
  unfold inRange Ty.lo Ty.hi
  have hnonneg : (0 : Int) ≤ (n : Int) := Int.natCast_nonneg n
  have hle : (n : Int) ≤ (18446744073709551615 : Int) := by omega
  simp [hnonneg, hle]

private theorem sumMachineLoop_correct (m : SumMachine)
    (hcond : m.condCmp = .lt)
    (haccOp : m.accOp = .add) (haccTy : m.accTy = .i64)
    (hidxOp : m.idxOp = .add) (hidxTy : m.idxTy = .u64)
    (hidxStep : m.idxStep = 1)
    (xs : List Int) (hlen : xs.length < 18446744073709551616)
    (hfit : PrefixesFit xs) :
    ∀ (fuel : Nat) (acc : Int) (idx : Nat),
      idx ≤ xs.length →
      acc = sumInt (xs.take idx) →
      xs.length - idx < fuel →
      sumMachineLoop m xs fuel acc idx = .returned (sumInt xs) := by
  intro fuel
  induction fuel with
  | zero =>
    intro acc idx _ _ hfuel
    omega
  | succ f ih =>
    intro acc idx hidxLe hacc hfuel
    by_cases hlt : idx < xs.length
    · have hcondTrue : m.condCmp.holdsNat idx xs.length = true := by
        rw [hcond]
        simp [Cmp.holdsNat, hlt]
      have hload : xs[idx]? = some (xs[idx]'hlt) :=
        List.getElem?_eq_getElem hlt
      have hsumNext := sumInt_take_succ xs idx hlt
      have hfitNext := hfit (idx + 1) (by omega)
      have haccAdd : evalArith m.accOp m.accTy acc (xs[idx]'hlt) =
          .ok (sumInt (xs.take (idx + 1))) := by
        unfold evalArith
        have hr : acc + (xs[idx]'hlt) = sumInt (xs.take (idx + 1)) := by
          rw [hsumNext, ← hacc]
        rw [haccOp, haccTy]
        rw [hr]
        simp [hfitNext]
      have hidxNext : evalArith m.idxOp m.idxTy (idx : Int) m.idxStep =
          .ok ((idx + 1 : Nat) : Int) := by
        have hcast : (idx : Int) + 1 = ((idx + 1 : Nat) : Int) := by simp
        have hrange : inRange m.idxTy ((idx : Int) + 1) = true := by
          rw [hidxTy, hcast]
          apply inRange_u64_ofNat
          omega
        rw [hcast] at hrange
        simp only [evalArith, hidxOp, hidxStep, hcast, hrange, if_true]
      have hnonneg : (0 : Int) ≤ ((idx + 1 : Nat) : Int) := Int.natCast_nonneg _
      have htoNat : (((idx + 1 : Nat) : Int)).toNat = idx + 1 := by simp
      simp [sumMachineLoop, hcondTrue, hload, haccAdd, hidxNext,
        hnonneg, htoNat]
      apply ih
      · omega
      · rfl
      · omega
    · have hidxEq : idx = xs.length := by omega
      have hcondFalse : m.condCmp.holdsNat idx xs.length = false := by
        rw [hcond]
        simp [Cmp.holdsNat, hlt]
      simp [sumMachineLoop, hcondFalse]
      have hsum : sumInt (xs.take idx) = sumInt xs := by
        rw [hidxEq, sumInt_take_length]
      rw [hacc, hsum]

/-- Soundness of the reflected `examples/sum.bh` loop: a validated SumMachine
    on a slice of length below 2^64 whose prefix sums all fit i64 returns the
    exact sum, with no bounds trap and no overflow. -/
theorem sumMachine_sound (m : SumMachine) (hvalid : SumMachine.Valid m = true)
    (xs : List Int) (hlen : xs.length < 18446744073709551616)
    (hfit : PrefixesFit xs) :
    runSumMachine m xs = .returned (sumInt xs) := by
  simp only [SumMachine.Valid, Bool.and_eq_true, decide_eq_true_eq] at hvalid
  obtain ⟨⟨⟨⟨⟨⟨⟨⟨hcond, haccOp⟩, haccTy⟩, _⟩, hidxOp⟩, hidxTy⟩, hidxStep⟩,
    haccInit⟩, hidxInit⟩ := hvalid
  have hidxInitNat : m.idxInit.toNat = 0 := by rw [hidxInit]; rfl
  unfold runSumMachine
  rw [haccInit, hidxInitNat]
  exact sumMachineLoop_correct m hcond haccOp haccTy hidxOp hidxTy hidxStep
    xs hlen hfit (xs.length + 2) 0 0 (by omega) (by simp [sumInt]) (by omega)

/- Trapping division, remainder, and shifts (T0003, T0006) -/

theorem div_rem_zero_trap (ty : Ty) (a : Int) :
    evalArith .div ty a 0 = .trapped .divzero ∧
    evalArith .rem ty a 0 = .trapped .divzero := by
  constructor <;> rfl

theorem divModTrap_eq_false {ty : Ty} {a b : Int} (h : divModTrap ty a b = false) :
    b ≠ 0 ∧ ¬(ty.signed = true ∧ a = ty.lo ∧ b = -1) := by
  simp only [divModTrap, decide_eq_false_iff_not, not_or] at h
  exact ⟨h.1, h.2⟩

/-- Both `/` and `%` trap on `MIN / -1` for a signed type, matching the emitted
    runtime, which checks it before the C operation for div and rem alike. -/
theorem div_rem_min_neg_one_trap (ty : Ty) (hs : ty.signed = true) :
    evalArith .div ty ty.lo (-1) = .trapped .divzero ∧
    evalArith .rem ty ty.lo (-1) = .trapped .divzero := by
  have ht : divModTrap ty ty.lo (-1) = true := by
    simp [divModTrap, hs]
  simp [evalArith, ht]

theorem i64_min_div_neg_one_trap :
    evalArith .div .i64 (-9223372036854775808) (-1) = .trapped .divzero ∧
    evalArith .rem .i64 (-9223372036854775808) (-1) = .trapped .divzero :=
  div_rem_min_neg_one_trap .i64 rfl

/-- Without the `MIN / -1` guard the quotient would be out of range (it is
    `hi + 1`), which is why the runtime traps instead of computing it. -/
theorem min_div_neg_one_out_of_range (ty : Ty) (hs : ty.signed = true) :
    inRange ty (ty.lo.tdiv (-1)) = false := by
  have hneg : ty.lo.tdiv (-1) = -ty.lo := by
    rw [Int.tdiv_neg, Int.tdiv_one]
  rw [hneg]
  cases ty <;> simp_all [Ty.lo, Ty.hi, inRange, Ty.signed]

theorem i64_min_div_neg_one_needs_trap :
    divModTrap .i64 (-9223372036854775808) (-1) = true ∧
    inRange .i64 ((-9223372036854775808).tdiv (-1)) = false := by
  constructor <;> decide

/-- Unsigned types have no `MIN / -1` case: `0 / -1` is checked, not trapped. -/
theorem u64_zero_div_neg_one_ok :
    evalArith .div .u64 0 (-1) = .ok 0 ∧ evalArith .rem .u64 0 (-1) = .ok 0 := by
  constructor <;> decide

theorem tdiv_tmod_identity (a b : Int) : a = b * (a.tdiv b) + a.tmod b := by
  rw [Int.mul_tdiv_add_tmod]

theorem div_identity_under_guard (a b : Int) (h : divModTrap .i64 a b = false) :
    b ≠ 0 ∧ a = b * (a.tdiv b) + a.tmod b :=
  ⟨(divModTrap_eq_false h).1, tdiv_tmod_identity a b⟩

theorem div_ok_value (ty : Ty) (a b : Int) (hne : divModTrap ty a b = false)
    (h : inRange ty (a.tdiv b) = true) : evalArith .div ty a b = .ok (a.tdiv b) := by
  simp [evalArith, hne, h]

theorem rem_ok_value (ty : Ty) (a b : Int) (hne : divModTrap ty a b = false)
    (h : inRange ty (a.tmod b) = true) : evalArith .rem ty a b = .ok (a.tmod b) := by
  simp [evalArith, hne, h]

/-- A truncating remainder takes the dividend's sign. -/
theorem tmod_sign (a b : Int) :
    (0 ≤ a → 0 ≤ a.tmod b) ∧ (a ≤ 0 → a.tmod b ≤ 0) := by
  refine ⟨fun ha => Int.tmod_nonneg b ha, fun ha => ?_⟩
  have hn : 0 ≤ (-a).tmod b := Int.tmod_nonneg b (by omega)
  rw [Int.neg_tmod] at hn
  omega

theorem wrapToTy_inRange (ty : Ty) (v : Int) : inRange ty (wrapToTy ty v) = true := by
  rcases ty <;>
    simp only [Ty.lo, Ty.hi, Ty.width, Ty.cut, Ty.base, wrapToTy, inRange,
      decide_eq_true_eq] <;>
    split <;> omega

theorem shl_amount_ge_trap (ty : Ty) (a b : Int) (hb : (ty.width : Int) ≤ b) :
    evalArith .shl ty a b = .trapped .shift := by
  have hb' : ¬(0 ≤ b ∧ b < (ty.width : Int)) := by omega
  simp [evalArith, evalShiftLeft, hb']

theorem shl_amount_neg_trap (ty : Ty) (a b : Int) (hb : b < 0) :
    evalArith .shl ty a b = .trapped .shift := by
  have hb' : ¬(0 ≤ b ∧ b < (ty.width : Int)) := by omega
  simp [evalArith, evalShiftLeft, hb']

theorem shr_amount_ge_trap (ty : Ty) (a b : Int) (hb : (ty.width : Int) ≤ b) :
    evalArith .shr ty a b = .trapped .shift := by
  have hb' : ¬(0 ≤ b ∧ b < (ty.width : Int)) := by omega
  simp [evalArith, evalShiftRight, hb']

theorem shr_amount_neg_trap (ty : Ty) (a b : Int) (hb : b < 0) :
    evalArith .shr ty a b = .trapped .shift := by
  have hb' : ¬(0 ≤ b ∧ b < (ty.width : Int)) := by omega
  simp [evalArith, evalShiftRight, hb']

theorem shl_ok_value (ty : Ty) (a b : Int) (h : 0 ≤ b ∧ b < (ty.width : Int)) :
    evalArith .shl ty a b = .ok (wrapToTy ty (a * (2 : Int) ^ b.toNat)) := by
  simp [evalArith, evalShiftLeft, h]

theorem shr_ok_value (ty : Ty) (a b : Int) (h : 0 ≤ b ∧ b < (ty.width : Int)) :
    evalArith .shr ty a b = .ok (a / (2 : Int) ^ b.toNat) := by
  simp [evalArith, evalShiftRight, h]

/-- `>>` in the model is `Int.shiftRight`: floor division, i.e. C's arithmetic
    shift on two's complement. -/
theorem shr_eq_shiftRight (ty : Ty) (a b : Int) (h : 0 ≤ b ∧ b < (ty.width : Int)) :
    evalArith .shr ty a b = .ok (a >>> b.toNat) := by
  simp [evalArith, evalShiftRight, h, Int.shiftRight_eq_div_pow]

/-- Arithmetic `>>` rounds toward -inf, not toward zero: `-7 >> 1 = -4` while
    truncating division gives `-7 / 2 = -3`. -/
theorem shr_neg_rounds_floor :
    Int.shiftRight (-7) 1 = -4 ∧ (-7 : Int).tdiv 2 = -3 := by decide

theorem shl_u8_width_trap : evalArith .shl .u8 1 8 = .trapped .shift := by decide

theorem shr_i64_width_trap : evalArith .shr .i64 1 64 = .trapped .shift := by decide

theorem shl_i64_wrap_example : evalArith .shl .i64 1 63 = .ok (-9223372036854775808) := by
  decide

theorem shl_u8_wrap_example : evalArith .shl .u8 200 1 = .ok 144 := by decide

theorem shl_i8_wrap_example : evalArith .shl .i8 100 1 = .ok (-56) := by decide

/-- `corpus/traps/divzero/main.bh` shape: `let z = 0; 10 / z`. -/
theorem emitted_divzero_func_traps :
    runFunc emptySlices
      ⟨none, [.decl 0 (.lit 0),
        .decl 1 (.arith .div .i64 (.lit 10) (.var 0)),
        .ret (.var 1)]⟩ = .trapped .divzero := by decide

/-- `corpus/traps/shift/main.bh` shape: `let x: u8 = 1; x << 8`. -/
theorem emitted_shift_func_traps :
    runFunc emptySlices
      ⟨none, [.decl 0 (.lit 1),
        .decl 1 (.lit 8),
        .decl 2 (.arith .shl .u8 (.var 0) (.var 1)),
        .ret (.var 2)]⟩ = .trapped .shift := by decide

theorem emitted_shift_in_range_returns :
    runFunc emptySlices
      ⟨none, [.decl 0 (.lit 1),
        .decl 1 (.lit 7),
        .decl 2 (.arith .shl .u8 (.var 0) (.var 1)),
        .ret (.var 2)]⟩ = .returned 128 := by decide

/- Task stack: spawn/join reflection and the guarded recursive entry -/

/-- The per-task stack limits the runtime installs when it creates a task
    (`selfhost/runtime_text.bh`): `BOOFHEAD_TASK_STACK_LIMIT` entered calls and
    `BOOFHEAD_TASK_STACK_BYTES` bytes below the stack top. This model proves
    the call-depth guard; the byte guard is a second runtime condition and is
    not modelled. -/
structure TaskStackLimit where
  calls : Nat
  bytes : Nat
  deriving DecidableEq, Repr

/-- Reflected shape of a spawned recursive entry: the argument it is spawned
    with, the amount each recursive call adds, and whether the emitted body
    enters a guarded frame and calls itself. -/
structure RecTask where
  argInit : Int
  step : Int
  enters : Bool
  recurses : Bool
  deriving DecidableEq, Repr

/-- Reflected spawn/join shape of `boofhead_main`: it spawns the recursive
    entry and joins the handle. -/
structure TaskSpawn where
  spawnsEntry : Bool
  joinAfter : Bool
  deriving DecidableEq, Repr

/-- Outcome of the task-stack model. A stack trap records the entered frames
    and the argument at the trap, so a change to either is observable. -/
inductive StackOutcome where
  | trappedStack (frames : Nat) (arg : Int)
  | trappedOverflow (frames : Nat) (arg : Int)
  | returned (frames : Nat) (arg : Int)
  | stuck
  deriving DecidableEq, Repr

/-- One guarded recursive descent. `boofhead_enter` checks
    `call_depth >= stack_limit` before incrementing the depth (the byte guard
    is the runtime's second condition); the argument is stepped by a checked
    u64 add. `fuel` keeps the model a total function. -/
def descend (lim : TaskStackLimit) (t : RecTask) : Nat → Nat → Int → StackOutcome
  | 0, _, _ => .stuck
  | fuel + 1, frames, arg =>
    if t.enters = true then
      if frames >= lim.calls then
        .trappedStack frames arg
      else
        match evalArith .add .u64 arg t.step with
        | .trapped _ => .trappedOverflow frames arg
        | .ok arg' =>
          if t.recurses = true then descend lim t fuel (frames + 1) arg'
          else .returned (frames + 1) arg'
    else .returned frames arg

/-- The spawned entry starts at depth 0 with one extra unit of fuel beyond the
    call limit, so the guard is always reached. -/
def runRec (lim : TaskStackLimit) (t : RecTask) : StackOutcome :=
  descend lim t (lim.calls + 1) 0 t.argInit

/-- A join observes the spawned task's outcome; without both a spawn of the
    entry and a following join there is nothing to observe. -/
def runTaskSpawn (m : TaskSpawn) (lim : TaskStackLimit) (t : RecTask) : StackOutcome :=
  if m.spawnsEntry = true ∧ m.joinAfter = true then runRec lim t else .stuck

theorem evalArith_add_u64_ok {a b : Int}
    (h : inRange .u64 (a + b) = true) : evalArith .add .u64 a b = .ok (a + b) := by
  simp [evalArith, h]

private theorem descend_traps (lim : TaskStackLimit) (t : RecTask)
    (henters : t.enters = true) (hrec : t.recurses = true)
    (hrange : ∀ f, f ≤ lim.calls →
      inRange .u64 (t.argInit + (f : Int) * t.step) = true) :
    ∀ (fuel frames : Nat) (arg : Int),
      frames ≤ lim.calls →
      arg = t.argInit + (frames : Int) * t.step →
      lim.calls - frames < fuel →
      descend lim t fuel frames arg =
        .trappedStack lim.calls (t.argInit + (lim.calls : Int) * t.step) := by
  intro fuel
  induction fuel with
  | zero =>
    intro frames arg _ _ hfuel
    omega
  | succ f ih =>
    intro frames arg hframes harg hfuel
    by_cases hge : frames ≥ lim.calls
    · have hfeq : frames = lim.calls := by omega
      have harg' : arg = t.argInit + (lim.calls : Int) * t.step := by
        rw [harg, hfeq]
      simp only [descend, henters, if_true, hge, hfeq, harg']
      simp
    · have hlt : frames < lim.calls := by omega
      have hnext : inRange .u64 (arg + t.step) = true := by
        have h := hrange (frames + 1) (by omega)
        have hsucc : ((frames + 1 : Nat) : Int) = (frames : Int) + 1 := by simp
        rw [hsucc, Int.add_mul, Int.one_mul] at h
        rw [harg, Int.add_assoc]
        exact h
      have harith : evalArith .add .u64 arg t.step = .ok (arg + t.step) :=
        evalArith_add_u64_ok hnext
      simp only [descend, henters, if_true, hge, if_false, harith, hrec]
      apply ih (frames + 1) (arg + t.step)
      · omega
      · rw [harg]
        have hsucc : ((frames + 1 : Nat) : Int) = (frames : Int) + 1 := by simp
        rw [hsucc, Int.add_mul, Int.one_mul, Int.add_assoc]
      · omega

/-- The recursive task reaches the runtime's call-depth guard: starting at
    depth 0 with values that stay in u64 range, the `(calls+1)`-th enter traps
    T0005 after exactly `calls` entered frames, with argument
    `argInit + calls * step`. The guard fires on depth, not on the checked add. -/
theorem recTask_traps (lim : TaskStackLimit) (t : RecTask)
    (hlimit : 0 < lim.calls) (henters : t.enters = true) (hrec : t.recurses = true)
    (hrange : ∀ f, f ≤ lim.calls →
      inRange .u64 (t.argInit + (f : Int) * t.step) = true) :
    runRec lim t =
      .trappedStack lim.calls (t.argInit + (lim.calls : Int) * t.step) := by
  unfold runRec
  exact descend_traps lim t henters hrec hrange (lim.calls + 1) 0 t.argInit
    (by omega) (by simp) (by omega)

/-- The spawn/join wrapper observes the same trap: a joined task reports the
    stack trap raised in its own region. -/
theorem taskSpawn_traps (m : TaskSpawn) (lim : TaskStackLimit) (t : RecTask)
    (hspawn : m.spawnsEntry = true) (hjoin : m.joinAfter = true)
    (htrap : runRec lim t =
      .trappedStack lim.calls (t.argInit + (lim.calls : Int) * t.step)) :
    runTaskSpawn m lim t =
      .trappedStack lim.calls (t.argInit + (lim.calls : Int) * t.step) := by
  simp [runTaskSpawn, hspawn, hjoin, htrap]

end BoofheadLean.Emitted
