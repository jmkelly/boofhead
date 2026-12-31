/- Universal shape/liveness theorems for the real emitted Vec runtime.

   The generated module reflects the actual emitted C bodies of the Vec
   runtime into `BoofheadEmitted.emittedVecProgram`; its `EmittedProofs`
   template proves that generated program is structurally equal to
   `verifiedVecProgram` in `BoofheadLean.VecRuntime`, and then instantiates
   the universal push invariant below.

   This module proves the component specs for the canonical runtime:
   - `verified_grow_cap_run` and `verified_bytes_for_run` (no wrap, OOM on
     overflow, exact products);
   - `verified_reserve_run_spec` (growth allocates a fresh id, frees the old
     run, updates `cap`/`data`, or returns `.oom` on the bytes guard);
   - `verified_push_run_no_grow` and `verified_push_run_grow` (complete
     call-graph evaluation of push, including nested reserve/bytes/grow);
   - `verified_push_preserves_shape`: for every well-formed heap and valid
     vector handle with `len <= cap`, a returning push yields a vector with
     `len' = len + 1`, `len' <= cap'`, `cap' <= U64Max`, a live data
     allocation, and a well-formed heap; no-growth keeps the heap/data and
     growth strictly grows capacity, allocates fresh data and frees the old
     id. -/
import BoofheadLean.VecRuntime
open BoofheadLean.VecRuntime

set_option linter.unusedSimpArgs false
set_option linter.unusedVariables false

namespace BoofheadLean.PushRuntime

def vecState (v : Vec) (h : Heap) : VState :=
  { scal := fun _ => none, vecs := fun x => if x = 0 then some v else none, heap := h }

def growCapSpec (cap : Nat) : Option Nat :=
  if wrapU64 cap = 0 then some 8
  else if wrapU64 cap > U64Max / 2 then none
  else some (wrapU64 (wrapU64 cap * 2))

theorem verified_get_growCap : verifiedVecProgram.get .growCap = verifiedGrowCap := rfl
theorem verified_get_bytesFor : verifiedVecProgram.get .bytesFor = verifiedBytesFor := rfl
theorem verified_get_reserve : verifiedVecProgram.get .reserve = verifiedReserve := rfl
theorem verified_get_withCap : verifiedVecProgram.get .withCap = verifiedWithCap := rfl
theorem verified_get_push : verifiedVecProgram.get .push = verifiedPush := rfl
theorem verified_get_release : verifiedVecProgram.get .release = verifiedRelease := rfl

theorem verified_grow_cap_run (fuel : Nat) (cap : Nat) (st : VState) :
    verifiedGrowCap.run verifiedVecProgram (fuel + 1) [.num cap] st =
      match growCapSpec cap with
      | some r => .ret st (.num r)
      | none => .oom := by
  unfold growCapSpec
  have hhalf : U64Max / 2 = 9223372036854775807 := by decide
  by_cases hc : wrapU64 cap = 0
  · simp [verifiedGrowCap, VFunc.run, bindParams, vExec, vEval, cmpVal, VState.setScal, copyBack, VVal.asNum, VVal.truthy, Res.toVal, hc, hhalf]
  · by_cases hg : wrapU64 cap > U64Max / 2
    · have hgt : wrapU64 cap > 9223372036854775807 := by omega
      simp [verifiedGrowCap, VFunc.run, bindParams, vExec, vEval, cmpVal, VState.setScal, copyBack, VVal.asNum, VVal.truthy, Res.toVal, hc, hg, hgt, hhalf]
    · have hle : wrapU64 cap ≤ 9223372036854775807 := by omega
      have hnot : ¬ 9223372036854775807 < wrapU64 cap := by omega
      simp [verifiedGrowCap, VFunc.run, bindParams, vExec, vEval, cmpVal, VState.setScal, copyBack, VVal.asNum, VVal.truthy, Res.toVal, hc, hg, hhalf, hle, hnot]

def bytesForSpec (count esize : Nat) : Option Nat :=
  if wrapU64 count = 0 ∨ wrapU64 esize = 0 then some 0
  else if wrapU64 count > U64Max / wrapU64 esize then none
  else some (wrapU64 (wrapU64 count * wrapU64 esize))

theorem verified_bytes_for_run (fuel : Nat) (count esize : Nat) (st : VState) :
    verifiedBytesFor.run verifiedVecProgram (fuel + 1) [.num count, .num esize] st =
      match bytesForSpec count esize with
      | some b => .ret st (.num b)
      | none => .oom := by
  unfold bytesForSpec
  by_cases hc : wrapU64 count = 0
  · simp [verifiedBytesFor, VFunc.run, bindParams, vExec, vEval, cmpVal, VState.setScal, copyBack, VVal.asNum, VVal.truthy, Res.toVal, hc]
  · by_cases he : wrapU64 esize = 0
    · simp [verifiedBytesFor, VFunc.run, bindParams, vExec, vEval, cmpVal, VState.setScal, copyBack, VVal.asNum, VVal.truthy, Res.toVal, hc, he]
    · by_cases hbig : wrapU64 count > U64Max / wrapU64 esize
      · simp [verifiedBytesFor, VFunc.run, bindParams, vExec, vEval, cmpVal, VState.setScal, copyBack, VVal.asNum, VVal.truthy, Res.toVal, hc, he, hbig]
      · simp [verifiedBytesFor, VFunc.run, bindParams, vExec, vEval, cmpVal, VState.setScal, copyBack, VVal.asNum, VVal.truthy, Res.toVal, hc, he, hbig]

theorem VFunc.run_ret (prog : VecProgram) (f : VFunc) (fuel : Nat)
    (args : List VVal) (st : VState) (frame callee st3 : VState) (v : VVal)
    (hbind : bindParams f.params args
      { scal := fun _ => none, vecs := fun _ => none, heap := st.heap } = .ok frame)
    (hbody : vExec (fun fn vs fs => (prog.get fn).run prog fuel vs fs)
      frame (fun fs => .normal fs) f.body = .ret callee v)
    (hcopy : copyBack f.params args st callee = .ok st3) :
    f.run prog (fuel + 1) args st = .ret st3 v := by
  simp only [VFunc.run, hbind, hbody, hcopy]

theorem VFunc.run_oom (prog : VecProgram) (f : VFunc) (fuel : Nat)
    (args : List VVal) (st : VState) (frame : VState)
    (hbind : bindParams f.params args
      { scal := fun _ => none, vecs := fun _ => none, heap := st.heap } = .ok frame)
    (hbody : vExec (fun fn vs fs => (prog.get fn).run prog fuel vs fs)
      frame (fun fs => .normal fs) f.body = .oom) :
    f.run prog (fuel + 1) args st = .oom := by
  simp only [VFunc.run, hbind, hbody]

theorem VFunc.run_normal (prog : VecProgram) (f : VFunc) (fuel : Nat)
    (args : List VVal) (st : VState) (frame callee st3 : VState)
    (hbind : bindParams f.params args
      { scal := fun _ => none, vecs := fun _ => none, heap := st.heap } = .ok frame)
    (hbody : vExec (fun fn vs fs => (prog.get fn).run prog fuel vs fs)
      frame (fun fs => .normal fs) f.body = .normal callee)
    (hcopy : copyBack f.params args st callee = .ok st3) :
    f.run prog (fuel + 1) args st = .ret st3 (.num 0) := by
  simp only [VFunc.run, hbind, hbody, hcopy]

def reserveFrame (v : Vec) (h : Heap) (cap esize : Nat) : VState :=
  { scal := fun x => if x = 0 then some 1 else if x = 1 then some (wrapU64 cap) else
      if x = 2 then some (wrapU64 esize) else none,
    vecs := fun x => if x = 0 then some v else none,
    heap := h }

theorem reserve_vExec_spec (fuel : Nat) (v : Vec) (h : Heap) (cap esize : Nat)
    (hcaple : cap ≤ U64Max) (hesle : esize ≤ U64Max)
    (hgt : wrapU64 v.cap < cap) :
    vExec (fun fn vs fs => (verifiedVecProgram.get fn).run verifiedVecProgram (fuel + 1) vs fs)
      (reserveFrame v h cap esize) (fun fs => .normal fs) verifiedReserve.body =
      match bytesForSpec cap esize with
      | none => .oom
      | some b => .normal
          { scal := fun x =>
              if x = 0 then some 1 else if x = 1 then some (wrapU64 cap) else
              if x = 2 then some (wrapU64 esize) else if x = 3 then some b else
              if x = 4 then some h.next else none,
            vecs := fun x => if x = 0 then
              some { data := h.next, len := v.len, cap := wrapU64 cap } else none,
            heap := (h.alloc.2).free v.data } := by
  have hcapw : wrapU64 cap = cap := wrapU64_eq_of_le hcaple
  have hesw : wrapU64 esize = esize := wrapU64_eq_of_le hesle
  have hcap_ne : wrapU64 cap ≠ 0 := by rw [hcapw]; omega
  unfold verifiedReserve
  by_cases hez : esize = 0
  · subst hez
    have hbf0 : bytesForSpec cap 0 = some 0 := by
      unfold bytesForSpec
      simp [hcapw, hcap_ne, wrapU64_zero]
    simp [hbf0, reserveFrame, vExec, vEval, vEvalField, vEvalArgs, cmpVal, VVal.asNum,
      VVal.truthy, VState.setScal, VState.setVec, Vec.get, Vec.set, Heap.alloc, Heap.free,
      verified_get_bytesFor, verified_bytes_for_run, Res.toVal, Res.num, Res.vec, Res.vecAt,
      Res.heapOf, hcapw, hgt]
    constructor
    · funext x
      by_cases h0 : x = 0 <;> by_cases h1 : x = 1 <;> by_cases h2 : x = 2 <;>
        by_cases h3 : x = 3 <;> by_cases h4 : x = 4 <;> simp [h0, h1, h2, h3, h4]
    · funext x; by_cases hx : x = 0 <;> simp [hx]
  · have hwez : wrapU64 esize ≠ 0 := by rw [hesw]; exact hez
    by_cases hoom : cap > U64Max / esize
    · have hbfn : bytesForSpec cap esize = none := by
        unfold bytesForSpec
        have hnot : wrapU64 cap > U64Max / wrapU64 esize := by
          rw [hcapw, hesw]; exact hoom
        simp [hcap_ne, hwez, hnot]
      simp [hbfn, reserveFrame, vExec, vEval, vEvalField, vEvalArgs, cmpVal, VVal.asNum,
        VVal.truthy, VState.setScal, VState.setVec, Vec.get, Vec.set, Heap.alloc, Heap.free,
        verified_get_bytesFor, verified_bytes_for_run, Res.toVal, Res.num, Res.vec, Res.vecAt,
        Res.heapOf, hcapw, hesw, hgt]
    · have hle : cap ≤ U64Max / esize := by omega
      have hprod_le : cap * esize ≤ U64Max := by
        calc cap * esize ≤ (U64Max / esize) * esize := Nat.mul_le_mul_right _ hle
          _ ≤ U64Max := Nat.div_mul_le_self _ _
      have hprod : wrapU64 (cap * esize) = cap * esize := wrapU64_eq_of_le hprod_le
      have hprod_ne : wrapU64 (cap * esize) ≠ 0 := by
        rw [hprod]
        exact Nat.mul_ne_zero (by omega) hez
      have hbfs : bytesForSpec cap esize = some (wrapU64 (cap * esize)) := by
        unfold bytesForSpec
        have hnot : ¬ cap > U64Max / esize := by omega
        have hcap0 : cap ≠ 0 := by omega
        simp [hcapw, hesw, hcap0, hez, hnot]
      have hsum : bytesForSpec cap esize = some (wrapU64 (cap * esize)) := hbfs
      by_cases hl : wrapU64 v.len = 0
      · by_cases hd : v.data = 0
        · simp [hsum, reserveFrame, vExec, vEval, vEvalField, vEvalArgs, cmpVal, VVal.asNum,
            VVal.truthy, VState.setScal, VState.setVec, Vec.get, Vec.set, Heap.alloc, Heap.free,
            verified_get_bytesFor, verified_bytes_for_run, Res.toVal, Res.num, Res.vec, Res.vecAt,
            Res.heapOf, hcapw, hesw, hgt, hl, hd, hez, hprod_ne]
          constructor
          · funext x
            by_cases h0 : x = 0 <;> by_cases h1 : x = 1 <;> by_cases h2 : x = 2 <;>
              by_cases h3 : x = 3 <;> by_cases h4 : x = 4 <;> simp [h0, h1, h2, h3, h4]
          · funext x; by_cases hx : x = 0 <;> simp [hx]
        · simp [hsum, reserveFrame, vExec, vEval, vEvalField, vEvalArgs, cmpVal, VVal.asNum,
            VVal.truthy, VState.setScal, VState.setVec, Vec.get, Vec.set, Heap.alloc, Heap.free,
            verified_get_bytesFor, verified_bytes_for_run, Res.toVal, Res.num, Res.vec, Res.vecAt,
            Res.heapOf, hcapw, hesw, hgt, hl, hd, hez, hprod_ne]
          constructor
          · funext x
            by_cases h0 : x = 0 <;> by_cases h1 : x = 1 <;> by_cases h2 : x = 2 <;>
              by_cases h3 : x = 3 <;> by_cases h4 : x = 4 <;> simp [h0, h1, h2, h3, h4]
          · funext x; by_cases hx : x = 0 <;> simp [hx]
      · by_cases hd : v.data = 0
        · simp [hsum, reserveFrame, vExec, vEval, vEvalField, vEvalArgs, cmpVal, VVal.asNum,
            VVal.truthy, VState.setScal, VState.setVec, Vec.get, Vec.set, Heap.alloc, Heap.free,
            verified_get_bytesFor, verified_bytes_for_run, Res.toVal, Res.num, Res.vec, Res.vecAt,
            Res.heapOf, hcapw, hesw, hgt, hl, hd, hez, hprod_ne]
          constructor
          · funext x
            by_cases h0 : x = 0 <;> by_cases h1 : x = 1 <;> by_cases h2 : x = 2 <;>
              by_cases h3 : x = 3 <;> by_cases h4 : x = 4 <;> simp [h0, h1, h2, h3, h4]
          · funext x; by_cases hx : x = 0 <;> simp [hx]
        · simp [hsum, reserveFrame, vExec, vEval, vEvalField, vEvalArgs, cmpVal, VVal.asNum,
            VVal.truthy, VState.setScal, VState.setVec, Vec.get, Vec.set, Heap.alloc, Heap.free,
            verified_get_bytesFor, verified_bytes_for_run, Res.toVal, Res.num, Res.vec, Res.vecAt,
            Res.heapOf, hcapw, hesw, hgt, hl, hd, hez, hprod_ne]
          constructor
          · funext x
            by_cases h0 : x = 0 <;> by_cases h1 : x = 1 <;> by_cases h2 : x = 2 <;>
              by_cases h3 : x = 3 <;> by_cases h4 : x = 4 <;> simp [h0, h1, h2, h3, h4]
          · funext x; by_cases hx : x = 0 <;> simp [hx]


theorem verified_reserve_run_spec (fuel cid : Nat) (st : VState) (v : Vec) (cap esize : Nat)
    (hcaple : cap ≤ U64Max) (hesle : esize ≤ U64Max)
    (hgt : wrapU64 v.cap < cap) :
    verifiedReserve.run verifiedVecProgram (fuel + 2)
      [.vecRef cid v, .num cap, .num esize] st =
      match bytesForSpec cap esize with
      | none => .oom
      | some b => .ret
          { st with
            vecs := fun x => if x = cid then
              some { data := st.heap.next, len := v.len, cap := cap } else st.vecs x,
            heap := (st.heap.alloc.2).free v.data } (.num 0) := by
  have hcapw : wrapU64 cap = cap := wrapU64_eq_of_le hcaple
  have hesw : wrapU64 esize = esize := wrapU64_eq_of_le hesle
  have hbind : bindParams verifiedReserve.params
      [.vecRef cid v, .num cap, .num esize]
      { scal := fun _ => none, vecs := fun _ => none, heap := st.heap } =
      .ok (reserveFrame v st.heap cap esize) := by
    simp [verifiedReserve, bindParams, reserveFrame, VState.setScal, VState.setVec,
      hcapw, hesw]
  cases hbf : bytesForSpec cap esize with
  | none =>
    have hbody : vExec (fun fn vs fs => (verifiedVecProgram.get fn).run verifiedVecProgram (fuel + 1) vs fs)
        (reserveFrame v st.heap cap esize) (fun fs => .normal fs) verifiedReserve.body = .oom := by
      simpa [hbf] using reserve_vExec_spec fuel v st.heap cap esize hcaple hesle hgt
    rw [VFunc.run_oom verifiedVecProgram verifiedReserve (fuel + 1)
      [.vecRef cid v, .num cap, .num esize] st (reserveFrame v st.heap cap esize)
      hbind hbody]
  | some b =>
    let callee : VState :=
      { scal := fun x =>
          if x = 0 then some 1 else if x = 1 then some (wrapU64 cap) else
          if x = 2 then some (wrapU64 esize) else if x = 3 then some b else
          if x = 4 then some st.heap.next else none,
        vecs := fun x => if x = 0 then
          some { data := st.heap.next, len := v.len, cap := wrapU64 cap } else none,
        heap := (st.heap.alloc.2).free v.data }
    have hbody : vExec (fun fn vs fs => (verifiedVecProgram.get fn).run verifiedVecProgram (fuel + 1) vs fs)
        (reserveFrame v st.heap cap esize) (fun fs => .normal fs) verifiedReserve.body = .normal callee := by
      simpa [hbf, callee] using reserve_vExec_spec fuel v st.heap cap esize hcaple hesle hgt
    have hcopy : copyBack verifiedReserve.params
        [.vecRef cid v, .num cap, .num esize] st callee =
        .ok { st with
              vecs := fun x => if x = cid then
                some { data := st.heap.next, len := v.len, cap := cap } else st.vecs x,
              heap := (st.heap.alloc.2).free v.data } := by
      simp [copyBack, verifiedReserve, VState.setVec, callee, hcapw]
    rw [VFunc.run_normal verifiedVecProgram verifiedReserve (fuel + 1)
      [.vecRef cid v, .num cap, .num esize] st
      (reserveFrame v st.heap cap esize) callee _ hbind hbody hcopy]

def runPushAt (fuel : Nat) (v : Vec) (h : Heap) (esize : Nat) : Res :=
  verifiedPush.run verifiedVecProgram fuel [.vecRef 0 v, .num 1, .num esize] (vecState v h)

def pushFrame (v : Vec) (h : Heap) (esize : Nat) : VState :=
  { scal := fun x => if x = 0 then some 1 else if x = 1 then some 1 else
      if x = 2 then some (wrapU64 esize) else none,
    vecs := fun x => if x = 0 then some v else none,
    heap := h }

theorem bindParams_push (v : Vec) (h : Heap) (esize : Nat) :
    bindParams verifiedPush.params [.vecRef 0 v, .num 1, .num esize]
      { scal := fun _ => none, vecs := fun _ => none, heap := h } =
      .ok (pushFrame v h esize) := by
  simp [verifiedPush, bindParams, pushFrame, VState.setScal, VState.setVec, wrapU64]

theorem copyBack_push (v : Vec) (h : Heap) (esize : Nat) (callee : VState)
    (outVec : Vec) (hcallee : callee.vecs 0 = some outVec) :
    copyBack verifiedPush.params [.vecRef 0 v, .num 1, .num esize]
      (vecState v h) callee =
      .ok { scal := fun _ => none,
            vecs := fun x => if x = 0 then some outVec else none,
            heap := callee.heap } := by
  simp [copyBack, verifiedPush, vecState, VState.setVec, hcallee]
  funext x; by_cases hx : x = 0 <;> simp [hx]

theorem push_vExec_no_grow (onCall : FnName → List VVal → VState → Res)
    (frame : VState) (v : Vec) (esize : Nat)
    (hvec : frame.vecs 0 = some v)
    (hscal1 : frame.scal 1 = some 1)
    (hscal2 : frame.scal 2 = some (wrapU64 esize))
    (hneq : wrapU64 v.len ≠ wrapU64 v.cap) :
    vExec onCall frame (fun fs => .normal fs) verifiedPush.body =
      .normal { frame with
        scal := fun x => if x = 3 then some (wrapU64 esize) else frame.scal x,
        vecs := fun x => if x = 0 then
          some (v.set .len (wrapU64 (wrapU64 v.len + 1)))
          else frame.vecs x,
        heap := frame.heap } := by
  by_cases he : wrapU64 esize = 0
  · simp [verifiedPush, vExec, vEval, vEvalField, vEvalArgs, cmpVal, VVal.asNum,
      VVal.truthy, Vec.get, Vec.set, VState.setScal, VState.setVec, hvec, hscal1,
      hscal2, hneq, he]
    funext x; by_cases hx : x = 3 <;> simp [hx]
  · simp [verifiedPush, vExec, vEval, vEvalField, vEvalArgs, cmpVal, VVal.asNum,
      VVal.truthy, Vec.get, Vec.set, VState.setScal, VState.setVec, hvec, hscal1,
      hscal2, hneq, he]
    funext x; by_cases hx : x = 3 <;> simp [hx]

theorem push_vExec_grow (onCall : FnName → List VVal → VState → Res)
    (frame : VState) (v : Vec) (esize r : Nat) (v' : Vec) (h' : Heap)
    (hvec : frame.vecs 0 = some v)
    (hscal1 : frame.scal 1 = some 1)
    (hscal2 : frame.scal 2 = some (wrapU64 esize))
    (heq : wrapU64 v.len = wrapU64 v.cap)
    (hgrow : (onCall .growCap [.num (wrapU64 v.cap)]
        { scal := fun x => if x = 3 then some 0 else frame.scal x,
          vecs := frame.vecs, heap := frame.heap }).toVal = .ok (.num r))
    (hresv : onCall .reserve [.vecRef 0 v, .num r, .num (wrapU64 esize)]
        { scal := fun x => if x = 3 then some 0 else frame.scal x,
          vecs := frame.vecs, heap := frame.heap } =
      .ret { scal := fun x => if x = 3 then some 0 else frame.scal x,
             vecs := fun x => if x = 0 then some v' else frame.vecs x,
             heap := h' } (.num 0)) :
    vExec onCall frame (fun fs => .normal fs) verifiedPush.body =
      .normal { frame with
        scal := fun x => if x = 3 then some (wrapU64 esize) else frame.scal x,
        vecs := fun x => if x = 0 then
          some (v'.set .len (wrapU64 (wrapU64 v'.len + 1)))
          else frame.vecs x,
        heap := h' } := by
  by_cases he : wrapU64 esize = 0
  · have hresv0 : onCall .reserve [.vecRef 0 v, .num r, .num 0]
        { scal := fun x => if x = 3 then some 0 else frame.scal x,
          vecs := frame.vecs, heap := frame.heap } =
        .ret { scal := fun x => if x = 3 then some 0 else frame.scal x,
               vecs := fun x => if x = 0 then some v' else frame.vecs x,
               heap := h' } (.num 0) := by simpa [he] using hresv
    simp [verifiedPush, vExec, vEval, vEvalField, vEvalArgs, cmpVal, VVal.asNum,
      VVal.truthy, Vec.get, Vec.set, VState.setScal, VState.setVec, hvec, hscal1,
      hscal2, heq, he, hgrow, hresv0]
    refine ⟨?_, ?_⟩
    · funext x; by_cases hx : x = 3 <;> simp [hx]
    · funext x; by_cases hx : x = 0 <;> simp [hx]
  · simp [verifiedPush, vExec, vEval, vEvalField, vEvalArgs, cmpVal, VVal.asNum,
      VVal.truthy, Vec.get, Vec.set, VState.setScal, VState.setVec, hvec, hscal1,
      hscal2, heq, he, hgrow, hresv]
    refine ⟨?_, ?_⟩
    · funext x; by_cases hx : x = 3 <;> simp [hx]
    · funext x; by_cases hx : x = 0 <;> simp [hx]

theorem verified_push_run_no_grow (fuel : Nat) (v : Vec) (h : Heap) (esize : Nat)
    (hlen : v.len < v.cap) (hcap : v.cap ≤ U64Max) :
    runPushAt (fuel + 3) v h esize =
      .ret { scal := fun _ => none,
             vecs := fun x => if x = 0 then some { v with len := v.len + 1 } else none,
             heap := h } (.num 0) := by
  unfold runPushAt
  have hlenle : v.len ≤ U64Max := by omega
  have hcapw : wrapU64 v.cap = v.cap := wrapU64_eq_of_le hcap
  have hlenw : wrapU64 v.len = v.len := wrapU64_eq_of_le hlenle
  have hne : wrapU64 v.len ≠ wrapU64 v.cap := by omega
  have hsucc : wrapU64 (v.len + 1) = v.len + 1 := wrapU64_eq_of_le (by omega)
  let frame : VState := pushFrame v h esize
  have hbind : bindParams verifiedPush.params
      [.vecRef 0 v, .num 1, .num esize]
      { scal := fun _ => none, vecs := fun _ => none, heap := h } = .ok frame :=
    bindParams_push v h esize
  have hbody : vExec (fun fn vs fs =>
        VFunc.run verifiedVecProgram (verifiedVecProgram.get fn) (fuel + 2) vs fs)
      frame (fun fs => .normal fs) verifiedPush.body =
      .normal { frame with
        scal := fun x => if x = 3 then some (wrapU64 esize) else frame.scal x,
        vecs := fun x => if x = 0 then
          some (v.set .len (wrapU64 (wrapU64 v.len + 1))) else frame.vecs x,
        heap := h } := by
    exact push_vExec_no_grow _ frame v esize
      (by simp [frame, pushFrame]) (by simp [frame, pushFrame])
      (by simp [frame, pushFrame]) hne
  have hvset : v.set .len (wrapU64 (wrapU64 v.len + 1)) = { v with len := v.len + 1 } := by
    simp [Vec.set, hlenw, hsucc]
  have hcallee : ({ frame with
        scal := fun x => if x = 3 then some (wrapU64 esize) else frame.scal x,
        vecs := fun x => if x = 0 then
          some (v.set .len (wrapU64 (wrapU64 v.len + 1))) else frame.vecs x,
        heap := h } : VState).vecs 0 =
        some (v.set .len (wrapU64 (wrapU64 v.len + 1))) := by simp
  have hcopy : copyBack verifiedPush.params
      [.vecRef 0 v, .num 1, .num esize] (vecState v h)
      { frame with
        scal := fun x => if x = 3 then some (wrapU64 esize) else frame.scal x,
        vecs := fun x => if x = 0 then
          some (v.set .len (wrapU64 (wrapU64 v.len + 1))) else frame.vecs x,
        heap := h } =
      .ok { scal := fun _ => none,
            vecs := fun x => if x = 0 then
              some (v.set .len (wrapU64 (wrapU64 v.len + 1))) else none,
            heap := h } :=
    copyBack_push v h esize _ (v.set .len (wrapU64 (wrapU64 v.len + 1))) hcallee
  rw [VFunc.run_normal verifiedVecProgram verifiedPush (fuel + 2)
    [.vecRef 0 v, .num 1, .num esize] (vecState v h) frame _ _ hbind hbody hcopy]
  simp [hvset]


theorem growCapSpec_some {cap r : Nat} (h : growCapSpec cap = some r) :
    wrapU64 cap < r ∧ r ≤ U64Max := by
  unfold growCapSpec at h
  by_cases hc : wrapU64 cap = 0
  · have h8 : r = 8 := by
      simpa [hc] using h.symm
    subst h8
    constructor
    · rw [hc]; decide
    · decide
  · by_cases hbig : wrapU64 cap > U64Max / 2
    · simp [hc, hbig] at h
    · simp only [hc, hbig, if_false, Option.some.injEq] at h
      have hle : wrapU64 cap ≤ U64Max / 2 := by omega
      have hmul : wrapU64 cap * 2 ≤ U64Max := by
        calc wrapU64 cap * 2 ≤ (U64Max / 2) * 2 := Nat.mul_le_mul_right 2 hle
          _ ≤ U64Max := Nat.div_mul_le_self _ _
      have hwrap : wrapU64 (wrapU64 cap * 2) = wrapU64 cap * 2 :=
        wrapU64_eq_of_le hmul
      rw [hwrap] at h
      constructor
      · rw [← h]; omega
      · rw [← h]; exact hmul

theorem push_vExec_grow_oom_grow (onCall : FnName → List VVal → VState → Res)
    (frame : VState) (v : Vec) (esize : Nat)
    (hvec : frame.vecs 0 = some v)
    (hscal1 : frame.scal 1 = some 1)
    (hscal2 : frame.scal 2 = some (wrapU64 esize))
    (heq : wrapU64 v.len = wrapU64 v.cap)
    (hgrow : (onCall .growCap [.num (wrapU64 v.cap)]
        { scal := fun x => if x = 3 then some 0 else frame.scal x,
          vecs := frame.vecs, heap := frame.heap }).toVal = .oom) :
    vExec onCall frame (fun fs => .normal fs) verifiedPush.body = .oom := by
  simp [verifiedPush, vExec, vEval, vEvalField, vEvalArgs, cmpVal, VVal.asNum,
    VVal.truthy, Vec.get, Vec.set, VState.setScal, VState.setVec, hvec, hscal1,
    hscal2, heq, hgrow]

theorem push_vExec_grow_oom_reserve (onCall : FnName → List VVal → VState → Res)
    (frame : VState) (v : Vec) (esize r : Nat)
    (hvec : frame.vecs 0 = some v)
    (hscal1 : frame.scal 1 = some 1)
    (hscal2 : frame.scal 2 = some (wrapU64 esize))
    (heq : wrapU64 v.len = wrapU64 v.cap)
    (hgrow : (onCall .growCap [.num (wrapU64 v.cap)]
        { scal := fun x => if x = 3 then some 0 else frame.scal x,
          vecs := frame.vecs, heap := frame.heap }).toVal = .ok (.num r))
    (hresv : onCall .reserve [.vecRef 0 v, .num r, .num (wrapU64 esize)]
        { scal := fun x => if x = 3 then some 0 else frame.scal x,
          vecs := frame.vecs, heap := frame.heap } = .oom) :
    vExec onCall frame (fun fs => .normal fs) verifiedPush.body = .oom := by
  simp [verifiedPush, vExec, vEval, vEvalField, vEvalArgs, cmpVal, VVal.asNum,
    VVal.truthy, Vec.get, Vec.set, VState.setScal, VState.setVec, hvec, hscal1,
    hscal2, heq, hgrow, hresv]

theorem verified_grow_call (fuel : Nat) (cap : Nat) (st : VState) :
    (verifiedVecProgram.get .growCap).run verifiedVecProgram (fuel + 1) [.num cap] st =
      match growCapSpec cap with
      | some r => .ret st (.num r)
      | none => .oom := by
  simpa [verified_get_growCap] using verified_grow_cap_run fuel cap st

theorem verified_reserve_call (fuel cid : Nat) (st : VState) (v : Vec) (cap esize : Nat)
    (hcaple : cap ≤ U64Max) (hesle : esize ≤ U64Max)
    (hgt : wrapU64 v.cap < cap) :
    (verifiedVecProgram.get .reserve).run verifiedVecProgram (fuel + 2)
      [.vecRef cid v, .num cap, .num esize] st =
      match bytesForSpec cap esize with
      | none => .oom
      | some b => .ret
          { st with
            vecs := fun x => if x = cid then
              some { data := st.heap.next, len := v.len, cap := cap } else st.vecs x,
            heap := (st.heap.alloc.2).free v.data } (.num 0) := by
  simpa [verified_get_reserve] using
    verified_reserve_run_spec fuel cid st v cap esize hcaple hesle hgt

theorem verified_push_run_grow (fuel : Nat) (v : Vec) (h : Heap) (esize : Nat)
    (hfull : v.len = v.cap) (hcap : v.cap ≤ U64Max) :
    runPushAt (fuel + 3) v h esize =
      match growCapSpec (wrapU64 v.cap) with
      | none => .oom
      | some r =>
        match bytesForSpec r (wrapU64 esize) with
        | none => .oom
        | some b =>
          .ret { scal := fun _ => none,
                 vecs := fun x => if x = 0 then
                   some { data := h.next, len := wrapU64 (v.len + 1), cap := r } else none,
                 heap := (h.alloc.2).free v.data } (.num 0) := by
  unfold runPushAt
  let frame : VState := pushFrame v h esize
  let frame1 : VState :=
    { scal := fun x => if x = 3 then some 0 else frame.scal x,
      vecs := frame.vecs, heap := frame.heap }
  have hbind : bindParams verifiedPush.params
      [.vecRef 0 v, .num 1, .num esize]
      { scal := fun _ => none, vecs := fun _ => none, heap := h } = .ok frame :=
    bindParams_push v h esize
  have hcapw : wrapU64 v.cap = v.cap := wrapU64_eq_of_le hcap
  have hlenw : wrapU64 v.len = v.len := by rw [hfull, hcapw]
  have heq : wrapU64 v.len = wrapU64 v.cap := by rw [hfull]
  have hvec0 : frame.vecs 0 = some v := by simp [frame, pushFrame]
  have hscal1 : frame.scal 1 = some 1 := by simp [frame, pushFrame]
  have hscal2 : frame.scal 2 = some (wrapU64 esize) := by simp [frame, pushFrame]
  cases hg : growCapSpec (wrapU64 v.cap) with
  | none =>
    have hgrow_run : ((verifiedVecProgram.get .growCap).run verifiedVecProgram
        (fuel + 2) [.num (wrapU64 v.cap)] frame1) = .oom := by
      have h := verified_grow_call (fuel + 1) (wrapU64 v.cap) frame1
      simpa [hg] using h
    have hgrow_toVal : ((verifiedVecProgram.get .growCap).run verifiedVecProgram
        (fuel + 2) [.num (wrapU64 v.cap)] frame1).toVal = .oom := by
      rw [hgrow_run]; rfl
    have hbody : vExec
        (fun fn vs fs => (verifiedVecProgram.get fn).run verifiedVecProgram (fuel + 2) vs fs)
        frame (fun fs => .normal fs) verifiedPush.body = .oom := by
      apply push_vExec_grow_oom_grow _ frame v esize hvec0 hscal1 hscal2 heq
      simpa [frame1] using hgrow_toVal
    rw [VFunc.run_oom verifiedVecProgram verifiedPush (fuel + 2)
      [.vecRef 0 v, .num 1, .num esize] (vecState v h) frame hbind hbody]
  | some r =>
    obtain ⟨hgtc, hrle⟩ := growCapSpec_some hg
    have hgt : wrapU64 v.cap < r := by simpa [wrapU64_idem] using hgtc
    have hgrow_run : ((verifiedVecProgram.get .growCap).run verifiedVecProgram
        (fuel + 2) [.num (wrapU64 v.cap)] frame1) = .ret frame1 (.num r) := by
      have h := verified_grow_call (fuel + 1) (wrapU64 v.cap) frame1
      simpa [hg] using h
    have hgrow_toVal : ((verifiedVecProgram.get .growCap).run verifiedVecProgram
        (fuel + 2) [.num (wrapU64 v.cap)] frame1).toVal = .ok (.num r) := by
      rw [hgrow_run]; rfl
    cases hb : bytesForSpec r (wrapU64 esize) with
    | none =>
      have hres_run : ((verifiedVecProgram.get .reserve).run verifiedVecProgram
          (fuel + 2) [.vecRef 0 v, .num r, .num (wrapU64 esize)] frame1) = .oom := by
        have h := verified_reserve_call fuel 0 frame1 v r (wrapU64 esize) hrle
          (wrapU64_le esize) hgt
        simpa [hb] using h
      have hbody : vExec
          (fun fn vs fs => (verifiedVecProgram.get fn).run verifiedVecProgram (fuel + 2) vs fs)
          frame (fun fs => .normal fs) verifiedPush.body = .oom := by
        apply push_vExec_grow_oom_reserve _ frame v esize r hvec0 hscal1 hscal2 heq
        · simpa [frame1] using hgrow_toVal
        · simpa [frame1] using hres_run
      rw [VFunc.run_oom verifiedVecProgram verifiedPush (fuel + 2)
        [.vecRef 0 v, .num 1, .num esize] (vecState v h) frame hbind hbody]
      simp [hg, hb]
    | some b =>
      let v' : Vec := { data := h.next, len := v.len, cap := r }
      let h' : Heap := (h.alloc.2).free v.data
      have hframe1_heap : frame1.heap = h := by simp [frame1, frame, pushFrame]
      have hres_run : ((verifiedVecProgram.get .reserve).run verifiedVecProgram
          (fuel + 2) [.vecRef 0 v, .num r, .num (wrapU64 esize)] frame1) =
          .ret { frame1 with
            vecs := fun x => if x = 0 then some v' else frame.vecs x,
            heap := h' } (.num 0) := by
        have h := verified_reserve_call fuel 0 frame1 v r (wrapU64 esize) hrle
          (wrapU64_le esize) hgt
        simpa [hb, v', h', frame1, frame, pushFrame] using h
      have hresv : (fun fn vs fs =>
            (verifiedVecProgram.get fn).run verifiedVecProgram (fuel + 2) vs fs)
            .reserve [.vecRef 0 v, .num r, .num (wrapU64 esize)] frame1 =
          .ret { frame1 with
            vecs := fun x => if x = 0 then some v' else frame.vecs x,
            heap := h' } (.num 0) := hres_run
      have hbody : vExec
          (fun fn vs fs => (verifiedVecProgram.get fn).run verifiedVecProgram (fuel + 2) vs fs)
          frame (fun fs => .normal fs) verifiedPush.body =
          .normal { frame with
            scal := fun x => if x = 3 then some (wrapU64 esize) else frame.scal x,
            vecs := fun x => if x = 0 then
              some (v'.set .len (wrapU64 (wrapU64 v'.len + 1))) else frame.vecs x,
            heap := h' } := by
        apply push_vExec_grow _ frame v esize r v' h' hvec0 hscal1 hscal2 heq
        · simpa [frame1] using hgrow_toVal
        · simpa [frame1] using hresv
      let callee : VState :=
        { frame with
          scal := fun x => if x = 3 then some (wrapU64 esize) else frame.scal x,
          vecs := fun x => if x = 0 then
            some (v'.set .len (wrapU64 (wrapU64 v'.len + 1))) else frame.vecs x,
          heap := h' }
      have hcalleevec : callee.vecs 0 =
          some (v'.set .len (wrapU64 (wrapU64 v'.len + 1))) := by simp [callee]
      have hcopy := copyBack_push v h esize callee
        (v'.set .len (wrapU64 (wrapU64 v'.len + 1))) hcalleevec
      rw [VFunc.run_normal verifiedVecProgram verifiedPush (fuel + 2)
        [.vecRef 0 v, .num 1, .num esize] (vecState v h) frame callee _ hbind hbody hcopy]
      have hvset : v'.set .len (wrapU64 (wrapU64 v'.len + 1)) =
          { data := h.next, len := wrapU64 (v.len + 1), cap := r } := by
        simp [v', Vec.set, hlenw, wrapU64_idem]
      simp [hg, hb, hvset, callee, h', v']

def vecHandleValid (h : Heap) (v : Vec) : Prop :=
  (v.cap = 0 ∧ v.data = 0) ∨ (0 < v.cap ∧ h.liveAt v.data = true)

theorem verified_push_preserves_shape (fuel : Nat) (v : Vec) (h : Heap) (esize : Nat)
    (st : VState)
    (hlen : v.len ≤ v.cap) (hcap : v.cap ≤ U64Max)
    (hwell : h.WellFormed)
    (hhandle : vecHandleValid h v)
    (hres : runPushAt (fuel + 3) v h esize = .ret st (.num 0)) :
    ∃ v', st.vecs 0 = some v' ∧
      v'.len = v.len + 1 ∧
      v'.len ≤ v'.cap ∧
      v'.cap ≤ U64Max ∧
      v.cap ≤ v'.cap ∧
      st.heap.WellFormed ∧
      st.heap.liveAt v'.data = true ∧
      (v.len < v.cap →
        v' = { v with len := v.len + 1 } ∧ st.heap = h) ∧
      (v.len = v.cap →
        v.cap < v'.cap ∧ v'.data = h.next ∧
        st.heap = (h.alloc.2).free v.data ∧
        st.heap.liveAt v.data = false) := by
  by_cases hlt : v.len < v.cap
  · have hrun := verified_push_run_no_grow fuel v h esize hlt hcap
    rw [hrun] at hres
    cases hres
    have hcap_pos : 0 < v.cap := by omega
    have hlive : h.liveAt v.data = true := by
      rcases hhandle with h | h
      · omega
      · exact h.2
    refine ⟨{ v with len := v.len + 1 }, ?_, rfl, ?_, ?_, ?_, ?_, ?_, ?_, ?_⟩
    · simp
    · show v.len + 1 ≤ v.cap; omega
    · exact hcap
    · show v.cap ≤ v.cap; omega
    · exact hwell
    · simpa using hlive
    · intro _; exact ⟨rfl, rfl⟩
    · intro hfull; omega
  · have hfull : v.len = v.cap := by omega
    have hrun := verified_push_run_grow fuel v h esize hfull hcap
    rw [hrun] at hres
    cases hg : growCapSpec (wrapU64 v.cap) with
    | none =>
      simp [hg] at hres
    | some r =>
      obtain ⟨hgtc, hrle⟩ := growCapSpec_some hg
      have hcapw : wrapU64 v.cap = v.cap := wrapU64_eq_of_le hcap
      have hgt : v.cap < r := by
        simpa [hcapw, wrapU64_idem] using hgtc
      cases hb : bytesForSpec r (wrapU64 esize) with
      | none =>
        simp [hg, hb] at hres
      | some b =>
        simp [hg, hb] at hres
        cases hres
        have hbound : v.cap = 0 ∨ v.cap ≤ U64Max / 2 := by
          unfold growCapSpec at hg
          by_cases hzero : v.cap = 0
          · exact Or.inl hzero
          · right
            have hcne : wrapU64 v.cap ≠ 0 := by rw [hcapw]; exact hzero
            by_cases hbig : wrapU64 v.cap > U64Max / 2
            · simp [hcne, hbig] at hg
            · have hle : wrapU64 v.cap ≤ U64Max / 2 := by omega
              simpa [hcapw] using hle
        have hsucc : wrapU64 (v.len + 1) = v.len + 1 := by
          rcases hbound with hz | hle
          · have hvz : v.len = 0 := by omega
            rw [hvz]; decide
          · apply wrapU64_eq_of_le
            omega
        have hdata : v.data = 0 ∨ h.liveAt v.data = true := by
          rcases hhandle with h | h
          · exact Or.inl h.2
          · exact Or.inr h.2
        refine ⟨{ data := h.next, len := v.len + 1, cap := r }, ?_, rfl, ?_, ?_, ?_, ?_, ?_, ?_, ?_⟩
        · simp [hsucc]
        · show v.len + 1 ≤ r
          rcases hbound with hz | hle <;> omega
        · exact hrle
        · show v.cap ≤ r; omega
        · exact Heap.free_wellFormed (Heap.alloc_wellFormed hwell) v.data
        · exact Heap.liveAt_free_alloc_fresh hwell v.data hdata
        · intro h; omega
        · intro _
          exact ⟨hgt, rfl, rfl, Heap.liveAt_free_alloc_old hwell v.data⟩

end BoofheadLean.PushRuntime
