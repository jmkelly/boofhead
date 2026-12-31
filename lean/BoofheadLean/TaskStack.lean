/- Fixed 16 KiB task-stack byte guard model.

   The runtime gives each spawned task a fixed stack budget of
   `BOOFHEAD_TASK_STACK_BYTES = 16384` bytes in addition to its 64-call
   depth limit (`selfhost/runtime_text.bh`). `boofhead_check_frame` rejects
   a frame when `need > sp || sp - need < limit`, and
   `boofhead_enter_inline` rejects a call when `sp < limit`. This module
   models the byte guard and the recursive descent on that fixed budget:
   accepted frames preserve the stack window `limit <= sp <= top`, the
   guard matches the runtime condition, and a 256-byte frame exhausts the
   16 KiB budget after exactly 64 frames (512-byte frames after 32). The
   thread scheduler, guard-page bytes and actual compiled frame sizes stay
   outside this model. -/
namespace BoofheadLean.TaskStack

set_option linter.unusedSimpArgs false

/-- `BOOFHEAD_TASK_STACK_BYTES` from the emitted runtime. -/
def taskStackBytes : Nat := 16384

/-- `BOOFHEAD_TASK_STACK_LIMIT` (call depth budget, separate from bytes). -/
def taskStackCalls : Nat := 64

structure Stack where
  top : Nat
  sp : Nat
  deriving DecidableEq, Repr

/-- The fixed lower guard `top - 16384` (the model expects `top ≥ 16384`). -/
def Stack.limit (s : Stack) : Nat := s.top - taskStackBytes

/-- A stack is inside its fixed window while `limit <= sp <= top`. -/
def Stack.Safe (s : Stack) : Prop :=
  s.limit ≤ s.sp ∧ s.sp ≤ s.top

/-- No-trap condition of `boofhead_check_frame`: the C guard is
    `need > sp || sp - need < limit`. -/
def Stack.frameFits (s : Stack) (need : Nat) : Bool :=
  decide (need ≤ s.sp ∧ s.limit ≤ s.sp - need)

/-- Push one frame of `need` bytes if the byte guard accepts it. -/
def Stack.pushFrame (s : Stack) (need : Nat) : Option Stack :=
  if s.frameFits need then some { s with sp := s.sp - need } else none

theorem task_stack_bytes_value : taskStackBytes = 16384 := rfl

theorem frame_fits_iff_check_frame (s : Stack) (need : Nat) :
    (s.frameFits need = true) ↔
      ¬ (need > s.sp ∨ s.sp - need < s.limit) := by
  unfold Stack.frameFits
  by_cases hsp : need ≤ s.sp
  · have hnot : ¬ need > s.sp := by omega
    simp [hsp, hnot]
  · have hgt : need > s.sp := by omega
    simp [hsp, hgt]

theorem pushFrame_preserves_safe {s s' : Stack} {need : Nat}
    (safe : s.Safe) (accepted : s.pushFrame need = some s') : s'.Safe := by
  unfold Stack.pushFrame at accepted
  by_cases hfit : s.frameFits need = true
  · simp [hfit] at accepted
    subst accepted
    have h : need ≤ s.sp ∧ s.limit ≤ s.sp - need := by
      simpa [Stack.frameFits] using hfit
    exact ⟨h.2, Nat.le_trans (Nat.sub_le _ _) safe.2⟩
  · simp [hfit] at accepted

theorem pushFrame_top {s s' : Stack} {need : Nat}
    (accepted : s.pushFrame need = some s') :
    s'.top = s.top := by
  unfold Stack.pushFrame at accepted
  split at accepted
  · cases accepted; rfl
  · cases accepted

theorem pushFrame_reduces_sp {s s' : Stack} {need : Nat}
    (accepted : s.pushFrame need = some s') :
    s'.sp = s.sp - need := by
  unfold Stack.pushFrame at accepted
  split at accepted
  · cases accepted; rfl
  · cases accepted

/-- Recursive descent with a fixed frame size; `fuel` bounds the run.
    A frame that fails the guard records the current frame count and stack
    pointer in `.trapped`. -/
inductive RunResult where
  | trapped (frames sp : Nat)
  | returned (frames sp : Nat)
  | stuck
  deriving DecidableEq, Repr

def descend (frame : Nat) : Nat → Nat → Stack → RunResult
  | 0, _, _ => .stuck
  | fuel + 1, frames, s =>
    match s.pushFrame frame with
    | none => .trapped frames s.sp
    | some s' => descend frame fuel (frames + 1) s'

theorem descend_zero (frame frames : Nat) (s : Stack) :
    descend frame 0 frames s = .stuck := rfl

theorem descend_succ (frame fuel frames : Nat) (s : Stack) :
    descend frame (fuel + 1) frames s =
      match s.pushFrame frame with
      | none => .trapped frames s.sp
      | some s' => descend frame fuel (frames + 1) s' := rfl

theorem descend_trapped_safe (frame : Nat) :
    ∀ (fuel frames : Nat) (s : Stack), s.Safe →
      ∀ f sp, descend frame fuel frames s = .trapped f sp →
        s.limit ≤ sp ∧ sp ≤ s.top := by
  intro fuel
  induction fuel with
  | zero =>
    intro frames s _ f sp h
    rw [descend_zero] at h
    cases h
  | succ fuel ih =>
    intro frames s safe f sp h
    rw [descend_succ] at h
    cases hp : s.pushFrame frame with
    | none =>
      simp only [hp] at h
      cases h
      exact safe
    | some s' =>
      simp only [hp] at h
      have hs' : s'.Safe := pushFrame_preserves_safe safe hp
      change descend frame fuel (frames + 1) s' = .trapped f sp at h
      obtain ⟨h1, h2⟩ := ih (frames + 1) s' hs' f sp h
      have htop : s'.top = s.top := pushFrame_top hp
      have hlim : s'.limit = s.limit := by
        unfold Stack.limit
        rw [htop]
      have h1' : s.limit ≤ sp := by
        rw [← hlim]
        exact h1
      have h2' : sp ≤ s.top := by
        rw [← htop]
        exact h2
      exact ⟨h1', h2'⟩

/-- A 256-byte frame exhausts the 16 KiB budget after exactly 64 frames. -/
theorem stack_256_traps_64 :
    descend 256 65 0 { top := 16384, sp := 16384 } = .trapped 64 0 := by
  decide

/-- A 512-byte frame exhausts the same budget after 32 frames. -/
theorem stack_512_traps_32 :
    descend 512 33 0 { top := 16384, sp := 16384 } = .trapped 32 0 := by
  decide

/-- The first trap happens with the stack pointer at `limit = top - budget`. -/
theorem stack_512_trap_at_limit :
    ({ top := 16384, sp := 16384 } : Stack).limit = 0 ∧
    descend 512 33 0 { top := 16384, sp := 16384 } = .trapped 32 0 := by
  decide

end BoofheadLean.TaskStack
