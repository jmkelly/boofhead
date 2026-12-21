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
     2^64, returns the exact sum without a bounds trap or overflow. -/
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

def inRange (ty : Ty) (v : Int) : Bool :=
  decide (ty.lo ≤ v ∧ v ≤ ty.hi)

inductive Trap where
  | overflow
  | bounds
  | divzero
  | unbound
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
  deriving DecidableEq, Repr

def evalArith (op : ArithOp) (ty : Ty) (a b : Int) : EvalResult Int :=
  let r := match op with
    | .add => a + b
    | .sub => a - b
    | .mul => a * b
  if inRange ty r then .ok r else .trapped .overflow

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
  | cmp (c : Cmp) (a b : Expr)
  deriving DecidableEq, Repr

inductive Stmt where
  | decl (id : Nat) (e : Expr)
  | assign (id : Nat) (e : Expr)
  | guardTrap (cond : Expr) (trap : Trap)
  | whileLoop (pre : List Stmt) (cond : Expr) (body : List Stmt)
  | ret (e : Expr)
  deriving Repr

structure Func where
  body : List Stmt
  deriving Repr

def exprEq (a b : Expr) : Bool := decide (a = b)

mutual
  def stmtEq : Stmt → Stmt → Bool
    | .decl i e, .decl j f => i == j && exprEq e f
    | .assign i e, .assign j f => i == j && exprEq e f
    | .guardTrap c t, .guardTrap d u => exprEq c d && t == u
    | .whileLoop p c b, .whileLoop q d e =>
      stmtListEq p q && exprEq c d && stmtListEq b e
    | .ret e, .ret f => exprEq e f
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

def loadList (xs : List Int) (idx : Int) : EvalResult Int :=
  if h : 0 ≤ idx ∧ idx.toNat < xs.length then
    .ok (xs[idx.toNat]'(h.2))
  else
    .trapped .bounds

def evalExpr (env : Env) (slices : Slices) : Expr → EvalResult Int
  | .lit n => .ok n
  | .var id =>
    match env id with
    | some v => .ok v
    | none => .trapped .unbound
  | .len s => .ok (Int.ofNat (slices s).length)
  | .load s idx _ =>
    match evalExpr env slices idx with
    | .trapped t => .trapped t
    | .ok i =>
      let xs := slices s
      if h : 0 ≤ i ∧ i.toNat < xs.length then
        .ok (xs[i.toNat]'(h.2))
      else .trapped .bounds
  | .arith op ty a b =>
    match evalExpr env slices a with
    | .trapped t => .trapped t
    | .ok x =>
      match evalExpr env slices b with
      | .trapped t => .trapped t
      | .ok y => evalArith op ty x y
  | .cmp c a b =>
    match evalExpr env slices a with
    | .trapped t => .trapped t
    | .ok x =>
      match evalExpr env slices b with
      | .trapped t => .trapped t
      | .ok y => .ok (if Cmp.holds c x y then 1 else 0)

inductive BlockOutcome where
  | normal (env : Env)
  | returned (v : Int)
  | trapped (t : Trap)
  | stuck

inductive Outcome where
  | returned (v : Int)
  | trapped (t : Trap)
  | stuck
  deriving DecidableEq, Repr

/-- Straight-line execution of the reflected scalar statements. Loops are
    validated separately as a SumMachine; encountering one here is `stuck`. -/
def execStmts (slices : Slices) (env : Env) : List Stmt → BlockOutcome
  | [] => .normal env
  | .decl id e :: rest =>
    match evalExpr env slices e with
    | .ok v => execStmts slices (setVar env id v) rest
    | .trapped t => .trapped t
  | .assign id e :: rest =>
    match evalExpr env slices e with
    | .ok v => execStmts slices (setVar env id v) rest
    | .trapped t => .trapped t
  | .guardTrap cond trap :: rest =>
    match evalExpr env slices cond with
    | .ok v => if v ≠ 0 then .trapped trap else execStmts slices env rest
    | .trapped t => .trapped t
  | .whileLoop _ _ _ :: _ => .stuck
  | .ret e :: _ =>
    match evalExpr env slices e with
    | .ok v => .returned v
    | .trapped t => .trapped t

def runFunc (slices : Slices) (f : Func) : Outcome :=
  match execStmts slices emptyEnv f.body with
  | .returned v => .returned v
  | .trapped t => .trapped t
  | .normal _ => .stuck
  | .stuck => .stuck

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


end BoofheadLean.Emitted
