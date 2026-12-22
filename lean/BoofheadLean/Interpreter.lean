/- Boofhead-0 reference interpreter.

   `runFuel` iterates the small-step relation of `BoofheadLean.Semantics` for a
   bounded number of steps, and `runOutcome` reports the observed result. The
   programs below are Boofhead-0 programs encoded directly in Lean (variable
   ids are distinct, matching the typed subset's assumption), and each theorem
   is discharged by `rfl`: the kernel evaluates the step function, so the
   theorem is about the semantics itself, not a hand-written expected value.

   Covered outcomes: a returned integer, a wrapped integer, an array index, a
   `while` loop, an `if` branch, a region, a region-escape stuck state, a
   direct call, a `match`, and the T0001/T0002/T0003/T0005/T0006 traps. -/
import BoofheadLean.Semantics

namespace BoofheadLean.Interpreter

open BoofheadLean.Semantics

/-! ## Whole-program runs -/

/-- The root call frame: no locals, region depth 0, nowhere to return. -/
def emptyFrame : Frame := { locals := fun _ => none, depth := 0, retK := .done }

/-- The store of a fresh process: one root frame. -/
def initialStore : Store := { frames := [emptyFrame] }

/-- The initial configuration of a program: run `main`'s body, then mark the
    end of the function. `main` takes no parameters (SPEC.md 9.5). -/
def initialConfig (p : Program) : Option Config :=
  match p.funcs[p.main]? with
  | none => none
  | some fn =>
    if fn.params.isEmpty then
      some ⟨initialStore, resumeBlock fn.body .retMark⟩
    else none

/-- Run at most `fuel` steps. A final or stuck configuration is returned
    unchanged, so the outcome is never guessed. -/
def runFuel (p : Program) : Nat → Config → Option Config
  | 0, cfg => some cfg
  | n + 1, cfg =>
    match step p cfg with
    | none => some cfg
    | some cfg' => runFuel p n cfg'

/-- Observable result of a run. -/
inductive Outcome where
  | halted (v : Value)
  | trapped (t : Trap)
  | stuck
  | outOfFuel
  deriving Repr

/-- The final outcome of a configuration, if it is final. -/
def outcomeOf (cfg : Config) : Option Outcome :=
  match cfg.control with
  | .halt v => some (.halted v)
  | .trap t => some (.trapped t)
  | _ => none

/-- Run a program to an outcome. Out-of-fuel is reported as such, never as a
    value or a trap. -/
def runOutcome (p : Program) (fuel : Nat) : Outcome :=
  match initialConfig p with
  | none => .stuck
  | some cfg =>
    match runFuel p fuel cfg with
    | none => .stuck
    | some cfg' =>
      match outcomeOf cfg' with
      | some o => o
      | none =>
        match step p cfg' with
        | none => .stuck
        | some _ => .outOfFuel

/-! ## Small Boofhead-0 programs encoded directly

    These are the reference programs the interpreter theorems run. Variable ids
    are distinct within each program, matching the typed subset's assumption. -/

/-- A single-function program with no parameters. -/
def oneFunc (body : Block) (retTy : Ty) (maxDepth : Nat) : Program :=
  { funcs := [{ params := [], retTy := retTy, body := body }], main := 0, maxDepth := maxDepth }

/-- `let x = 20; let y = 22; ret x + y;` -/
def progArith : Program :=
  oneFunc [
    .letE 0 (.int .i64) (.litInt .i64 20),
    .letE 1 (.int .i64) (.litInt .i64 22),
    .ret (.arith .add .i64 (.var 0) (.var 1))] (.int .i64) 64

/-- `let x: i8 = 127; ret x + 1;` traps T0002. -/
def progOverflow : Program :=
  oneFunc [
    .letE 0 (.int .i8) (.litInt .i8 127),
    .ret (.arith .add .i8 (.var 0) (.litInt .i8 1))] (.int .i8) 64

/-- `let x: i64 = 10; ret x / 0;` traps T0003. -/
def progDivZero : Program :=
  oneFunc [
    .letE 0 (.int .i64) (.litInt .i64 10),
    .ret (.arith .div .i64 (.var 0) (.litInt .i64 0))] (.int .i64) 64

/-- `let x: i8 = -128; ret x / -1;` traps T0003 on `min / -1`. -/
def progDivMin : Program :=
  oneFunc [
    .letE 0 (.int .i8) (.litInt .i8 (-128)),
    .ret (.arith .div .i8 (.var 0) (.litInt .i8 (-1)))] (.int .i8) 64

/-- `let x: u8 = 1; ret x << 8;` traps T0006. -/
def progShift : Program :=
  oneFunc [
    .letE 0 (.int .u8) (.litInt .u8 1),
    .ret (.arith .shl .u8 (.var 0) (.litInt .u8 8))] (.int .u8) 64

/-- `let a: [i64; 3] = [10, 20, 30]; ret a[5];` traps T0001. -/
def progBounds : Program :=
  oneFunc [
    .letE 0 (.array (.int .i64)) (.array [.litInt .i64 10, .litInt .i64 20, .litInt .i64 30]),
    .ret (.index (.var 0) (.litInt .u64 5))] (.int .i64) 64

/-- `let a: [i64; 3] = [10, 20, 30]; ret a[1];` is 20. -/
def progIndex : Program :=
  oneFunc [
    .letE 0 (.array (.int .i64)) (.array [.litInt .i64 10, .litInt .i64 20, .litInt .i64 30]),
    .ret (.index (.var 0) (.litInt .u64 1))] (.int .i64) 64

/-- A while loop summing `0 + 1 + 2 + 3 + 4`. -/
def progWhile : Program :=
  oneFunc [
    .letE 0 (.int .i64) (.litInt .i64 0),
    .letE 1 (.int .i64) (.litInt .i64 0),
    .whileE (.cmp .lt (.var 1) (.litInt .i64 5)) [
      .setE 0 (.arith .add .i64 (.var 0) (.var 1)),
      .setE 1 (.arith .add .i64 (.var 1) (.litInt .i64 1))],
    .ret (.var 0)] (.int .i64) 64

/-- `let x = 0; if 3 < 4 { set x = 7; } else { set x = 9; } ret x;` is 7. -/
def progIf : Program :=
  oneFunc [
    .letE 0 (.int .i64) (.litInt .i64 0),
    .ite (.cmp .lt (.litInt .i64 3) (.litInt .i64 4))
      [.setE 0 (.litInt .i64 7)] [.setE 0 (.litInt .i64 9)],
    .ret (.var 0)] (.int .i64) 64

/-- `region { let z = 5; } ret 7;` is 7. -/
def progRegion : Program :=
  oneFunc [
    .region [.letE 0 (.int .i64) (.litInt .i64 5)],
    .ret (.litInt .i64 7)] (.int .i64) 64

/-- `region { let z = 5; } ret z;` is stuck: region exit drops `z`. -/
def progRegionEscape : Program :=
  oneFunc [
    .region [.letE 0 (.int .i64) (.litInt .i64 5)],
    .ret (.var 0)] (.int .i64) 64

/-- `fn double(x: i64) -> i64 { ret x + x; }` called with 21. -/
def progCall : Program :=
  { funcs := [
      { params := [], retTy := .int .i64, body := [.ret (.call 1 [.litInt .i64 21])] },
      { params := [(0, .int .i64)], retTy := .int .i64,
        body := [.ret (.arith .add .i64 (.var 0) (.var 0))] }],
    main := 0, maxDepth := 64 }

/-- `match true { true => ret 1, false => ret 2 }` is 1. -/
def progMatch : Program :=
  oneFunc [
    .matchE (.litBool true)
      [(.boolPat true, [.ret (.litInt .i64 1)]), (.boolPat false, [.ret (.litInt .i64 2)])]]
    (.int .i64) 64

/-- `let x: u8 = 250; ret x +% 10;` wraps to 4. -/
def progWrap : Program :=
  oneFunc [
    .letE 0 (.int .u8) (.litInt .u8 250),
    .ret (.arith .addWrap .u8 (.var 0) (.litInt .u8 10))] (.int .u8) 64

/-- A recursive countdown `fn down(n: i64) -> i64 { if n == 0 { ret 0 } else { ret down(n - 1) } }`
    with a call-depth limit of 3 reaches T0005. -/
def progStack : Program :=
  { funcs := [
      { params := [], retTy := .int .i64, body := [.ret (.call 1 [.litInt .i64 10])] },
      { params := [(0, .int .i64)], retTy := .int .i64, body := [
          .ite (.cmp .eq (.var 0) (.litInt .i64 0))
            [.ret (.litInt .i64 0)]
            [.ret (.call 1 [.arith .sub .i64 (.var 0) (.litInt .i64 1)])]] }],
    main := 0, maxDepth := 3 }

/-! ## Interpreter theorems: the encoded programs return their expected values
    or reach their expected traps (`rfl` is kernel evaluation of the step
    function). -/

theorem progArith_halts : runOutcome progArith 100 = .halted (.int .i64 42) := rfl

theorem progOverflow_traps : runOutcome progOverflow 100 = .trapped .overflow := rfl

theorem progDivZero_traps : runOutcome progDivZero 100 = .trapped .divzero := rfl

theorem progDivMin_traps : runOutcome progDivMin 100 = .trapped .divzero := rfl

theorem progShift_traps : runOutcome progShift 100 = .trapped .shift := rfl

theorem progBounds_traps : runOutcome progBounds 100 = .trapped .bounds := rfl

theorem progIndex_returns : runOutcome progIndex 100 = .halted (.int .i64 20) := rfl

theorem progWhile_returns : runOutcome progWhile 200 = .halted (.int .i64 10) := rfl

theorem progIf_returns : runOutcome progIf 100 = .halted (.int .i64 7) := rfl

theorem progRegion_returns : runOutcome progRegion 100 = .halted (.int .i64 7) := rfl

theorem progRegionEscape_stuck : runOutcome progRegionEscape 100 = .stuck := rfl

theorem progCall_returns : runOutcome progCall 100 = .halted (.int .i64 42) := rfl

theorem progMatch_returns : runOutcome progMatch 100 = .halted (.int .i64 1) := rfl

theorem progWrap_returns : runOutcome progWrap 100 = .halted (.int .u8 4) := rfl

theorem progStack_traps : runOutcome progStack 200 = .trapped .stack := rfl

end BoofheadLean.Interpreter
