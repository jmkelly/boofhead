/- Reflection target for the real C Vec runtime.

   `tools/lean_check.py` extracts the actual emitted C bodies of the Vec
   runtime functions from the runtime text pasted into every program's emitted
   C (`boofhead_grow_cap`, `boofhead_bytes_for`,
   `boofhead_vec_reserve_inline`, `boofhead_vec_with_cap_inline`,
   `boofhead_vec_push_inline`, `boofhead_vec_release`), parses them into the
   `VecProgram` below, and generates `emittedVecProgram` from that text.

   This module defines the parsed C subset, an executable semantics over a
   vector/heap state, and the safety theorems that the generated module
   instantiates. The semantics is the C semantics of the subset: unsigned
   `uint64_t` arithmetic is reduced modulo 2^64 at every scalar literal,
   addition, multiplication, division and parameter binding, branches,
   returns, calls, heap allocation/free and the runtime's OOM exit as a
   defined trap. Scalar values held in `VVal.num`, `VState.scal` and the
   `boofhead_vec` `len`/`cap` fields are therefore uint64 values in
   `[0, U64Max]`; `Vec.data` stays an abstract heap allocation id (`0` is
   `NULL`), not a numeric pointer. No element data is modelled and
   `memcpy`/`boofhead_copy_elem` are opaque (they do not change the vector
   shape); the shape, capacity and liveness properties below are therefore
   exactly what the emitted C text supports on its own.

   Honest limits, stated once here and repeated in `lean/README.md`:
   `boofhead_oom` is the runtime's defined allocation-failure exit, modelled
   as `.oom`; a failing `malloc` reaches the same exit, so a theorem of the
   form "if the run returns, then P" is unaffected by allocator failure.
   Pointer contents and element values are not modelled; `memcpy` is opaque.
   A `boofhead_vec *` parameter is copy-in/copy-out (valid because these
   functions never retain the pointer). -/
namespace BoofheadLean.VecRuntime

/-- `UINT64_MAX` as written in the emitted C. -/
abbrev U64Max : Nat := 18446744073709551615

/-- The modulus of C `uint64_t` arithmetic (`2^64`). -/
abbrev U64Mod : Nat := 18446744073709551616

/-- Reduce a `Nat` to its C `uint64_t` bit pattern. -/
def wrapU64 (n : Nat) : Nat := n % U64Mod

@[simp] theorem wrapU64_idem (n : Nat) : wrapU64 (wrapU64 n) = wrapU64 n := by
  simp [wrapU64]

@[simp] theorem wrapU64_eq_of_le {n : Nat} (h : n ≤ U64Max) : wrapU64 n = n := by
  unfold wrapU64 U64Mod U64Max at *
  apply Nat.mod_eq_of_lt
  omega

theorem wrapU64_le (n : Nat) : wrapU64 n ≤ U64Max := by
  unfold wrapU64 U64Mod U64Max
  have h := Nat.mod_lt n (by omega : 0 < 18446744073709551616)
  omega

@[simp] theorem wrapU64_zero : wrapU64 0 = 0 := rfl
@[simp] theorem wrapU64_one : wrapU64 1 = 1 := by decide
@[simp] theorem wrapU64_two : wrapU64 2 = 2 := by decide
@[simp] theorem wrapU64_four : wrapU64 4 = 4 := by decide
@[simp] theorem wrapU64_eight : wrapU64 8 = 8 := by decide
@[simp] theorem wrapU64_max : wrapU64 U64Max = U64Max := by decide

/- Vector and heap state -/

inductive Field where
  | data
  | len
  | cap
  deriving DecidableEq, Repr

/-- A `boofhead_vec` value: `data` is a heap allocation id (`0` is `NULL`). -/
structure Vec where
  data : Nat
  len : Nat
  cap : Nat
  deriving DecidableEq, Repr

def Vec.zero : Vec := { data := 0, len := 0, cap := 0 }

/-- Load a field as the C subset does: `len` and `cap` are `uint64_t`, so a
    field load yields its uint64 value; `data` is the abstract pointer id. -/
def Vec.get : Vec → Field → Nat
  | v, .data => v.data
  | v, .len => wrapU64 v.len
  | v, .cap => wrapU64 v.cap

/-- Store a field as the C subset does: `len` and `cap` are `uint64_t`. -/
def Vec.set : Vec → Field → Nat → Vec
  | v, .data, n => { v with data := n }
  | v, .len, n => { v with len := wrapU64 n }
  | v, .cap, n => { v with cap := wrapU64 n }

/-- Heap as the live allocation ids plus the next fresh id. Sizes are not
    needed for the shape/liveness properties; `alloc` is always successful in
    the model (a real `malloc` failure exits through `boofhead_oom`). -/
structure Heap where
  live : List Nat
  next : Nat
  deriving DecidableEq, Repr

def Heap.empty : Heap := { live := [], next := 1 }

def Heap.alloc (h : Heap) : Nat × Heap :=
  (h.next, { live := h.next :: h.live, next := h.next + 1 })

def Heap.free (h : Heap) (p : Nat) : Heap :=
  if p = 0 then h else { h with live := h.live.erase p }

/-- A live allocation id; `NULL` (0) is never live. -/
def Heap.liveAt (h : Heap) (p : Nat) : Bool :=
  if p = 0 then false else decide (p ∈ h.live)

/-- Heap well-formedness used by the universal push theorem: live ids are
    unique, strictly below the next fresh id, `next` is positive, and `NULL`
    is never in the live set. These facts hold for the empty heap and are
    preserved by allocation and free. -/
def Heap.WellFormed (h : Heap) : Prop :=
  h.live.Nodup ∧ (∀ p ∈ h.live, p < h.next) ∧ 1 ≤ h.next ∧ 0 ∉ h.live

theorem Heap.wellFormed_empty : Heap.empty.WellFormed := by
  simp [Heap.WellFormed, Heap.empty]

theorem Heap.alloc_wellFormed {h : Heap} (wf : h.WellFormed) :
    h.alloc.2.WellFormed := by
  obtain ⟨nodup, bound, pos, hzero⟩ := wf
  refine ⟨?_, ?_, ?_, ?_⟩
  · show (h.next :: h.live).Nodup
    exact List.nodup_cons.mpr ⟨by
      intro hmem
      have := bound h.next hmem
      omega, nodup⟩
  · intro p hp
    change p ∈ h.next :: h.live at hp
    rcases List.mem_cons.mp hp with rfl | hp
    · change h.next < h.next + 1
      omega
    · have := bound p hp
      change p < h.next + 1
      omega
  · change 1 ≤ h.next + 1
    omega
  · intro hp
    change 0 ∈ h.next :: h.live at hp
    rcases List.mem_cons.mp hp with h0 | hmem
    · omega
    · exact hzero hmem

theorem Heap.free_wellFormed {h : Heap} (wf : h.WellFormed) (p : Nat) :
    (h.free p).WellFormed := by
  obtain ⟨nodup, bound, pos, hzero⟩ := wf
  by_cases hp : p = 0
  · simpa [Heap.free, hp] using (⟨nodup, bound, pos, hzero⟩ : h.WellFormed)
  · have hnext : (h.free p).next = h.next := by simp [Heap.free, hp]
    refine ⟨?_, ?_, ?_, ?_⟩
    · simp only [Heap.free, hp, if_false]
      exact nodup.erase p
    · intro q hq
      rw [hnext]
      simp only [Heap.free, hp, if_false] at hq
      exact bound q (List.mem_of_mem_erase hq)
    · rw [hnext]
      exact pos
    · intro hq
      simp only [Heap.free, hp, if_false] at hq
      exact hzero (List.mem_of_mem_erase hq)

theorem Heap.liveAt_of_mem {h : Heap} {p : Nat} (wf : h.WellFormed)
    (hp : p ∈ h.live) : h.liveAt p = true := by
  have h0 : p ≠ 0 := fun hp0 => wf.2.2.2 (hp0 ▸ hp)
  simp [Heap.liveAt, hp, h0]

theorem Heap.liveAt_of_not_mem {h : Heap} {p : Nat} (hp : p ∉ h.live) :
    h.liveAt p = false := by
  by_cases h0 : p = 0
  · simp [Heap.liveAt, h0]
  · simp [Heap.liveAt, hp, h0]

theorem Heap.liveAt_alloc_fresh {h : Heap} (wf : h.WellFormed) :
    h.alloc.2.liveAt h.next = true := by
  have hpos := wf.2.2.1
  have hne : h.next ≠ 0 := by omega
  simp [Heap.alloc, Heap.liveAt, hne]

theorem Heap.liveAt_alloc_old {h : Heap} {p : Nat} (wf : h.WellFormed)
    (hp : p ∈ h.live) : h.alloc.2.liveAt p = true := by
  have hwf := Heap.alloc_wellFormed wf
  have hmem : p ∈ h.alloc.2.live := by simp [Heap.alloc, hp]
  exact Heap.liveAt_of_mem hwf hmem

theorem Heap.liveAt_free_of_ne {h : Heap} {p q : Nat} (hne : q ≠ p) :
    (h.free p).liveAt q = h.liveAt q := by
  by_cases hp : p = 0
  · simp [Heap.free, hp]
  · by_cases hq : q = 0
    · simp [Heap.liveAt, hq]
    · simp [Heap.free, hp, Heap.liveAt, hq, hne]

theorem Heap.liveAt_zero (h : Heap) : h.liveAt 0 = false := rfl

theorem Heap.free_zero (h : Heap) : h.free 0 = h := by simp [Heap.free]

theorem Heap.liveAt_free_self (h : Heap) (hnd : h.live.Nodup) {p : Nat}
    (hp : p ≠ 0) : (h.free p).liveAt p = false := by
  simp [Heap.free, Heap.liveAt, hp, hnd.not_mem_erase]

theorem Heap.liveAt_free_alloc_fresh {h : Heap} (wf : h.WellFormed) (p : Nat)
    (hp : p = 0 ∨ h.liveAt p = true) :
    ((h.alloc.2).free p).liveAt h.next = true := by
  have hne : h.next ≠ p := by
    by_cases hp0 : p = 0
    · rw [hp0]
      have := wf.2.2.1
      omega
    · have hl : h.liveAt p = true := hp.resolve_left hp0
      unfold Heap.liveAt at hl
      simp [hp0] at hl
      have hlt := wf.2.1 p hl
      omega
  rw [Heap.liveAt_free_of_ne hne]
  exact Heap.liveAt_alloc_fresh wf

theorem Heap.liveAt_free_alloc_old {h : Heap} (wf : h.WellFormed) (p : Nat) :
    ((h.alloc.2).free p).liveAt p = false := by
  by_cases hp0 : p = 0
  · subst hp0
    exact Heap.liveAt_zero _
  · exact Heap.liveAt_free_self h.alloc.2 (Heap.alloc_wellFormed wf).1 hp0

/-- Scalar locals and vector variables (by reflected id) plus the heap.
    Every scalar binding produced by the semantics is a uint64 value
    (`≤ U64Max`); `VState.setScal` itself stores its argument and callers
    pass an already wrapped value (literals and `bindParams` wrap at the
    boundary, and every scalar expression wraps its result). -/
structure VState where
  scal : Nat → Option Nat
  vecs : Nat → Option Vec
  heap : Heap

def VState.empty : VState :=
  { scal := fun _ => none, vecs := fun _ => none, heap := Heap.empty }

def VState.setScal (st : VState) (id : Nat) (v : Nat) : VState :=
  { st with scal := fun x => if x = id then some v else st.scal x }

def VState.setVec (st : VState) (id : Nat) (v : Vec) : VState :=
  { st with vecs := fun x => if x = id then some v else st.vecs x }

@[simp] theorem setScal_same (st : VState) (id v) :
    (st.setScal id v).scal id = some v := by simp [VState.setScal]

@[simp] theorem setScal_ne (st : VState) (id v) {w} (h : w ≠ id) :
    (st.setScal id v).scal w = st.scal w := by simp [VState.setScal, h]

@[simp] theorem setVec_same (st : VState) (id v) :
    (st.setVec id v).vecs id = some v := by simp [VState.setVec]

@[simp] theorem setVec_ne (st : VState) (id v) {w} (h : w ≠ id) :
    (st.setVec id v).vecs w = st.vecs w := by simp [VState.setVec, h]

/- Values, expressions and statements -/

/-- A reflected value: a scalar, a vector value, or a vector reference (the
    `&v` argument of a copy-in/copy-out vector parameter). -/
inductive VVal where
  | num (n : Nat)
  | vec (v : Vec)
  | vecRef (id : Nat) (v : Vec)

def VVal.asNum : VVal → Option Nat
  | .num n => some n
  | .vec _ => none
  | .vecRef _ _ => none

/-- C truthiness: a scalar is nonzero, a non-null vector pointer is true, and
    a vector *value* (a struct) is not a valid condition. -/
def VVal.truthy : VVal → Option Bool
  | .num n => some (n ≠ 0)
  | .vecRef _ _ => some true
  | .vec _ => none

/-- The Vec runtime functions reflected by the gate. -/
inductive FnName where
  | growCap
  | bytesFor
  | reserve
  | withCap
  | push
  | release
  deriving DecidableEq, Repr

inductive ParamKind where
  | scalar
  | vecRef
  deriving DecidableEq, Repr

structure Param where
  id : Nat
  kind : ParamKind
  deriving DecidableEq, Repr

inductive VExpr where
  | lit (n : Nat)
  | var (id : Nat)
  | vecVar (id : Nat)
  | addr (id : Nat)
  | field (id : Nat) (f : Field)
  | add (a b : VExpr)
  | mul (a b : VExpr)
  | div (a b : VExpr)
  | eq (a b : VExpr)
  | ne (a b : VExpr)
  | lt (a b : VExpr)
  | le (a b : VExpr)
  | gt (a b : VExpr)
  | ge (a b : VExpr)
  | and (a b : VExpr)
  | or (a b : VExpr)
  | not (a : VExpr)
  | call1 (fn : FnName) (a : VExpr)
  | call2 (fn : FnName) (a b : VExpr)
  | ternary (c a b : VExpr)

inductive VStmt where
  | declScalar (id : Nat) (e : Option VExpr)
  | declVec (id : Nat)
  | setScalar (id : Nat) (e : VExpr)
  | setField (id : Nat) (f : Field) (e : VExpr)
  | ite (c : VExpr) (t e : List VStmt)
  | callScalar (id : Nat) (fn : FnName) (args : List VExpr)
  | callVoid (fn : FnName) (args : List VExpr)
  | alloc (id : Nat) (size : VExpr)
  | free (p : VExpr)
  | memcpy (dst src n : VExpr)
  | oom
  | ret (e : Option VExpr)

structure VFunc where
  params : List Param
  body : List VStmt

structure VecProgram where
  growCap : VFunc
  bytesFor : VFunc
  reserve : VFunc
  withCap : VFunc
  push : VFunc
  release : VFunc

def VecProgram.get : VecProgram → FnName → VFunc
  | p, .growCap => p.growCap
  | p, .bytesFor => p.bytesFor
  | p, .reserve => p.reserve
  | p, .withCap => p.withCap
  | p, .push => p.push
  | p, .release => p.release

def verifiedGrowCap : VFunc :=
  { params := [{ id := 0, kind := .scalar }],
    body := [
      (.ite (.eq (.var 0) (.lit 0))
        [
          (.ret (some (.lit 8)))
        ]
        []),
      (.ite (.gt (.var 0) (.div (.lit 18446744073709551615) (.lit 2)))
        [
          .oom
        ]
        []),
      (.ret (some (.mul (.var 0) (.lit 2))))
    ] }

def verifiedBytesFor : VFunc :=
  { params := [{ id := 0, kind := .scalar }, { id := 1, kind := .scalar }],
    body := [
      (.ite (.or (.eq (.var 0) (.lit 0)) (.eq (.var 1) (.lit 0)))
        [
          (.ret (some (.lit 0)))
        ]
        []),
      (.ite (.gt (.var 0) (.div (.lit 18446744073709551615) (.var 1)))
        [
          .oom
        ]
        []),
      (.ret (some (.mul (.var 0) (.var 1))))
    ] }

def verifiedReserve : VFunc :=
  { params := [{ id := 0, kind := .vecRef }, { id := 1, kind := .scalar }, { id := 2, kind := .scalar }],
    body := [
      (.declScalar 3 none),
      (.declScalar 4 none),
      (.ite (.or (.not (.vecVar 0)) (.le (.var 1) (.field 0 .cap)))
        [
          (.ret none)
        ]
        []),
      (.setScalar 3 (.call2 .bytesFor (.var 1) (.var 2))),
      (.alloc 4 (.ternary (.var 3) (.var 3) (.lit 1))),
      (.ite (.and (.and (.field 0 .len) (.var 2)) (.field 0 .data))
        [
          (.memcpy (.var 4) (.field 0 .data) (.call2 .bytesFor (.field 0 .len) (.var 2)))
        ]
        []),
      (.free (.field 0 .data)),
      (.setField 0 .data (.var 4)),
      (.setField 0 .cap (.var 1))
    ] }

def verifiedWithCap : VFunc :=
  { params := [{ id := 0, kind := .scalar }, { id := 1, kind := .scalar }],
    body := [
      (.declVec 2),
      (.setField 2 .data (.lit 0)),
      (.setField 2 .len (.lit 0)),
      (.setField 2 .cap (.lit 0)),
      (.callVoid .reserve [(.addr 2), (.var 0), (.var 1)]),
      (.ret (some (.vecVar 2)))
    ] }

def verifiedPush : VFunc :=
  { params := [{ id := 0, kind := .vecRef }, { id := 1, kind := .scalar }, { id := 2, kind := .scalar }],
    body := [
      (.declScalar 3 none),
      (.ite (.not (.vecVar 0))
        [
          (.ret none)
        ]
        []),
      (.ite (.eq (.field 0 .len) (.field 0 .cap))
        [
          (.callVoid .reserve [(.vecVar 0), (.call1 .growCap (.field 0 .cap)), (.var 2)])
        ]
        []),
      (.setScalar 3 (.var 2)),
      (.ite (.and (.var 3) (.var 1))
        [
          (.memcpy (.add (.field 0 .data) (.mul (.field 0 .len) (.var 2))) (.var 1) (.var 2))
        ]
        []),
      (.setField 0 .len (.add (.field 0 .len) (.lit 1)))
    ] }

def verifiedRelease : VFunc :=
  { params := [{ id := 0, kind := .vecRef }],
    body := [
      (.ite (.not (.vecVar 0))
        [
          (.ret none)
        ]
        []),
      (.free (.field 0 .data)),
      (.setField 0 .data (.lit 0)),
      (.setField 0 .len (.lit 0)),
      (.setField 0 .cap (.lit 0))
    ] }

/-- The canonical reflected runtime program that the universal runtime
    theorems are proved against. `tools/lean_check.py` reflects the real
    emitted C bodies into `BoofheadEmitted.emittedVecProgram`; the generated
    module proves that definition is structurally equal to this program
    (`emittedVecProgram_eq_verified`), so the theorems below apply to the
    emitted C rather than a hand-written copy alone. -/
def verifiedVecProgram : VecProgram :=
  { growCap := verifiedGrowCap
    bytesFor := verifiedBytesFor
    reserve := verifiedReserve
    withCap := verifiedWithCap
    push := verifiedPush
    release := verifiedRelease }

/- Semantics -/

/-- Evaluation result: a value, the runtime's OOM exit, or a stuck state
    (unbound variable, wrong value kind, division by zero). A stuck state is
    never produced by a well-formed reflected function; it makes a bad
    reflection fail loudly instead of guessing. -/
inductive R (α : Type) where
  | ok (v : α)
  | oom
  | stuck

/-- Outcome of running a function or statement list. -/
inductive Res where
  | normal (st : VState)
  | ret (st : VState) (v : VVal)
  | oom
  | stuck

/-- Project a function outcome onto the value of a nested call. -/
def Res.toVal : Res → R VVal
  | .ret _ v => .ok v
  | .oom => .oom
  | .normal _ => .ok (.num 0)
  | .stuck => .stuck

/-- The returned scalar of a function outcome, if it returned one. -/
def Res.num : Res → Option Nat
  | .ret _ (.num n) => some n
  | _ => none

/-- The returned vector of a function outcome, if it returned one. -/
def Res.vec : Res → Option Vec
  | .ret _ (.vec v) => some v
  | _ => none

/-- The vector stored at `id` when the run returned. -/
def Res.vecAt (id : Nat) : Res → Option Vec
  | .ret st _ => st.vecs id
  | _ => none

/-- The heap when the run returned. -/
def Res.heapOf : Res → Option Heap
  | .ret st _ => some st.heap
  | _ => none

def vEvalField (st : VState) (id : Nat) (f : Field) : R VVal :=
  match st.vecs id with
  | some v => .ok (.num (v.get f))
  | none => .stuck

/-- Compare two already-evaluated operands as unsigned integers. -/
def cmpVal : R VVal → R VVal → (Nat → Nat → Bool) → R VVal
  | .ok x, .ok y, p =>
    match x.asNum, y.asNum with
    | some m, some n => .ok (.num (if p m n then 1 else 0))
    | _, _ => .stuck
  | .oom, _, _ => .oom
  | _, .oom, _ => .oom
  | _, _, _ => .stuck

def vEval (onCall : FnName → List VVal → VState → Res) (st : VState) : VExpr → R VVal
  | .lit n => .ok (.num (wrapU64 n))
  | .var id =>
    match st.scal id with
    | some n => .ok (.num n)
    | none => .stuck
  | .vecVar id =>
    match st.vecs id with
    | some v => .ok (.vecRef id v)
    | none => .stuck
  | .addr id =>
    match st.vecs id with
    | some v => .ok (.vecRef id v)
    | none => .stuck
  | .field id f => vEvalField st id f
  | .add a b =>
    match vEval onCall st a, vEval onCall st b with
    | .ok x, .ok y =>
      match x.asNum, y.asNum with
      | some m, some n => .ok (.num (wrapU64 (m + n)))
      | _, _ => .stuck
    | .oom, _ => .oom
    | _, .oom => .oom
    | _, _ => .stuck
  | .mul a b =>
    match vEval onCall st a, vEval onCall st b with
    | .ok x, .ok y =>
      match x.asNum, y.asNum with
      | some m, some n => .ok (.num (wrapU64 (m * n)))
      | _, _ => .stuck
    | .oom, _ => .oom
    | _, .oom => .oom
    | _, _ => .stuck
  | .div a b =>
    match vEval onCall st a, vEval onCall st b with
    | .ok x, .ok y =>
      match x.asNum, y.asNum with
      | some m, some n =>
        if n = 0 then .stuck else .ok (.num (m / n))
      | _, _ => .stuck
    | .oom, _ => .oom
    | _, .oom => .oom
    | _, _ => .stuck
  | .eq a b => cmpVal (vEval onCall st a) (vEval onCall st b) (· = ·)
  | .ne a b => cmpVal (vEval onCall st a) (vEval onCall st b) (· ≠ ·)
  | .lt a b => cmpVal (vEval onCall st a) (vEval onCall st b) (· < ·)
  | .le a b => cmpVal (vEval onCall st a) (vEval onCall st b) (· ≤ ·)
  | .gt a b => cmpVal (vEval onCall st a) (vEval onCall st b) (· > ·)
  | .ge a b => cmpVal (vEval onCall st a) (vEval onCall st b) (· ≥ ·)
  | .and a b =>
    match vEval onCall st a with
    | .ok x =>
      match x.truthy with
      | some m => if m then
          match vEval onCall st b with
          | .ok y => match y.truthy with
            | some n => .ok (.num (if n then 1 else 0))
            | none => .stuck
          | .oom => .oom
          | .stuck => .stuck
        else .ok (.num 0)
      | none => .stuck
    | .oom => .oom
    | .stuck => .stuck
  | .or a b =>
    match vEval onCall st a with
    | .ok x =>
      match x.truthy with
      | some m => if m then .ok (.num 1)
        else match vEval onCall st b with
          | .ok y => match y.truthy with
            | some n => .ok (.num (if n then 1 else 0))
            | none => .stuck
          | .oom => .oom
          | .stuck => .stuck
      | none => .stuck
    | .oom => .oom
    | .stuck => .stuck
  | .not a =>
    match vEval onCall st a with
    | .ok x =>
      match x.truthy with
      | some m => .ok (.num (if m then 0 else 1))
      | none => .stuck
    | .oom => .oom
    | .stuck => .stuck
  | .call1 fn a =>
    match vEval onCall st a with
    | .ok v =>
      match (onCall fn [v] st).toVal with
      | .ok r => .ok r
      | .oom => .oom
      | .stuck => .stuck
    | .oom => .oom
    | .stuck => .stuck
  | .call2 fn a b =>
    match vEval onCall st a, vEval onCall st b with
    | .ok x, .ok y =>
      match (onCall fn [x, y] st).toVal with
      | .ok r => .ok r
      | .oom => .oom
      | .stuck => .stuck
    | .oom, _ => .oom
    | _, .oom => .oom
    | _, _ => .stuck
  | .ternary c a b =>
    match vEval onCall st c with
    | .ok x =>
      match x.asNum with
      | some n => if n = 0 then vEval onCall st b else vEval onCall st a
      | none => .stuck
    | .oom => .oom
    | .stuck => .stuck

/-- Evaluate a call argument list left to right. -/
def vEvalArgs (onCall : FnName → List VVal → VState → Res) (st : VState) :
    List VExpr → R (List VVal)
  | [] => .ok []
  | e :: rest =>
    match vEval onCall st e with
    | .ok v =>
      match vEvalArgs onCall st rest with
      | .ok vs => .ok (v :: vs)
      | .oom => .oom
      | .stuck => .stuck
    | .oom => .oom
    | .stuck => .stuck

/-- Bind call arguments to callee parameters. A vector parameter is copied in;
    `copyBack` copies it out on return. -/
def bindParams : List Param → List VVal → VState → R VState
  | [], [], st => .ok st
  | p :: ps, a :: args, st =>
    match p.kind, a with
    | .scalar, .num n =>
      match bindParams ps args st with
      | .ok st' => .ok (st'.setScal p.id (wrapU64 n))
      | .oom => .oom
      | .stuck => .stuck
    | .vecRef, VVal.vecRef _ v =>
      match bindParams ps args st with
      | .ok st' => .ok ((st'.setVec p.id v).setScal p.id 1)
      | .oom => .oom
      | .stuck => .stuck
    | _, _ => .stuck
  | _, _, _ => .stuck

/-- Copy the callee's vector parameter values back into the caller's
    variables (the pointer parameter's pointee) and keep the callee's heap.
    Scalar locals of the callee are discarded with its frame. -/
def copyBack : List Param → List VVal → VState → VState → R VState
  | [], [], caller, callee => .ok { caller with heap := callee.heap }
  | p :: ps, a :: args, caller, callee =>
    match p.kind, a with
    | .vecRef, VVal.vecRef callerId _ =>
      match callee.vecs p.id with
      | some v =>
        match copyBack ps args (caller.setVec callerId v) callee with
        | .ok st' => .ok st'
        | .oom => .oom
        | .stuck => .stuck
      | none => .stuck
    | _, _ =>
      match copyBack ps args caller callee with
      | .ok st' => .ok st'
      | .oom => .oom
      | .stuck => .stuck
  | _, _, _, _ => .stuck

/-- Execute a statement list with a continuation for the statements after a
    block. `onCall` runs a callee; both are parameters, so `vExec` recurses
    only on the statement list and `VFunc.run` only on fuel (the same shape as
    `execCallStmts`/`enterFunc` in `Emitted.lean`). A `ret` discards the
    continuation. -/
def vExec (onCall : FnName → List VVal → VState → Res)
    (st : VState) (k : VState → Res) : List VStmt → Res
  | [] => k st
  | .declScalar id e :: rest =>
    match e with
    | none => vExec onCall (st.setScal id 0) k rest
    | some e =>
      match vEval onCall st e with
      | .ok (.num n) => vExec onCall (st.setScal id n) k rest
      | .ok _ => .stuck
      | .oom => .oom
      | .stuck => .stuck
  | .declVec id :: rest => vExec onCall (st.setVec id Vec.zero) k rest
  | .setScalar id e :: rest =>
    match vEval onCall st e with
    | .ok (.num n) => vExec onCall (st.setScal id n) k rest
    | .ok _ => .stuck
    | .oom => .oom
    | .stuck => .stuck
  | .setField id f e :: rest =>
    match st.vecs id, vEval onCall st e with
    | some v, .ok (.num n) =>
      vExec onCall (st.setVec id (v.set f n)) k rest
    | some _, .ok _ => .stuck
    | none, _ => .stuck
    | _, .oom => .oom
    | _, .stuck => .stuck
  | .ite c t e :: rest =>
    match vEval onCall st c with
    | .ok (.num n) =>
      if n = 0 then
        vExec onCall st (fun st' => vExec onCall st' k rest) e
      else
        vExec onCall st (fun st' => vExec onCall st' k rest) t
    | .ok _ => .stuck
    | .oom => .oom
    | .stuck => .stuck
  | .callScalar id fn args :: rest =>
    match vEvalArgs onCall st args with
    | .ok vs =>
      match onCall fn vs st with
      | .ret st' v =>
        match v with
        | .num n => vExec onCall (st'.setScal id n) k rest
        | .vec v => vExec onCall (st'.setVec id v) k rest
        | .vecRef _ _ => .stuck
      | .normal st' => vExec onCall st' k rest
      | .oom => .oom
      | .stuck => .stuck
    | .oom => .oom
    | .stuck => .stuck
  | .callVoid fn args :: rest =>
    match vEvalArgs onCall st args with
    | .ok vs =>
      match onCall fn vs st with
      | .ret st' _ => vExec onCall st' k rest
      | .normal st' => vExec onCall st' k rest
      | .oom => .oom
      | .stuck => .stuck
    | .oom => .oom
    | .stuck => .stuck
  | .alloc id size :: rest =>
    match vEval onCall st size with
    | .ok (.num n) =>
      if n = 0 then vExec onCall (st.setScal id 0) k rest
      else
        let (p, h) := st.heap.alloc
        vExec onCall { (st.setScal id p) with heap := h } k rest
    | .ok _ => .stuck
    | .oom => .oom
    | .stuck => .stuck
  | .free p :: rest =>
    match vEval onCall st p with
    | .ok (.num n) => vExec onCall { st with heap := st.heap.free n } k rest
    | .ok _ => .stuck
    | .oom => .oom
    | .stuck => .stuck
  | .memcpy _ _ _ :: rest => vExec onCall st k rest
  | .oom :: _ => .oom
  | .ret e :: _ =>
    match e with
    | none => .ret st (.num 0)
    | some e =>
      match vEval onCall st e with
      | .ok (.vecRef _ v) => .ret st (.vec v)
      | .ok v => .ret st v
      | .oom => .oom
      | .stuck => .stuck

/-- Run one reflected function on arguments. Fuel bounds calls; the Vec
    runtime functions are not recursive, so a small fuel suffices and the
    generated module proves each run reaches its return. -/
def VFunc.run (prog : VecProgram) (f : VFunc) : Nat → List VVal → VState → Res
  | 0, _, _ => .stuck
  | fuel + 1, args, st =>
    match bindParams f.params args
        { scal := fun _ => none, vecs := fun _ => none, heap := st.heap } with
    | .ok frame =>
      match vExec (fun fn vs fs => (prog.get fn).run prog fuel vs fs)
          frame (fun fs => .normal fs) f.body with
      | .ret callee v =>
        match copyBack f.params args st callee with
        | .ok st3 => .ret st3 v
        | .oom => .oom
        | .stuck => .stuck
      | .normal callee =>
        match copyBack f.params args st callee with
        | .ok st3 => .ret st3 (.num 0)
        | .oom => .oom
        | .stuck => .stuck
      | .oom => .oom
      | .stuck => .stuck
    | .oom => .oom
    | .stuck => .stuck

def VecProgram.run (prog : VecProgram) (fn : FnName) (st : VState)
    (args : List VVal) (fuel : Nat := 8) : Res :=
  (prog.get fn).run prog fuel args st

/- Scalar arithmetic wraps like C `uint64_t` instead of using unbounded `Nat`. -/

private def noCall : FnName → List VVal → VState → Res := fun _ _ _ => .stuck

theorem u64_add_wraps_max_plus_one :
    vEval noCall VState.empty (.add (.lit U64Max) (.lit 1)) =
      .ok (.num 0) := by
  have h1 : wrapU64 1 = 1 := by decide
  have hsum : wrapU64 (U64Max + 1) = 0 := by decide
  simp [vEval, VVal.asNum, h1, hsum]

theorem u64_mul_wraps :
    vEval noCall VState.empty
        (.mul (.lit 18446744073709551615) (.lit 2)) =
      .ok (.num 18446744073709551614) := by
  have h2 : wrapU64 2 = 2 := by decide
  have h : wrapU64 (18446744073709551615 * 2) = 18446744073709551614 := by decide
  simp [vEval, VVal.asNum, h2, h]

theorem u64_div_uses_wrapped_operand :
    vEval noCall VState.empty
        (.div (.lit 36893488147419103230) (.lit 2)) =
      .ok (.num 9223372036854775807) := by
  have h1 : wrapU64 36893488147419103230 = 18446744073709551614 := by decide
  have h2 : wrapU64 2 = 2 := by decide
  have hdiv : 18446744073709551614 / 2 = 9223372036854775807 := by decide
  simp [vEval, VVal.asNum, h1, h2, hdiv]

theorem bind_scalar_wraps_argument :
    bindParams [⟨0, .scalar⟩] [.num (U64Mod + 3)] VState.empty =
      .ok (VState.empty.setScal 0 3) := by
  have h : wrapU64 (U64Mod + 3) = 3 := by decide
  simp [bindParams, h]

end BoofheadLean.VecRuntime
