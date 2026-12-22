/- Reflected float subset of emitted C, bridged to the cast-trap model.

   `tools/lean_check.py` reflects the scalar statements of the emitted
   `boofhead_main` of `corpus/traps/float_nan` and `corpus/traps/float_range`
   into `FFunc` definitions: `f64` declarations, copies, float division and
   `boofhead_f64_to_i64`. `EmittedProofs.lean.in` then proves each reflected
   program reaches its T0007 cast trap. The hand-written `FloatCast` traces and
   these reflected theorems are separate: here the statement is about the
   compiler's emitted C.

   Honest limits: a float literal is its exact decimal value, and only values
   representable as `mant * 2^exp` are accepted (C rounds to the nearest
   double). Division is modelled exactly only for a NaN operand, a zero
   operand, an infinity operand, or an integral mantissa quotient; anything
   else is `stuck`, never a guessed value. No rounding, width bound or float
   arithmetic other than division is modelled. -/
import BoofheadLean.Emitted
import BoofheadLean.FloatCast

namespace BoofheadLean.EmittedFloat

open BoofheadLean.Emitted
open BoofheadLean.FloatCast

set_option linter.unusedSimpArgs false

/-- A reflected scalar register: a float or an integer. -/
inductive Val where
  | flt (v : FloatVal)
  | int (v : Int)
  deriving DecidableEq, Repr

/-- Why a reflected float slice stopped: a T0007 cast predicate, a read of an
    unset register, or a value the abstraction does not model exactly. -/
inductive FTrap where
  | cast (t : CastTrap)
  | unbound
  | stuck
  deriving DecidableEq, Repr

inductive FResult (α : Type) where
  | ok (v : α)
  | trapped (t : FTrap)
  deriving DecidableEq, Repr

/-- Register file keyed by the reflected variable id. -/
structure State where
  regs : Nat → Option Val

def emptyState : State := ⟨fun _ => none⟩

def State.set (s : State) (id : Nat) (v : Val) : State :=
  ⟨fun x => if x = id then some v else s.regs x⟩

/- Float division, exact where the abstraction can be. -/

/-- Sign bit of a float value; a zero keeps its sign, as in IEEE-754. -/
def FloatVal.sign : FloatVal → Bool
  | .finite neg _ _ => neg
  | .negInf => true
  | _ => false

def FloatVal.isZero : FloatVal → Bool
  | .finite _ mant _ => mant = 0
  | _ => false

/-- IEEE-shaped division for the cases the abstraction covers: `NaN` is
    absorbing, `x / 0` is an infinity (or `NaN` for `0 / 0`), `x / ±∞` is a
    signed zero, and finite values divide exactly only when the mantissa
    quotient is integral. Otherwise `none`: the abstraction refuses to guess. -/
def floatDiv (a b : FloatVal) : Option FloatVal :=
  match a, b with
  | .nan, _ => some .nan
  | _, .nan => some .nan
  | .finite na ma ea, .finite nb mb eb =>
    if mb = 0 then
      if ma = 0 then some .nan
      else if na = nb then some .posInf else some .negInf
    else if ma = 0 then
      some (.finite (na != nb) 0 0)
    else if ma % mb = 0 then
      some (.finite (na != nb) (ma / mb) (ea - eb))
    else
      none
  | .posInf, .posInf => some .nan
  | .negInf, .negInf => some .nan
  | .posInf, .negInf => some .nan
  | .negInf, .posInf => some .nan
  | .posInf, .finite nb _ _ => some (if nb then .negInf else .posInf)
  | .negInf, .finite nb _ _ => some (if nb then .posInf else .negInf)
  | .finite na _ _, .posInf => some (.finite na 0 0)
  | .finite na _ _, .negInf => some (.finite na 0 0)

/-- Expressions of the reflected float subset. `cast` is
    `boofhead_f64_to_i64` (or another float-to-int helper). -/
inductive FExpr where
  | flit (v : FloatVal)
  | ilit (n : Int)
  | var (id : Nat)
  | fdiv (a b : FExpr)
  | cast (ty : Ty) (e : FExpr)
  deriving DecidableEq, Repr

def evalFExpr (s : State) : FExpr → FResult Val
  | .flit v => .ok (.flt v)
  | .ilit n => .ok (.int n)
  | .var id =>
    match s.regs id with
    | some v => .ok v
    | none => .trapped .unbound
  | .fdiv a b =>
    match evalFExpr s a with
    | .trapped t => .trapped t
    | .ok x =>
      match evalFExpr s b with
      | .trapped t => .trapped t
      | .ok y =>
        match x, y with
        | .flt x', .flt y' =>
          match floatDiv x' y' with
          | some r => .ok (.flt r)
          | none => .trapped .stuck
        | _, _ => .trapped .stuck
  | .cast ty e =>
    match evalFExpr s e with
    | .trapped t => .trapped t
    | .ok v =>
      match v with
      | .flt f =>
        match castToInt f ty with
        | .ok n => .ok (.int n)
        | .trapped t => .trapped (.cast t)
      | .int _ => .trapped .stuck

inductive FStmt where
  | decl (id : Nat) (e : FExpr)
  | assign (id : Nat) (e : FExpr)
  | ret (e : FExpr)
  deriving Repr

structure FFunc where
  body : List FStmt
  deriving Repr

inductive FBlock where
  | normal (s : State)
  | returned (v : Int)
  | trapped (t : FTrap)
  | stuck

inductive FOutcome where
  | returned (v : Int)
  | trapped (t : FTrap)
  | stuck
  deriving DecidableEq, Repr

def execFStmts (s : State) : List FStmt → FBlock
  | [] => .normal s
  | .decl id e :: rest =>
    match evalFExpr s e with
    | .ok v => execFStmts (s.set id v) rest
    | .trapped t => .trapped t
  | .assign id e :: rest =>
    match evalFExpr s e with
    | .ok v => execFStmts (s.set id v) rest
    | .trapped t => .trapped t
  | .ret e :: _ =>
    match evalFExpr s e with
    | .ok (.int v) => .returned v
    | .ok (.flt _) => .stuck
    | .trapped t => .trapped t

def runFFunc (f : FFunc) : FOutcome :=
  match execFStmts emptyState f.body with
  | .returned v => .returned v
  | .trapped t => .trapped t
  | .normal _ => .stuck
  | .stuck => .stuck

/- General facts the reflected theorems use. -/

/-- `0.0 / 0.0` is `NaN`, the float_nan corpus shape. -/
theorem floatDiv_zero_zero :
    floatDiv (.finite false 0 0) (.finite false 0 0) = some .nan :=
  rfl

/-- A nonzero value over `1.0` stays that value; the divisor-one mutation
    leaves the cast in range. -/
theorem floatDiv_one_one :
    floatDiv (.finite false 1 0) (.finite false 1 0) =
      some (.finite false 1 0) :=
  rfl

/-- Casting `NaN` reaches the T0007 NaN trap for every target type. -/
theorem cast_nan_traps (ty : Ty) :
    evalFExpr emptyState (.cast ty (.flit .nan)) = .trapped (.cast .nan) :=
  rfl

/-- A finite float whose truncation exceeds the target's high bound reaches
    the T0007 out-of-range trap. -/
theorem cast_high_traps {neg : Bool} {mant : Nat} {exp : Int} {ty : Ty}
    (h : ty.hi < truncSigned neg mant exp) :
    evalFExpr emptyState (.cast ty (.flit (.finite neg mant exp))) =
      .trapped (.cast .outOfRange) := by
  simp [evalFExpr, finite_outOfRange_high_traps h]

end BoofheadLean.EmittedFloat
