/- Optimizer-correctness shapes over the reflected emitted-C model.

   This module states and proves the first correctness facts for the rewrites
   described in `compiler/DECISIONS.md` (optimiser tiers) and SPEC sections
   6.2/11/12, in the style of CompCert's `ValueAnalysis` interval facts and
   Alive2's refinement shape: an optimisation is justified when an interval
   fact about the operands implies the emitted guard/trap cannot fire, so the
   plain (unguarded) operation refines the checked one.

   Two families:

   1. Division by a power of two. The compiler's L1 tier rewrites `/` and `%`
      by a *general* constant below 2^31 to a magic multiply and a shift.
      This module proves only the power-of-two core of that rewrite:
      arithmetic shift right (floor division, `Int.ediv`) plus the bias
      `2^k - 1` applied to negative operands yields exactly the truncating
      division `Int.tdiv` that SPEC 6.2 requires. It does **not** prove
      general magic-number division; see "Honest limits" below.

   2. Interval-based elision. `Interval` is a closed integer interval.
      If an index interval is contained in `[0, len)`, the reflected bounds
      guard (`Cmp.firesNat .ge`) does not fire and the reflected load does
      not trap, so the bounds branch may be dropped (L2). If the interval
      result of `+`, `-` or `*` is contained in the operand type's range,
      `evalArith` returns the plain result, so the overflow branch may be
      dropped (L2).

   Honest limits:
   - General magic constants (arbitrary divisors below 2^31, the exact
     multiply-high-plus-shift sequence, and `%` by a constant) are **not**
     proved here. Only divisor `2^k` is.
   - The pow2 theorem is over mathematical `Int`. It does not model the
     fixed-width intermediate `a + (2^k - 1)` in a machine type, nor any
     particular register/shift instruction sequence.
   - Interval transfer functions (`add`/`sub`/`mul`/`neg`) are proved sound,
     but no inference of intervals from program facts (comparisons, loop
     bounds, widening, fixpoints — the `analysis.bh` pass) is proved. The
     elision theorems take the needed interval facts as hypotheses, which is
     the Alive2/CompCert "fact implies guard cannot fire" shape, not a proof
     that the compiler computes those facts.
   - Intervals that are empty (`lo > hi`) satisfy the syntactic `Subset`
     relation only when their bounds are nested; `Subset` is the sound
     bounds order, not semantic containment for empty intervals. -/
import BoofheadLean.Emitted

namespace BoofheadLean.Optimizer

open BoofheadLean.Emitted

set_option linter.unusedSimpArgs false

/-! ## Division by a power of two (truncating, SPEC 6.2) -/

/-- Adding `b - 1` before Euclidean (floor) division by a positive `b`
    increments the quotient by one exactly when `b` does not divide the
    dividend. This is the bias correction that turns a floor shift into
    truncating division for negative operands. -/
private theorem ediv_add_sub_one {b : Int} (hb : 0 < b) (a : Int) :
    (a + (b - 1)) / b = a / b + (if b ∣ a then 0 else 1) := by
  have hb0 : b ≠ 0 := by omega
  have hdecomp := Int.mul_ediv_add_emod a b
  have hr0 : 0 ≤ a % b := Int.emod_nonneg a hb0
  have hrlt : a % b < b := Int.emod_lt_of_pos a hb
  have hnum : a + (b - 1) = (a % b + b - 1) + b * (a / b) := by omega
  have hstep : (a + (b - 1)) / b = (a % b + b - 1) / b + a / b := by
    rw [hnum]
    exact Int.add_mul_ediv_left (a % b + b - 1) (a / b) hb0
  by_cases hr : a % b = 0
  · have hdvd : b ∣ a := by
      rw [Int.dvd_iff_emod_eq_zero]
      exact hr
    have hzero : (a % b + b - 1) / b = 0 := by
      rw [hr]
      simp only [Int.zero_add]
      exact Int.ediv_eq_zero_of_lt (by omega) (by omega)
    rw [hstep, hzero, if_pos hdvd]
    omega
  · have hndvd : ¬ b ∣ a := by
      rw [Int.dvd_iff_emod_eq_zero]
      exact hr
    have hone : (a % b + b - 1) / b = 1 := by
      have hnum2 : a % b + b - 1 = (a % b - 1) + b * 1 := by omega
      rw [hnum2, Int.add_mul_ediv_left (a % b - 1) 1 hb0]
      have hz2 : (a % b - 1) / b = 0 := Int.ediv_eq_zero_of_lt (by omega) (by omega)
      rw [hz2]
      simp
    rw [hstep, hone, if_neg hndvd]
    omega

/-- Truncating division by `2^k` rewritten as an arithmetic shift right
    (floor division) with the `2^k - 1` bias applied to negative operands:
    the compiler's pow2 shape, with the sign correction made explicit. -/
def pow2Div (a : Int) (k : Nat) : Int :=
  (a + (if a < 0 then ((2 ^ k : Nat) : Int) - 1 else 0)) >>> k

/-- The rewrite on a non-negative operand is the bare arithmetic shift. -/
theorem pow2Div_nonneg {a : Int} (ha : 0 ≤ a) (k : Nat) :
    pow2Div a k = a >>> k := by
  unfold pow2Div
  rw [if_neg (by omega)]
  simp

/-- The rewrite on a negative operand is the biased arithmetic shift. -/
theorem pow2Div_neg {a : Int} (ha : a < 0) (k : Nat) :
    pow2Div a k = (a + (((2 ^ k : Nat) : Int) - 1)) >>> k := by
  unfold pow2Div
  rw [if_pos ha]

/-- Pow2 division correctness: the biased shift equals truncating division
    by `2^k` for every integer (including negatives, where floor division
    would be one too low) and every exponent. -/
theorem pow2_div_correct (a : Int) (k : Nat) :
    pow2Div a k = Int.tdiv a ((2 ^ k : Nat) : Int) := by
  have hb : 0 < ((2 ^ k : Nat) : Int) := by
    have h2k : 0 < 2 ^ k := Nat.pow_pos (by decide)
    exact Int.natCast_pos.mpr h2k
  unfold pow2Div
  by_cases ha : a < 0
  · rw [if_pos ha, Int.shiftRight_eq_div_pow]
    have hbiased := ediv_add_sub_one hb a
    rw [hbiased, Int.tdiv_eq_ediv]
    have hs : (((2 ^ k : Nat) : Int)).sign = 1 := Int.sign_eq_one_of_pos hb
    by_cases hd : ((2 ^ k : Nat) : Int) ∣ a
    · have hc : (0 ≤ a ∨ ((2 ^ k : Nat) : Int) ∣ a) := Or.inr hd
      rw [if_pos hc, if_pos hd]
    · have hc : ¬ (0 ≤ a ∨ ((2 ^ k : Nat) : Int) ∣ a) := by omega
      rw [if_neg hc, if_neg hd, hs]
  · have ha0 : 0 ≤ a := by omega
    rw [if_neg ha]
    simp only [Int.add_zero]
    rw [Int.shiftRight_eq_div_pow, Int.tdiv_eq_ediv]
    have hc : (0 ≤ a ∨ ((2 ^ k : Nat) : Int) ∣ a) := Or.inl ha0
    rw [if_pos hc]
    simp

/-- `pow2_div_correct` with the divisor written as an `Int` power. -/
theorem pow2_div_correct_int_pow (a : Int) (k : Nat) :
    pow2Div a k = Int.tdiv a ((2 : Int) ^ k) := by
  have h := pow2_div_correct a k
  have hcast : ((2 ^ k : Nat) : Int) = (2 : Int) ^ k := by simp
  rwa [hcast] at h

/-- Unsigned pow2 division: a logical shift right is exactly division
    by `2^k` in `Nat` (no sign correction needed). -/
def pow2DivNat (a : Nat) (k : Nat) : Nat :=
  a >>> k

theorem pow2_div_nat_correct (a : Nat) (k : Nat) :
    pow2DivNat a k = a / 2 ^ k :=
  Nat.shiftRight_eq_div_pow a k

/-- Concrete negative case: `-7 / 2` truncates toward zero to `-3`. -/
theorem pow2_div_neg_seven : pow2Div (-7) 1 = -3 := rfl

/-- The truncating quotient the specification requires. -/
theorem tdiv_neg_seven_two : Int.tdiv (-7 : Int) 2 = -3 := rfl

/-- Floor (Euclidean) division would give `-4` here; the bias exists
    exactly to avoid this off-by-one on negative operands. -/
theorem floor_div_neg_seven_two : (-7 : Int) / 2 = -4 := rfl

/-- The biased pow2 rewrite is not the floor shift on negative operands. -/
theorem pow2_div_neg_seven_ne_floor : pow2Div (-7) 1 ≠ (-7 : Int) / 2 := by
  rw [pow2_div_neg_seven, floor_div_neg_seven_two]
  decide

/-- Edge case: a negative operand smaller in magnitude than the divisor
    truncates to zero (the bias must not turn it into a spurious `-1`). -/
theorem pow2_div_neg_one_eight : pow2Div (-1) 3 = 0 := rfl

/-- Edge case at a non-dividing negative multiple: `-9 / 4` truncates
    to `-2`, where floor division gives `-3`. -/
theorem pow2_div_neg_nine_four : pow2Div (-9) 2 = -2 := rfl

/-- Dividing by `2^0 = 1` is the identity. -/
theorem pow2Div_zero (a : Int) : pow2Div a 0 = a := by
  have h := pow2_div_correct a 0
  simpa using h

/-- A larger concrete trace through the general theorem. -/
theorem pow2_div_concrete_trace : pow2Div (-100) 4 = Int.tdiv (-100 : Int) 16 :=
  pow2_div_correct_int_pow (-100) 4

/-! ## Intervals -/

/-- A closed integer interval `[lo, hi]`, in the style of CompCert's
    value-analysis intervals. -/
structure Interval where
  lo : Int
  hi : Int
  deriving DecidableEq, Repr

/-- Membership: `v` lies between the bounds (inclusive). An `abbrev` so
    instance search can unfold it for `Decidable`. -/
abbrev Interval.Mem (I : Interval) (v : Int) : Prop :=
  I.lo ≤ v ∧ v ≤ I.hi

/-- Boolean membership test. -/
def Interval.contains (I : Interval) (v : Int) : Bool :=
  decide (I.Mem v)

theorem Interval.contains_eq_true_iff {I : Interval} {v : Int} :
    I.contains v = true ↔ I.Mem v := by
  simp [Interval.contains, Interval.Mem]

/-- The interval (syntactic bounds) order: `I.Subset J` when `J`'s bounds
    are at least as wide as `I`'s on both sides. This is the `≤` relation
    used by the elision shape (an inner interval inside an outer one). -/
def Interval.Subset (I J : Interval) : Prop :=
  J.lo ≤ I.lo ∧ I.hi ≤ J.hi

theorem Interval.subset_iff {I J : Interval} :
    I.Subset J ↔ J.lo ≤ I.lo ∧ I.hi ≤ J.hi :=
  Iff.rfl

theorem Interval.Subset.mem {I J : Interval} (h : I.Subset J) {v : Int}
    (hv : I.Mem v) : J.Mem v := by
  obtain ⟨h1, h2⟩ := h
  obtain ⟨h3, h4⟩ := hv
  exact ⟨by omega, by omega⟩

theorem Interval.subset_refl (I : Interval) : I.Subset I :=
  ⟨by omega, by omega⟩

theorem Interval.subset_trans {I J K : Interval}
    (hij : I.Subset J) (hjk : J.Subset K) : I.Subset K := by
  obtain ⟨h1, h2⟩ := hij
  obtain ⟨h3, h4⟩ := hjk
  exact ⟨by omega, by omega⟩

/-- Interval addition: `[lo1+lo2, hi1+hi2]`. -/
def Interval.add (I J : Interval) : Interval :=
  ⟨I.lo + J.lo, I.hi + J.hi⟩

/-- Interval subtraction: `[lo1-hi2, hi1-lo2]`. -/
def Interval.sub (I J : Interval) : Interval :=
  ⟨I.lo - J.hi, I.hi - J.lo⟩

/-- Interval negation: `[-hi, -lo]`. -/
def Interval.neg (I : Interval) : Interval :=
  ⟨-I.hi, -I.lo⟩

/-- Interval multiplication: the hull of the four corner products. -/
def Interval.mul (I J : Interval) : Interval :=
  ⟨min (min (I.lo * J.lo) (I.lo * J.hi)) (min (I.hi * J.lo) (I.hi * J.hi)),
   max (max (I.lo * J.lo) (I.lo * J.hi)) (max (I.hi * J.lo) (I.hi * J.hi))⟩

theorem Interval.mem_add {I J : Interval} {a b : Int}
    (ha : I.Mem a) (hb : J.Mem b) : (I.add J).Mem (a + b) := by
  obtain ⟨ha1, ha2⟩ := ha
  obtain ⟨hb1, hb2⟩ := hb
  constructor
  · show I.lo + J.lo ≤ a + b
    omega
  · show a + b ≤ I.hi + J.hi
    omega

theorem Interval.mem_sub {I J : Interval} {a b : Int}
    (ha : I.Mem a) (hb : J.Mem b) : (I.sub J).Mem (a - b) := by
  obtain ⟨ha1, ha2⟩ := ha
  obtain ⟨hb1, hb2⟩ := hb
  constructor
  · show I.lo - J.hi ≤ a - b
    omega
  · show a - b ≤ I.hi - J.lo
    omega

theorem Interval.mem_neg {I : Interval} {a : Int}
    (ha : I.Mem a) : (I.neg).Mem (-a) := by
  obtain ⟨ha1, ha2⟩ := ha
  constructor
  · show -I.hi ≤ -a
    omega
  · show -a ≤ -I.lo
    omega

private theorem mul_le_max_corner {a b lo1 hi1 lo2 hi2 : Int}
    (ha : lo1 ≤ a ∧ a ≤ hi1) (hb : lo2 ≤ b ∧ b ≤ hi2) :
    a * b ≤ max (max (lo1 * lo2) (lo1 * hi2)) (max (hi1 * lo2) (hi1 * hi2)) := by
  by_cases hb0 : 0 ≤ b
  · have h1 : a * b ≤ hi1 * b := Int.mul_le_mul_of_nonneg_right ha.2 hb0
    by_cases hh : 0 ≤ hi1
    · have h2 : hi1 * b ≤ hi1 * hi2 := Int.mul_le_mul_of_nonneg_left hb.2 hh
      omega
    · have hh' : hi1 ≤ 0 := by omega
      have h2 : hi1 * b ≤ hi1 * lo2 := Int.mul_le_mul_of_nonpos_left hh' hb.1
      omega
  · have hb0' : b ≤ 0 := by omega
    have h1 : a * b ≤ lo1 * b := Int.mul_le_mul_of_nonpos_right ha.1 hb0'
    by_cases hl : 0 ≤ lo1
    · have h2 : lo1 * b ≤ lo1 * hi2 := Int.mul_le_mul_of_nonneg_left hb.2 hl
      omega
    · have hl' : lo1 ≤ 0 := by omega
      have h2 : lo1 * b ≤ lo1 * lo2 := Int.mul_le_mul_of_nonpos_left hl' hb.1
      omega

private theorem min_corner_le_mul {a b lo1 hi1 lo2 hi2 : Int}
    (ha : lo1 ≤ a ∧ a ≤ hi1) (hb : lo2 ≤ b ∧ b ≤ hi2) :
    min (min (lo1 * lo2) (lo1 * hi2)) (min (hi1 * lo2) (hi1 * hi2)) ≤ a * b := by
  by_cases hb0 : 0 ≤ b
  · have h1 : lo1 * b ≤ a * b := Int.mul_le_mul_of_nonneg_right ha.1 hb0
    by_cases hl : 0 ≤ lo1
    · have h2 : lo1 * lo2 ≤ lo1 * b := Int.mul_le_mul_of_nonneg_left hb.1 hl
      omega
    · have hl' : lo1 ≤ 0 := by omega
      have h2 : lo1 * hi2 ≤ lo1 * b := Int.mul_le_mul_of_nonpos_left hl' hb.2
      omega
  · have hb0' : b ≤ 0 := by omega
    have h1 : hi1 * b ≤ a * b := Int.mul_le_mul_of_nonpos_right ha.2 hb0'
    by_cases hh : 0 ≤ hi1
    · have h2 : hi1 * lo2 ≤ hi1 * b := Int.mul_le_mul_of_nonneg_left hb.1 hh
      omega
    · have hh' : hi1 ≤ 0 := by omega
      have h2 : hi1 * hi2 ≤ hi1 * b := Int.mul_le_mul_of_nonpos_left hh' hb.2
      omega

/-- Soundness of interval multiplication: the product lies in the
    corner-product hull. -/
theorem Interval.mem_mul {I J : Interval} {a b : Int}
    (ha : I.Mem a) (hb : J.Mem b) : (I.mul J).Mem (a * b) :=
  ⟨min_corner_le_mul ha hb, mul_le_max_corner ha hb⟩

/-- The interval of values of a scalar type, `[ty.lo, ty.hi]`. -/
def Interval.ofTy (ty : Ty) : Interval :=
  ⟨ty.lo, ty.hi⟩

theorem mem_ofTy_iff_inRange {ty : Ty} {v : Int} :
    (Interval.ofTy ty).Mem v ↔ inRange ty v = true := by
  show (ty.lo ≤ v ∧ v ≤ ty.hi) ↔ inRange ty v = true
  simp [inRange]

/-! ## Bounds elision (L2)

    CompCert/Alive2 shape: interval facts about the index imply the
    emitted bounds guard does not fire, so the elided load is safe
    (SPEC 11, trap T0001, cannot occur). -/

/-- If the index's interval lies in `[0, len)`, the reflected emitted
    bounds guard `if (index >= len) boofhead_bounds(...)` does not fire:
    the index is non-negative and below the length. -/
theorem bounds_elision_guard_quiet {I : Interval} {idx : Int} {len : Nat}
    (hmem : I.Mem idx) (hsub : I.Subset ⟨0, (len : Int) - 1⟩) :
    Cmp.firesNat .ge idx.toNat len = false ∧ 0 ≤ idx ∧ idx.toNat < len := by
  have hmemJ := hsub.mem hmem
  have h0 : 0 ≤ idx := hmemJ.1
  have hhi : idx ≤ (len : Int) - 1 := hmemJ.2
  have hlt : idx.toNat < len := by omega
  refine ⟨?_, h0, hlt⟩
  simp [Cmp.firesNat, show ¬ (idx.toNat ≥ len) by omega]

/-- The same elision, with the subset fact expanded to the two bound
    facts a compiler analysis would supply. -/
theorem bounds_elision_guard_quiet' {I : Interval} {idx : Int} {len : Nat}
    (hmem : I.Mem idx) (hlo : 0 ≤ I.lo) (hhi : I.hi < (len : Int)) :
    Cmp.firesNat .ge idx.toNat len = false ∧ 0 ≤ idx ∧ idx.toNat < len := by
  refine bounds_elision_guard_quiet hmem ⟨hlo, ?_⟩
  show I.hi ≤ (len : Int) - 1
  omega

/-- The elided load itself is safe: under the same interval fact,
    `loadList` (the reflected slice access of the Emitted model) returns
    a value instead of trapping with `.bounds`. -/
theorem bounds_elision_load_ok {I : Interval} {idx : Int} {xs : List Int}
    (hmem : I.Mem idx) (hsub : I.Subset ⟨0, (xs.length : Int) - 1⟩) :
    ∃ v, loadList xs idx = .ok v := by
  obtain ⟨_, h0, hlt⟩ := bounds_elision_guard_quiet hmem hsub
  refine ⟨xs[idx.toNat]'hlt, ?_⟩
  unfold loadList
  rw [dif_pos ⟨h0, hlt⟩]

/-! ## Overflow elision (L2)

    If the interval result of an operation is contained in the type
    range, the checked `evalArith` returns the plain result, so the
    overflow branch (SPEC 11, trap T0002) cannot fire and may be dropped. -/

theorem evalArith_add_ok_of_interval {ty : Ty} {Ia Ib : Interval} {a b : Int}
    (ha : Ia.Mem a) (hb : Ib.Mem b)
    (hsub : (Ia.add Ib).Subset (Interval.ofTy ty)) :
    evalArith .add ty a b = .ok (a + b) := by
  have hmem := (Interval.mem_add ha hb)
  have hty := hsub.mem hmem
  have hr : inRange ty (a + b) = true := mem_ofTy_iff_inRange.mp hty
  unfold evalArith
  simp [hr]

theorem evalArith_sub_ok_of_interval {ty : Ty} {Ia Ib : Interval} {a b : Int}
    (ha : Ia.Mem a) (hb : Ib.Mem b)
    (hsub : (Ia.sub Ib).Subset (Interval.ofTy ty)) :
    evalArith .sub ty a b = .ok (a - b) := by
  have hmem := (Interval.mem_sub ha hb)
  have hty := hsub.mem hmem
  have hr : inRange ty (a - b) = true := mem_ofTy_iff_inRange.mp hty
  unfold evalArith
  simp [hr]

theorem evalArith_mul_ok_of_interval {ty : Ty} {Ia Ib : Interval} {a b : Int}
    (ha : Ia.Mem a) (hb : Ib.Mem b)
    (hsub : (Ia.mul Ib).Subset (Interval.ofTy ty)) :
    evalArith .mul ty a b = .ok (a * b) := by
  have hmem := (Interval.mem_mul ha hb)
  have hty := hsub.mem hmem
  have hr : inRange ty (a * b) = true := mem_ofTy_iff_inRange.mp hty
  unfold evalArith
  simp [hr]

/-- Expanded-bounds form for addition: the two endpoint facts a compiler
    analysis would supply. -/
theorem evalArith_add_ok_of_bounds {ty : Ty} {Ia Ib : Interval} {a b : Int}
    (ha : Ia.Mem a) (hb : Ib.Mem b)
    (hlo : ty.lo ≤ Ia.lo + Ib.lo) (hhi : Ia.hi + Ib.hi ≤ ty.hi) :
    evalArith .add ty a b = .ok (a + b) :=
  evalArith_add_ok_of_interval ha hb ⟨hlo, hhi⟩

/-- Expanded-bounds form for subtraction. -/
theorem evalArith_sub_ok_of_bounds {ty : Ty} {Ia Ib : Interval} {a b : Int}
    (ha : Ia.Mem a) (hb : Ib.Mem b)
    (hlo : ty.lo ≤ Ia.lo - Ib.hi) (hhi : Ia.hi - Ib.lo ≤ ty.hi) :
    evalArith .sub ty a b = .ok (a - b) :=
  evalArith_sub_ok_of_interval ha hb ⟨hlo, hhi⟩

/-! ## Concrete traces and bad cases

    The bad-case theorems below are the mutant targets: weakening an
    elision hypothesis (e.g. allowing `hi = len`, or an interval result
    escaping the type range) makes the corresponding elision theorem
    false, and these traces pin down why. -/

/-- Concrete quiet guard: index `3` in a length-8 slice is in bounds. -/
theorem concrete_bounds_guard_quiet : Cmp.firesNat .ge 3 8 = false := rfl

/-- Concrete elided load returning the third element. -/
theorem concrete_load_ok : loadList [10, 20, 30] 1 = .ok 20 := rfl

/-- Boundary bad case: `index = len` fires the emitted `>=` guard.
    An interval with `hi = len` therefore does **not** justify elision;
    `[0, len)` cannot be weakened to `[0, len]`. -/
theorem interval_at_len_guard_fires : Cmp.firesNat .ge 5 5 = true := rfl

/-- The interval `[0, len]` always contains the escaping index `len`,
    at which the guard fires. Usable as a mutant: any elision rule
    accepting `hi ≤ len` is refuted by this index. -/
theorem escaping_interval_guard_fires (len : Nat) :
    ∃ idx : Int, (⟨0, (len : Int)⟩ : Interval).Mem idx ∧
      Cmp.firesNat .ge idx.toNat len = true := by
  refine ⟨(len : Int), ⟨Int.natCast_nonneg len, ?_⟩, ?_⟩
  · show (len : Int) ≤ (len : Int)
    omega
  · simp [Cmp.firesNat]

/-- `[0, 5]` is not a subset of `[0, 5)` (written `[0, (5:Int)-1]`):
    the subset hypothesis of `bounds_elision_guard_quiet` fails. -/
theorem escaping_interval_not_subset :
    ¬ (⟨0, 5⟩ : Interval).Subset ⟨0, ((5 : Nat) : Int) - 1⟩ := by
  intro h
  have h2 : (5 : Int) ≤ ((5 : Nat) : Int) - 1 := h.2
  omega

/-- The escaping load itself traps with `.bounds` in the Emitted model. -/
theorem escaping_index_load_traps : loadList [10, 20] 2 = .trapped .bounds := rfl

/-- Concrete overflow trap just past the `i8` ceiling. -/
theorem concrete_add_overflow_traps : evalArith .add .i8 127 1 = .trapped .overflow := rfl

/-- Concrete checked add at the ceiling stays in range. -/
theorem concrete_add_at_ceiling_ok : evalArith .add .i8 100 27 = .ok 127 := rfl

/-- Concrete unsigned overflow: `16 * 16` does not fit in `u8`. -/
theorem concrete_mul_overflow_traps : evalArith .mul .u8 16 16 = .trapped .overflow := rfl

/-- The add interval `[100,127] + [1,10] = [101,137]` escapes `i8`, so
    its subset hypothesis fails — matching the trap above. Mutant target
    for weakening the `hi` side of `evalArith_add_ok_of_interval`. -/
theorem escaping_add_interval_not_subset :
    ¬ ((⟨100, 127⟩ : Interval).add ⟨1, 10⟩).Subset (Interval.ofTy .i8) := by
  intro h
  have h2 : (137 : Int) ≤ 127 := h.2
  omega

/-- A concrete elision discharged through the interval theorem:
    `100 + 27` with operand intervals inside `i8`. -/
theorem concrete_interval_add_elision :
    evalArith .add .i8 100 27 = .ok (100 + 27) :=
  evalArith_add_ok_of_interval (Ia := ⟨90, 100⟩) (Ib := ⟨20, 27⟩)
    ⟨by decide, by decide⟩ ⟨by decide, by decide⟩ ⟨by decide, by decide⟩

end BoofheadLean.Optimizer
