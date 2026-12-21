/- Float-to-integer cast traps and IEEE-754 NaN equality (SPEC 6.3, 6.5, 11).

   `FloatVal` is a hand-rolled value (no Lean `Float`, `Real` or Mathlib):
   a finite value is `sign * mantissa * 2^exp` with a natural mantissa and an
   integer exponent, plus the two infinities and `NaN`. The sign is kept even
   for a zero mantissa, so signed zero exists and IEEE equality identifies
   `-0.0` with `0.0`. Finite representations are not unique: scaling the
   mantissa and lowering the exponent (`2 * 2^-1` for `1`) names one value.

   The cast follows the WebAssembly conversion shape formalised by efforts
   such as WasmCert/Flocq, reimplemented here: `NaN` traps, both infinities
   trap, and a finite value traps exactly when the integer obtained by
   truncating toward zero falls outside the target range. Every trap here is
   SPEC trap T0007 (section 11); `CastTrap` only records which predicate
   fired, for proof and mutation discrimination.

   Honest limits: there is no float arithmetic, rounding, or `f32`/`f64`
   width bound (any mantissa/exponent pair is admitted), and `NaN` is a
   primitive constructor rather than the result of a modeled `0.0 / 0.0`.
   The corpus programs `float_nan` (a `NaN` cast to `i64`) and `float_range`
   (`1e300` cast to `i64`) appear below as concrete traces. -/
import BoofheadLean.Emitted

namespace BoofheadLean.FloatCast

open BoofheadLean.Emitted

set_option linter.unusedSimpArgs false

/-- A float value: `finite neg mant exp` is `(if neg then -1 else 1) *
    mant * 2^exp`. -/
inductive FloatVal where
  | finite (neg : Bool) (mant : Nat) (exp : Int)
  | posInf
  | negInf
  | nan
  deriving DecidableEq, Repr

/-- Which T0007 cast predicate fired: `NaN`, an infinity, or a finite value
    whose truncated integer is outside the target range. -/
inductive CastTrap where
  | nan
  | posInf
  | negInf
  | outOfRange
  deriving DecidableEq, Repr

inductive CastResult where
  | ok (v : Int)
  | trapped (t : CastTrap)
  deriving DecidableEq, Repr

/- Numeric equality of two finite values, by their magnitudes at a common
   exponent. Both mantissas zero is equality regardless of sign or exponent:
   that is the `-0.0 = 0.0` case. -/
def finiteEq (n1 : Bool) (m1 : Nat) (e1 : Int)
    (n2 : Bool) (m2 : Nat) (e2 : Int) : Bool :=
  if m1 = 0 ∧ m2 = 0 then
    true
  else if m1 = 0 ∨ m2 = 0 then
    false
  else if n1 = n2 then
    m1 * 2 ^ (e1 - min e1 e2).toNat == m2 * 2 ^ (e2 - min e1 e2).toNat
  else
    false

/-- IEEE-754 equality (SPEC 6.3): `NaN` is unequal to everything, including
    itself; the infinities equal only themselves; finite values compare by
    numeric value, so `-0.0 = 0.0`. -/
def floatEq : FloatVal → FloatVal → Bool
  | .nan, _ => false
  | _, .nan => false
  | .posInf, .posInf => true
  | .negInf, .negInf => true
  | .finite n1 m1 e1, .finite n2 m2 e2 => finiteEq n1 m1 e1 n2 m2 e2
  | _, _ => false

/- Truncation magnitude: for `exp >= 0` scale up, otherwise divide the
   non-negative mantissa by `2^(-exp)` with truncating division. Sign is
   applied afterwards, so a negative fraction truncates toward zero. -/
def truncMag (mant : Nat) (exp : Int) : Int :=
  if 0 ≤ exp then
    ((mant * 2 ^ exp.toNat : Nat) : Int)
  else
    (mant : Int).tdiv (2 ^ (-exp).toNat)

def truncSigned (neg : Bool) (mant : Nat) (exp : Int) : Int :=
  if neg then -truncMag mant exp else truncMag mant exp

/-- Truncation of a float value toward zero. `NaN` and the infinities have
    no integer truncation; the cast layer traps on them instead. -/
def truncInt : FloatVal → Option Int
  | .finite neg mant exp => some (truncSigned neg mant exp)
  | .posInf => none
  | .negInf => none
  | .nan => none

/-- Float-to-integer cast (SPEC 6.5): truncation toward zero, trapping with
    T0007 on `NaN`, on either infinity, or when the truncated integer is
    outside `[Ty.lo, Ty.hi]`. -/
def castToInt : FloatVal → Ty → CastResult
  | .nan, _ => .trapped .nan
  | .posInf, _ => .trapped .posInf
  | .negInf, _ => .trapped .negInf
  | .finite neg mant exp, ty =>
    if inRange ty (truncSigned neg mant exp) then
      .ok (truncSigned neg mant exp)
    else
      .trapped .outOfRange

/- Truncation: concrete sign cases. `15 * 2^-3` is 1.875, so its truncation
   is 1 and the negative value truncates to -1, not to the floor -2. -/

theorem truncInt_nan : truncInt .nan = none :=
  rfl

theorem truncInt_posInf : truncInt .posInf = none :=
  rfl

theorem truncInt_negInf : truncInt .negInf = none :=
  rfl

theorem truncInt_none_iff {v : FloatVal} :
    truncInt v = none ↔ v = .nan ∨ v = .posInf ∨ v = .negInf := by
  cases v <;> simp [truncInt]

theorem trunc_positive_fraction :
    truncInt (.finite false 15 (-3)) = some 1 :=
  rfl

theorem trunc_negative_toward_zero :
    truncInt (.finite true 15 (-3)) = some (-1) :=
  rfl

theorem trunc_negative_not_floor :
    truncInt (.finite true 15 (-3)) ≠ some (-2) := by
  decide

theorem trunc_negative_half_to_zero :
    truncInt (.finite true 1 (-1)) = some 0 :=
  rfl

theorem trunc_negative_scaled :
    truncInt (.finite true 3 2) = some (-12) :=
  rfl

/- Cast theorems: the three non-finite traps for every target type. -/

theorem nan_cast_traps (ty : Ty) :
    castToInt .nan ty = .trapped .nan :=
  rfl

theorem posInf_cast_traps (ty : Ty) :
    castToInt .posInf ty = .trapped .posInf :=
  rfl

theorem negInf_cast_traps (ty : Ty) :
    castToInt .negInf ty = .trapped .negInf :=
  rfl

theorem finite_cast_ok_iff {neg : Bool} {mant : Nat} {exp : Int} {ty : Ty}
    {t : Int} :
    castToInt (.finite neg mant exp) ty = .ok t ↔
      t = truncSigned neg mant exp ∧ inRange ty t = true := by
  constructor
  · intro h
    have hr : inRange ty (truncSigned neg mant exp) = true := by
      cases h2 : inRange ty (truncSigned neg mant exp) with
      | true => rfl
      | false => simp [castToInt, h2] at h
    simp only [castToInt, hr, if_true, CastResult.ok.injEq] at h
    refine ⟨h.symm, ?_⟩
    rw [← h]
    exact hr
  · intro h
    obtain ⟨rfl, hr⟩ := h
    simp [castToInt, hr]

theorem cast_ok_of_trunc_inRange {v : FloatVal} {ty : Ty} {t : Int}
    (htrunc : truncInt v = some t) (hrange : inRange ty t = true) :
    castToInt v ty = .ok t := by
  cases v with
  | finite neg mant exp =>
    simp only [truncInt, Option.some.injEq] at htrunc
    subst htrunc
    rw [finite_cast_ok_iff]
    exact ⟨rfl, hrange⟩
  | posInf => simp [truncInt] at htrunc
  | negInf => simp [truncInt] at htrunc
  | nan => simp [truncInt] at htrunc

theorem finite_outOfRange_high_traps {neg : Bool} {mant : Nat} {exp : Int}
    {ty : Ty} (hhi : ty.hi < truncSigned neg mant exp) :
    castToInt (.finite neg mant exp) ty = .trapped .outOfRange := by
  have hout : inRange ty (truncSigned neg mant exp) = false := by
    simp only [inRange, decide_eq_false_iff_not]
    omega
  simp [castToInt, hout]

theorem finite_outOfRange_low_traps {neg : Bool} {mant : Nat} {exp : Int}
    {ty : Ty} (hlo : truncSigned neg mant exp < ty.lo) :
    castToInt (.finite neg mant exp) ty = .trapped .outOfRange := by
  have hout : inRange ty (truncSigned neg mant exp) = false := by
    simp only [inRange, decide_eq_false_iff_not]
    omega
  simp [castToInt, hout]

/- Concrete boundary traces at the `i8` edges, and the corpus traces:
   `float_nan` casts its `0.0 / 0.0` result (the primitive `.nan` here) to
   `i64`; `float_range` casts `1e300`, which is `5^300 * 2^300`, to `i64`. -/

theorem i8_hi_cast_ok :
    castToInt (.finite false 127 0) .i8 = .ok 127 :=
  rfl

theorem i8_lo_cast_ok :
    castToInt (.finite true 128 0) .i8 = .ok (-128) :=
  rfl

theorem i8_above_hi_cast_traps :
    castToInt (.finite false 128 0) .i8 = .trapped .outOfRange :=
  rfl

theorem i8_below_lo_cast_traps :
    castToInt (.finite true 129 0) .i8 = .trapped .outOfRange :=
  rfl

theorem negative_fraction_cast_ok :
    castToInt (.finite true 15 (-3)) .i8 = .ok (-1) :=
  rfl

theorem corpus_float_nan_cast_traps :
    castToInt .nan .i64 = .trapped .nan :=
  rfl

/- `1e300` is `5^300 * 2^300`, far above `i64.hi`. The bound is proved by
   monotonicity (`2^63 ≤ 2^300 ≤ 5^300 * 2^300`) rather than by evaluating
   the power, so no kernel computation on 300-digit numbers is needed. -/
set_option exponentiation.threshold 1024 in
theorem corpus_float_range_cast_traps :
    castToInt (.finite false (5 ^ 300) 300) .i64 = .trapped .outOfRange := by
  apply finite_outOfRange_high_traps
  dsimp only [truncSigned, truncMag]
  show ((9223372036854775807 : Nat) : Int) < ((5 ^ 300 * 2 ^ 300 : Nat) : Int)
  apply Int.ofNat_lt.mpr
  calc 9223372036854775807 < 2 ^ 63 := by decide
    _ ≤ 2 ^ 300 := Nat.pow_le_pow_right (by decide) (by decide)
    _ ≤ 5 ^ 300 * 2 ^ 300 :=
      Nat.le_mul_of_pos_left _ (Nat.pow_pos (show (0 : Nat) < 5 by decide))

/- IEEE equality: `NaN` is unequal to itself (and to everything), signed
   zeros are equal, and scaled finite representations of one value agree. -/

theorem nan_not_eq_self : floatEq .nan .nan = false :=
  rfl

theorem nan_unequal_all {a : FloatVal} :
    floatEq .nan a = false ∧ floatEq a .nan = false := by
  cases a <;> exact ⟨rfl, rfl⟩

theorem neg_zero_eq_pos_zero :
    floatEq (.finite true 0 0) (.finite false 0 0) = true :=
  rfl

theorem posInf_eq_self : floatEq .posInf .posInf = true :=
  rfl

theorem one_eq_scaled_one :
    floatEq (.finite false 2 (-1)) (.finite false 1 0) = true :=
  rfl

end BoofheadLean.FloatCast
