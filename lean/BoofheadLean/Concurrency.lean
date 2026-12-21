/- Boofhead concurrency invariants.

   Two models from SPEC.md 5.7, 9.1 and 10.2:

   1. Frozen sharing and pure kernels. `mem.freeze` consumes a Vec and returns
      a copy-shaped read-only `Frozen[T]`. A pure `par` kernel may read Frozen
      context or copy-shaped elements but may not write; writes are exclusive
      and impossible once a location is frozen. The theorem says accepted
      transitions preserve race freedom and that a frozen location cannot be
      written.

   2. Task join and region join. `task.spawn` creates a handle in the spawn
      region; `task.join` consumes it once (a second join is E0410); region
      exit joins every task still pending in that region, so no task outlives
      its region. The theorem says pending tasks always belong to a live
      region and a region exit leaves no pending task in the exited region. -/
namespace BoofheadLean.Concurrency

set_option linter.unusedSimpArgs false

/- ------------------------------------------------------------------ -/
/- Part 1: Frozen sharing and pure kernels                            -/
/- ------------------------------------------------------------------ -/

abbrev LocId := Nat
abbrev Worker := Nat

structure Loc where
  frozen : Bool
  writer : Option Worker
  readers : List Worker
  deriving DecidableEq, Repr

def Loc.mutableFree : Loc := ⟨false, none, []⟩

structure FrozenState where
  loc : LocId → Loc

def initialFrozen : FrozenState := ⟨fun _ => Loc.mutableFree⟩

def FrozenState.setLoc (s : FrozenState) (r : LocId) (l : Loc) : FrozenState :=
  { s with loc := fun x => if x = r then l else s.loc x }

@[simp] theorem FrozenState.setLoc_same (s : FrozenState) (r : LocId) (l : Loc) :
    (s.setLoc r l).loc r = l := by simp [FrozenState.setLoc]

@[simp] theorem FrozenState.setLoc_ne (s : FrozenState) (r : LocId) (l : Loc) {x : LocId}
    (ne : x ≠ r) : (s.setLoc r l).loc x = s.loc x := by
  simp [FrozenState.setLoc, ne]

inductive COp where
  | freeze (root : LocId)
  | readFrozen (root : LocId) (worker : Worker)
  | kernelRead (root : LocId) (worker : Worker)
  | writeMutable (root : LocId) (worker : Worker)
  | endWrite (root : LocId) (worker : Worker)
  deriving DecidableEq, Repr

def step (s : FrozenState) : COp → Option FrozenState
  | .freeze root =>
    let l := s.loc root
    if l.frozen = false ∧ l.writer = none ∧ l.readers = [] then
      some (s.setLoc root { l with frozen := true })
    else none
  | .readFrozen root worker =>
    let l := s.loc root
    if l.frozen = true then
      some (s.setLoc root { l with readers := worker :: l.readers })
    else none
  | .kernelRead root worker =>
    let l := s.loc root
    if l.frozen = true then
      some (s.setLoc root { l with readers := worker :: l.readers })
    else none
  | .writeMutable root worker =>
    let l := s.loc root
    if l.frozen = false ∧ l.writer = none ∧ l.readers = [] then
      some (s.setLoc root { l with writer := some worker })
    else none
  | .endWrite root worker =>
    let l := s.loc root
    if l.writer = some worker then
      some (s.setLoc root { l with writer := none })
    else none

def run (s : FrozenState) : List COp → Option FrozenState
  | [] => some s
  | op :: rest =>
    match step s op with
    | none => none
    | some s' => run s' rest

/-- Race freedom: a frozen location has no writer, and a location with a live
    writer is mutable and has no readers. -/
def RaceFree (s : FrozenState) : Prop :=
  ∀ root,
    ((s.loc root).frozen = true → (s.loc root).writer = none) ∧
    (∀ w, (s.loc root).writer = some w →
      (s.loc root).frozen = false ∧ (s.loc root).readers = [])

theorem initial_raceFree : RaceFree initialFrozen := by
  intro root
  simp [initialFrozen, Loc.mutableFree]

theorem step_preserves_raceFree {s s' : FrozenState} {op : COp}
    (inv : RaceFree s) (accepted : step s op = some s') : RaceFree s' := by
  cases op with
  | freeze root =>
    simp only [step] at accepted
    split at accepted
    · rename_i guard
      obtain ⟨hfrozen, hwriter, hreaders⟩ := guard
      cases accepted
      intro r
      by_cases same : r = root
      · subst same
        simp only [FrozenState.setLoc_same]
        constructor
        · intro _; exact hwriter
        · intro w hw
          rw [hwriter] at hw
          simp at hw
      · simp [FrozenState.setLoc, same]
        exact inv r
    · cases accepted
  | readFrozen root worker =>
    simp only [step] at accepted
    split at accepted
    · rename_i hfrozen
      cases accepted
      intro r
      by_cases same : r = root
      · subst same
        simp only [FrozenState.setLoc_same]
        constructor
        · intro _; exact (inv r).1 hfrozen
        · intro w hw
          have hwNone : (s.loc r).writer = none := (inv r).1 hfrozen
          rw [hwNone] at hw
          simp at hw
      · simp [FrozenState.setLoc, same]
        exact inv r
    · cases accepted
  | kernelRead root worker =>
    simp only [step] at accepted
    split at accepted
    · rename_i hfrozen
      cases accepted
      intro r
      by_cases same : r = root
      · subst same
        simp only [FrozenState.setLoc_same]
        constructor
        · intro _; exact (inv r).1 hfrozen
        · intro w hw
          have hwNone : (s.loc r).writer = none := (inv r).1 hfrozen
          rw [hwNone] at hw
          simp at hw
      · simp [FrozenState.setLoc, same]
        exact inv r
    · cases accepted
  | writeMutable root worker =>
    simp only [step] at accepted
    split at accepted
    · rename_i guard
      obtain ⟨hfrozen, hwriter, hreaders⟩ := guard
      cases accepted
      intro r
      by_cases same : r = root
      · subst same
        simp only [FrozenState.setLoc_same]
        constructor
        · intro h
          rw [hfrozen] at h
          simp at h
        · intro w hw
          simp at hw
          subst hw
          exact ⟨hfrozen, hreaders⟩
      · simp [FrozenState.setLoc, same]
        exact inv r
    · cases accepted
  | endWrite root worker =>
    simp only [step] at accepted
    split at accepted
    · rename_i hwriter
      cases accepted
      intro r
      by_cases same : r = root
      · subst same
        simp only [FrozenState.setLoc_same]
        have hf : (s.loc r).frozen = false := ((inv r).2 worker hwriter).1
        constructor
        · intro h; simp [hf] at h
        · intro w hw
          simp at hw
      · simp [FrozenState.setLoc, same]
        exact inv r
    · cases accepted

/-- A frozen location cannot be written (the mutation is rejected). -/
theorem frozen_never_written {s : FrozenState} {root : LocId} {w : Worker}
    (hfrozen : (s.loc root).frozen = true) :
    step s (.writeMutable root w) = none := by
  simp [step, hfrozen]

/-- A `kernelRead` is accepted only on a Frozen location: a pure kernel can
    share immutable data but cannot observe mutable storage. -/
theorem kernel_read_requires_frozen {s s' : FrozenState} {root : LocId} {w : Worker}
    (accepted : step s (.kernelRead root w) = some s') :
    (s.loc root).frozen = true := by
  by_cases h : (s.loc root).frozen = true
  · exact h
  · have hf : (s.loc root).frozen = false := by
      cases hb : (s.loc root).frozen <;> simp_all
    simp [step, hf] at accepted

/-- A mutable write is accepted only while the location is not frozen. -/
theorem write_requires_mutable {s s' : FrozenState} {root : LocId} {w : Worker}
    (accepted : step s (.writeMutable root w) = some s') :
    (s.loc root).frozen = false ∧ (s.loc root).writer = none ∧
      (s.loc root).readers = [] := by
  simp only [step] at accepted
  split at accepted
  · rename_i guard
    exact guard
  · cases accepted

/-- After an accepted write, a second concurrent write to the same root is
    rejected. -/
theorem second_write_rejected {s s' : FrozenState} {root : LocId} {w1 w2 : Worker}
    (accepted : step s (.writeMutable root w1) = some s') :
    step s' (.writeMutable root w2) = none := by
  simp only [step] at accepted
  split at accepted
  · rename_i guard
    cases accepted
    simp [step, FrozenState.setLoc_same]
  · cases accepted

/-- Freezing consumes the mutable value: a write after freeze is rejected. -/
theorem write_after_freeze_rejected :
    run initialFrozen [.freeze 1, .writeMutable 1 0] = none := by
  simp [run, step, initialFrozen, Loc.mutableFree, FrozenState.setLoc]

/-- Shared reads by several workers (including pure kernels) succeed on a
    frozen location. -/
theorem frozen_shared_reads_accepted :
    (run initialFrozen [.freeze 1, .kernelRead 1 0, .kernelRead 1 1,
      .readFrozen 1 2]).isSome = true := by
  simp [run, step, initialFrozen, Loc.mutableFree, FrozenState.setLoc]

/-- A pure kernel cannot read a mutable (unfrozen) location in this race-free
    model. -/
theorem kernel_read_mutable_rejected :
    run initialFrozen [.kernelRead 1 0] = none := by
  simp [run, step, initialFrozen, Loc.mutableFree]

/-- After a write, a frozen read is rejected until the write ends. -/
theorem read_while_writing_rejected :
    run initialFrozen [.writeMutable 1 0, .kernelRead 1 1] = none := by
  simp [run, step, initialFrozen, Loc.mutableFree, FrozenState.setLoc]

/-- After a write ends, the location can be frozen and read concurrently. -/
theorem write_end_then_freeze_accepted :
    (run initialFrozen [.writeMutable 1 0, .endWrite 1 0, .freeze 1,
      .kernelRead 1 1]).isSome = true := by
  simp [run, step, initialFrozen, Loc.mutableFree, FrozenState.setLoc]

/- ------------------------------------------------------------------ -/
/- Part 2: Task join and region join                                 -/
/- ------------------------------------------------------------------ -/

abbrev RegionId := Nat
abbrev TaskId := Nat

inductive TaskStatus where
  | pending
  | joined
  deriving DecidableEq, Repr

structure Task where
  region : RegionId
  status : TaskStatus
  deriving DecidableEq, Repr

structure TaskWorld where
  regionStack : List RegionId
  tasks : TaskId → Option Task

def initialTaskWorld : TaskWorld := ⟨[0], fun _ => none⟩

def TaskWorld.setTask (w : TaskWorld) (t : TaskId) (task : Task) : TaskWorld :=
  { w with tasks := fun x => if x = t then some task else w.tasks x }

@[simp] theorem TaskWorld.setTask_same (w : TaskWorld) (t : TaskId) (task : Task) :
    (w.setTask t task).tasks t = some task := by simp [TaskWorld.setTask]

@[simp] theorem TaskWorld.setTask_ne (w : TaskWorld) (t : TaskId) (task : Task) {x : TaskId}
    (ne : x ≠ t) : (w.setTask t task).tasks x = w.tasks x := by
  simp [TaskWorld.setTask, ne]

def TaskWorld.closeRegion (w : TaskWorld) (r : RegionId) (rest : List RegionId) : TaskWorld :=
  { regionStack := rest,
    tasks := fun t =>
      match w.tasks t with
      | some task => if task.region = r then some { task with status := .joined } else some task
      | none => none }

inductive TOp where
  | spawn (task : TaskId)
  | join (task : TaskId)
  | enterRegion (region : RegionId)
  | exitRegion
  deriving DecidableEq, Repr

def taskStep (s : TaskWorld) : TOp → Option TaskWorld
  | .spawn t =>
    match s.regionStack with
    | [] => none
    | r :: _ =>
      if s.tasks t = none then
        some { s with
          tasks := fun x => if x = t then some ⟨r, .pending⟩ else s.tasks x }
      else none
  | .join t =>
    match s.tasks t with
    | none => none
    | some task =>
      if task.status = .pending ∧ task.region ∈ s.regionStack then
        some (s.setTask t { task with status := .joined })
      else none
  | .enterRegion r =>
    if r ∈ s.regionStack then none
    else some { s with regionStack := r :: s.regionStack }
  | .exitRegion =>
    match s.regionStack with
    | [] => none
    | [_] => none
    | r :: rest => some (s.closeRegion r rest)

def runTask (s : TaskWorld) : List TOp → Option TaskWorld
  | [] => some s
  | op :: rest =>
    match taskStep s op with
    | none => none
    | some s' => runTask s' rest

/-- Every pending task belongs to a live region on the region stack. -/
def TaskWellFormed (s : TaskWorld) : Prop :=
  s.regionStack ≠ [] ∧
  ∀ t task, s.tasks t = some task → task.status = .pending →
    task.region ∈ s.regionStack

theorem initial_taskWellFormed : TaskWellFormed initialTaskWorld := by
  refine ⟨?_, ?_⟩
  · simp [initialTaskWorld]
  · intro t task ht
    simp [initialTaskWorld] at ht

private theorem closeRegion_pending {w : TaskWorld} {r : RegionId} {rest : List RegionId}
    {t : TaskId} {task : Task}
    (h : (w.closeRegion r rest).tasks t = some task)
    (hp : task.status = .pending) :
    w.tasks t = some task ∧ task.region ≠ r := by
  unfold TaskWorld.closeRegion at h
  cases ht : w.tasks t with
  | none => simp [ht] at h
  | some old =>
    by_cases sameRegion : old.region = r
    · simp [ht, sameRegion] at h
      cases h
      simp at hp
    · simp [ht, sameRegion] at h
      cases h
      exact ⟨rfl, sameRegion⟩

theorem taskStep_preserves_wellFormed {s s' : TaskWorld} {op : TOp}
    (inv : TaskWellFormed s) (accepted : taskStep s op = some s') :
    TaskWellFormed s' := by
  obtain ⟨stackNonempty, pendingLive⟩ := inv
  cases op with
  | spawn t =>
    simp only [taskStep] at accepted
    cases hs : s.regionStack with
    | nil => simp [hs] at accepted
    | cons r rest =>
      by_cases fresh : s.tasks t = none
      · simp [taskStep, hs, fresh] at accepted
        cases accepted
        refine ⟨?_, ?_⟩
        · simp
        · intro tid task htask hpending
          by_cases same : tid = t
          · subst same
            simp at htask
            cases htask
            simp
          · simp [TaskWorld.setTask, same] at htask
            have hmem := pendingLive tid task htask hpending
            rw [hs] at hmem
            exact hmem
      · simp [taskStep, hs, fresh] at accepted
  | join t =>
    simp only [taskStep] at accepted
    cases ht : s.tasks t with
    | none => simp [ht] at accepted
    | some task =>
      by_cases guard : task.status = .pending ∧ task.region ∈ s.regionStack
      · simp [taskStep, ht, guard] at accepted
        cases accepted
        refine ⟨stackNonempty, ?_⟩
        intro tid task' htask' hpending
        by_cases same : tid = t
        · subst same
          simp [TaskWorld.setTask_same] at htask'
          cases htask'
          simp at hpending
        · simp [TaskWorld.setTask, same] at htask'
          exact pendingLive tid task' htask' hpending
      · simp [taskStep, ht, guard] at accepted
  | enterRegion r =>
    simp only [taskStep] at accepted
    by_cases seen : r ∈ s.regionStack
    · simp [taskStep, seen] at accepted
    · simp [taskStep, seen] at accepted
      cases accepted
      refine ⟨by simp, ?_⟩
      intro t task htask hpending
      exact List.mem_cons_of_mem r (pendingLive t task htask hpending)
  | exitRegion =>
    simp only [taskStep] at accepted
    cases hs : s.regionStack with
    | nil => simp [hs] at accepted
    | cons r rest =>
      cases rest with
      | nil => simp [hs] at accepted
      | cons r2 rest2 =>
        simp [taskStep, hs] at accepted
        cases accepted
        have hmemEq : s.regionStack = r :: r2 :: rest2 := hs
        refine ⟨?_, ?_⟩
        · simp [TaskWorld.closeRegion]
        · intro t task htask hpending
          have hClose := closeRegion_pending htask hpending
          have hmem : task.region ∈ r :: r2 :: rest2 := by
            have := pendingLive t task hClose.1 hpending
            simpa [hmemEq] using this
          have hne : task.region ≠ r := hClose.2
          simp only [TaskWorld.closeRegion]
          simp only [List.mem_cons] at hmem ⊢
          cases hmem with
          | inl same => exact False.elim (hne same)
          | inr tail => exact tail

/-- `task.join` consumes the handle: a second join of the same task is E0410. -/
theorem join_consumes_once {s s' : TaskWorld} {t : TaskId}
    (accepted : taskStep s (.join t) = some s') :
    taskStep s' (.join t) = none := by
  simp only [taskStep] at accepted
  cases ht : s.tasks t with
  | none => simp [ht] at accepted
  | some task =>
    by_cases guard : task.status = .pending ∧ task.region ∈ s.regionStack
    · simp [taskStep, ht, guard] at accepted
      cases accepted
      simp [taskStep, TaskWorld.setTask_same]
    · simp [taskStep, ht, guard] at accepted

/-- A joined handle cannot be joined again. -/
theorem joined_task_rejected {s : TaskWorld} {t : TaskId} {task : Task}
    (ht : s.tasks t = some task) (hjoined : task.status = .joined) :
    taskStep s (.join t) = none := by
  simp [taskStep, ht, hjoined]

/-- Exiting a region joins every pending task owned by that region; no task
    outlives its spawn region. -/
theorem exit_joins_region_tasks {s s' : TaskWorld} {r : RegionId} {rest : List RegionId}
    (hs : s.regionStack = r :: rest) (hrest : rest ≠ [])
    (accepted : taskStep s .exitRegion = some s') :
    s'.regionStack = rest ∧
    ∀ t task, s.tasks t = some task → task.region = r →
      s'.tasks t = some { task with status := .joined } := by
  cases rest with
  | nil => exact False.elim (hrest rfl)
  | cons r2 rest2 =>
    simp only [taskStep] at accepted
    have hstack : s.regionStack = r :: r2 :: rest2 := hs
    rw [hstack] at accepted
    simp at accepted
    cases accepted
    constructor
    · simp [TaskWorld.closeRegion]
    · intro t task htask hregion
      simp [TaskWorld.closeRegion, htask, hregion]

/-- A concrete trace: spawn t1 in the root region, enter a child region, spawn
    t2, exit the child (t2 is joined), then a second join of t2 is rejected. -/
theorem exit_joins_child_then_second_join_rejected :
    runTask initialTaskWorld [.spawn 1, .enterRegion 1, .spawn 2, .exitRegion,
      .join 2] = none := by
  simp [runTask, taskStep, initialTaskWorld, TaskWorld.setTask,
    TaskWorld.closeRegion]

/-- The spawned task in the root region can still be joined after the child
    region exits. -/
theorem root_task_survives_child_exit_accepted :
    (runTask initialTaskWorld [.spawn 1, .enterRegion 1, .spawn 2, .exitRegion,
      .join 1]).isSome = true := by
  simp [runTask, taskStep, initialTaskWorld, TaskWorld.setTask,
    TaskWorld.closeRegion]

/-- Joining the same task twice is rejected. -/
theorem double_join_trace_rejected :
    runTask initialTaskWorld [.spawn 1, .join 1, .join 1] = none := by
  simp [runTask, taskStep, initialTaskWorld, TaskWorld.setTask]

/-- A task spawned after a region exits belongs to the enclosing target
    region, never the exited one. -/
theorem exit_root_region_rejected :
    runTask initialTaskWorld [.exitRegion] = none := by
  simp [runTask, taskStep, initialTaskWorld]

/- ------------------------------------------------------------------ -/
/- Part 3: par chunk geometry (SPEC 10.2 and 12)                       -/
/- ------------------------------------------------------------------ -/

theorem nat_mul_add_one (a b : Nat) : (a + 1) * b = a * b + b := by
  rw [Nat.add_mul, Nat.one_mul]

/-- Chunk count mirror of `boofhead_par_shape` in
    `selfhost/runtime_text.bh`: `span = hi - lo` (truncated, as in C),
    `nchunks = span / grain + (span % grain != 0)`. `grain = 0` is the
    runtime's T0003 division trap at the call site, modelled here as
    rejection: `none`, never a chunk. -/
def parChunkCount (lo hi grain : Nat) : Option Nat :=
  if grain = 0 then none
  else some ((hi - lo) / grain + (if (hi - lo) % grain = 0 then 0 else 1))

/-- The count value used under a `grain ≠ 0` hypothesis. -/
def parChunkCountVal (lo hi grain : Nat) : Nat :=
  (hi - lo) / grain + (if (hi - lo) % grain = 0 then 0 else 1)

theorem parChunkCount_of_ne_zero {lo hi grain : Nat} (hg : grain ≠ 0) :
    parChunkCount lo hi grain = some (parChunkCountVal lo hi grain) := by
  simp [parChunkCount, parChunkCountVal, hg]

/-- `grain = 0` is rejected (the runtime traps T0003); there is no chunk. -/
theorem parChunkCount_grain_zero (lo hi : Nat) :
    parChunkCount lo hi 0 = none := by
  simp [parChunkCount]

/-- Chunk `j` is `[lo + j*grain, min (lo + (j+1)*grain, hi))` (SPEC 12),
    present exactly when `j` is below the chunk count. -/
def parChunkBounds (lo hi grain j : Nat) : Option (Nat × Nat) :=
  match parChunkCount lo hi grain with
  | none => none
  | some n =>
    if j < n then some (lo + j * grain, min (lo + (j + 1) * grain) hi)
    else none

/-- The indices of chunk `j` as a list; empty when there is no such chunk
    (out of range, empty span, or the `grain = 0` trap at the call site). -/
def parChunkRange (lo hi grain j : Nat) : List Nat :=
  match parChunkBounds lo hi grain j with
  | some (a, b) => List.range' a (b - a)
  | none => []

theorem parChunkBounds_grain_zero (lo hi j : Nat) :
    parChunkBounds lo hi 0 j = none := by
  simp [parChunkBounds, parChunkCount]

theorem parChunkRange_grain_zero (lo hi j : Nat) :
    parChunkRange lo hi 0 j = [] := by
  simp [parChunkRange, parChunkBounds_grain_zero]

theorem parChunkBounds_some {lo hi grain j : Nat} (hg : grain ≠ 0)
    (hj : j < parChunkCountVal lo hi grain) :
    parChunkBounds lo hi grain j =
      some (lo + j * grain, min (lo + (j + 1) * grain) hi) := by
  simp [parChunkBounds, parChunkCount_of_ne_zero hg, hj]

theorem parChunkBounds_none_of_ge {lo hi grain j : Nat} (hg : grain ≠ 0)
    (hj : parChunkCountVal lo hi grain ≤ j) :
    parChunkBounds lo hi grain j = none := by
  have hnot : ¬ j < parChunkCountVal lo hi grain := Nat.not_lt.mpr hj
  simp [parChunkBounds, parChunkCount_of_ne_zero hg, hnot]

theorem parChunkRange_eq_nil_of_ge {lo hi grain j : Nat} (hg : grain ≠ 0)
    (hj : parChunkCountVal lo hi grain ≤ j) :
    parChunkRange lo hi grain j = [] := by
  simp [parChunkRange, parChunkBounds_none_of_ge hg hj]

theorem parChunkCountVal_eq_zero_of_hi_le {lo hi grain : Nat} (h : hi ≤ lo) :
    parChunkCountVal lo hi grain = 0 := by
  have hs : hi - lo = 0 := Nat.sub_eq_zero_of_le h
  simp [parChunkCountVal, hs]

/-- An empty span has no chunks at all: every chunk range is empty. -/
theorem parChunkRange_eq_nil_of_hi_le {lo hi grain : Nat} (hg : grain ≠ 0)
    (h : hi ≤ lo) (j : Nat) :
    parChunkRange lo hi grain j = [] := by
  apply parChunkRange_eq_nil_of_ge hg
  rw [parChunkCountVal_eq_zero_of_hi_le h]
  exact Nat.zero_le j

theorem mem_range'_sub_interval {a b x : Nat} :
    x ∈ List.range' a (b - a) ↔ a ≤ x ∧ x < b := by
  simp only [List.mem_range']
  constructor
  · rintro ⟨i, hi, rfl⟩
    omega
  · rintro ⟨h1, h2⟩
    exact ⟨x - a, by omega, by omega⟩

/-- Membership in chunk `j`, precisely: `j` is a real chunk and `x` lies
    in `[lo + j*grain, min (lo + (j+1)*grain, hi))`. -/
theorem mem_parChunkRange_iff {lo hi grain j x : Nat} (hg : grain ≠ 0) :
    x ∈ parChunkRange lo hi grain j ↔
      j < parChunkCountVal lo hi grain ∧ lo + j * grain ≤ x ∧
        x < min (lo + (j + 1) * grain) hi := by
  by_cases hj : j < parChunkCountVal lo hi grain
  · have hb := parChunkBounds_some hg hj
    simp only [parChunkRange, hb]
    rw [mem_range'_sub_interval]
    constructor
    · rintro ⟨h1, h2⟩
      exact ⟨hj, h1, h2⟩
    · rintro ⟨_, h1, h2⟩
      exact ⟨h1, h2⟩
  · have hb := parChunkBounds_none_of_ge hg (by omega : parChunkCountVal lo hi grain ≤ j)
    simp [parChunkRange, hb, hj]

/-- Every chunk's indices lie inside `[lo, hi)` (the `min` clamp). -/
theorem parChunkRange_subset_interval {lo hi grain j x : Nat}
    (hg : 0 < grain) (hx : x ∈ parChunkRange lo hi grain j) :
    lo ≤ x ∧ x < hi := by
  have h := (mem_parChunkRange_iff (Nat.pos_iff_ne_zero.mp hg)).mp hx
  have h1 : lo ≤ lo + j * grain := Nat.le_add_right lo (j * grain)
  exact ⟨Nat.le_trans h1 h.2.1,
    Nat.lt_of_lt_of_le h.2.2 (Nat.min_le_right _ _)⟩

/-- Distinct chunks are disjoint: no index lies in two chunks. -/
theorem parChunkRanges_disjoint {lo hi grain j k : Nat} (hg : grain ≠ 0)
    (hjk : j ≠ k) :
    ∀ x, x ∈ parChunkRange lo hi grain j → x ∉ parChunkRange lo hi grain k := by
  intro x hxj hxk
  have hj := (mem_parChunkRange_iff hg).mp hxj
  have hk := (mem_parChunkRange_iff hg).mp hxk
  have hjlt : x < lo + (j + 1) * grain :=
    Nat.lt_of_lt_of_le hj.2.2 (Nat.min_le_left _ _)
  have hklt : x < lo + (k + 1) * grain :=
    Nat.lt_of_lt_of_le hk.2.2 (Nat.min_le_left _ _)
  cases Nat.lt_or_gt_of_ne hjk with
  | inl hlt =>
    have hle : (j + 1) * grain ≤ k * grain :=
      Nat.mul_le_mul_right grain hlt
    have hle2 : lo + (j + 1) * grain ≤ lo + k * grain :=
      Nat.add_le_add_left hle lo
    omega
  | inr hlt =>
    have hle : (k + 1) * grain ≤ j * grain :=
      Nat.mul_le_mul_right grain hlt
    have hle2 : lo + (k + 1) * grain ≤ lo + j * grain :=
      Nat.add_le_add_left hle lo
    omega

/-- The chunk count covers the span: `span ≤ count * grain`. -/
theorem parChunkCountVal_mul_ge {lo hi grain : Nat} (hg : 0 < grain) :
    hi - lo ≤ parChunkCountVal lo hi grain * grain := by
  have hdm := Nat.div_add_mod (hi - lo) grain
  have hr := Nat.mod_lt (hi - lo) hg
  by_cases hr0 : (hi - lo) % grain = 0
  · have hval : parChunkCountVal lo hi grain = (hi - lo) / grain := by
      simp [parChunkCountVal, hr0]
    have hmul : (hi - lo) / grain * grain = grain * ((hi - lo) / grain) :=
      Nat.mul_comm _ _
    rw [hval]
    omega
  · have hval : parChunkCountVal lo hi grain = (hi - lo) / grain + 1 := by
      simp [parChunkCountVal, hr0]
    have hexp := nat_mul_add_one ((hi - lo) / grain) grain
    have hmul : (hi - lo) / grain * grain = grain * ((hi - lo) / grain) :=
      Nat.mul_comm _ _
    rw [hval]
    omega

/-- `j` is a real chunk index iff its start lies inside the span. -/
theorem parChunkIndex_lt_count {lo hi grain j : Nat} (hg : 0 < grain)
    (_hspan : 0 < hi - lo) :
    j < parChunkCountVal lo hi grain ↔ j * grain < hi - lo := by
  have hdm := Nat.div_add_mod (hi - lo) grain
  have hmod := Nat.mod_lt (hi - lo) hg
  by_cases hr0 : (hi - lo) % grain = 0
  · have hval : parChunkCountVal lo hi grain = (hi - lo) / grain := by
      simp [parChunkCountVal, hr0]
    rw [hval]
    constructor
    · intro hj
      have h1 : (j + 1) * grain ≤ (hi - lo) / grain * grain :=
        Nat.mul_le_mul_right grain hj
      have hexp := nat_mul_add_one j grain
      have hmul : (hi - lo) / grain * grain = grain * ((hi - lo) / grain) :=
        Nat.mul_comm _ _
      omega
    · intro hj
      have hmul : (hi - lo) / grain * grain = grain * ((hi - lo) / grain) :=
        Nat.mul_comm _ _
      have hlt : j * grain < (hi - lo) / grain * grain := by omega
      exact (Nat.mul_lt_mul_right hg).mp hlt
  · have hval : parChunkCountVal lo hi grain = (hi - lo) / grain + 1 := by
      simp [parChunkCountVal, hr0]
    rw [hval]
    constructor
    · intro hj
      have hle : j ≤ (hi - lo) / grain := by omega
      have h1 : j * grain ≤ (hi - lo) / grain * grain :=
        Nat.mul_le_mul_right grain hle
      have hmul : (hi - lo) / grain * grain = grain * ((hi - lo) / grain) :=
        Nat.mul_comm _ _
      have hrpos : 0 < (hi - lo) % grain := Nat.pos_of_ne_zero hr0
      omega
    · intro hj
      by_cases hle : j ≤ (hi - lo) / grain
      · omega
      · exfalso
        have hle' : (hi - lo) / grain + 1 ≤ j := by omega
        have h1 : ((hi - lo) / grain + 1) * grain ≤ j * grain :=
          Nat.mul_le_mul_right grain hle'
        have hexp := nat_mul_add_one ((hi - lo) / grain) grain
        have hmul : (hi - lo) / grain * grain = grain * ((hi - lo) / grain) :=
          Nat.mul_comm _ _
        omega

/-- An in-range chunk is nonempty: its start index is a member. -/
theorem parChunkRange_nonempty_of_lt {lo hi grain j : Nat} (hg : 0 < grain)
    (hspan : 0 < hi - lo) (hj : j < parChunkCountVal lo hi grain) :
    ∃ x, x ∈ parChunkRange lo hi grain j := by
  refine ⟨lo + j * grain, ?_⟩
  rw [mem_parChunkRange_iff (Nat.pos_iff_ne_zero.mp hg)]
  have hlt : j * grain < hi - lo :=
    (parChunkIndex_lt_count hg hspan).mp hj
  have hexp : lo + (j + 1) * grain = lo + (j * grain + grain) := by
    rw [nat_mul_add_one]
  omega

/-- Coverage: every index in `[lo, hi)` lies in some chunk. The chunk is
    `(x - lo) / grain`. -/
theorem parChunk_coverage {lo hi grain x : Nat} (hg : 0 < grain)
    (hlo : lo < hi) (hx1 : lo ≤ x) (hx2 : x < hi) :
    ∃ j, x ∈ parChunkRange lo hi grain j := by
  have hdm := Nat.div_add_mod (x - lo) grain
  have hmod := Nat.mod_lt (x - lo) hg
  have hspan : 0 < hi - lo := Nat.sub_pos_of_lt hlo
  have hjlt : (x - lo) / grain * grain < hi - lo := by
    have hmul : (x - lo) / grain * grain = grain * ((x - lo) / grain) :=
      Nat.mul_comm _ _
    omega
  have hjc : (x - lo) / grain < parChunkCountVal lo hi grain :=
    (parChunkIndex_lt_count hg hspan).mpr hjlt
  refine ⟨(x - lo) / grain, ?_⟩
  rw [mem_parChunkRange_iff (Nat.pos_iff_ne_zero.mp hg)]
  refine ⟨hjc, ?_, ?_⟩
  · have hmul : (x - lo) / grain * grain = grain * ((x - lo) / grain) :=
      Nat.mul_comm _ _
    omega
  · have hexp : lo + ((x - lo) / grain + 1) * grain =
        lo + (grain * ((x - lo) / grain) + grain) := by
      rw [nat_mul_add_one, Nat.mul_comm ((x - lo) / grain) grain]
    omega

/-- Partition: every index in `[lo, hi)` lies in exactly one chunk. -/
theorem parChunks_partition {lo hi grain x : Nat} (hg : 0 < grain)
    (hlo : lo < hi) (hx1 : lo ≤ x) (hx2 : x < hi) :
    ∃ j, x ∈ parChunkRange lo hi grain j ∧
      ∀ k, x ∈ parChunkRange lo hi grain k → k = j := by
  obtain ⟨j, hj⟩ := parChunk_coverage hg hlo hx1 hx2
  refine ⟨j, hj, ?_⟩
  intro k hk
  by_cases hkj : k = j
  · exact hkj
  · exfalso
    exact parChunkRanges_disjoint (Nat.pos_iff_ne_zero.mp hg) hkj x hk hj

theorem parChunks_partition_range' {lo hi grain : Nat} (hg : 0 < grain)
    (hlo : lo < hi) :
    ∀ x ∈ List.range' lo (hi - lo),
      ∃ j, x ∈ parChunkRange lo hi grain j ∧
        ∀ k, x ∈ parChunkRange lo hi grain k → k = j := by
  intro x hx
  rw [mem_range'_sub_interval] at hx
  exact parChunks_partition hg hlo hx.1 hx.2

/-- Concrete traces for the geometry: first chunk, clamped last chunk,
    out-of-range chunk, offset span, empty span, and the grain trap. -/
theorem parChunkRange_example_first : parChunkRange 0 10 3 0 = [0, 1, 2] := rfl

theorem parChunkRange_example_clamped_last : parChunkRange 0 10 3 3 = [9] := rfl

theorem parChunkRange_example_out_of_range : parChunkRange 0 10 3 4 = [] := rfl

theorem parChunkRange_example_offset : parChunkRange 2 12 5 1 = [7, 8, 9, 10, 11] := rfl

theorem parChunkRange_example_empty_span : parChunkRange 5 5 2 0 = [] := rfl

theorem parChunkCount_example_grain_zero : parChunkCount 0 10 0 = none := rfl

theorem parChunkBounds_example_clamped_last :
    parChunkBounds 0 10 3 3 = some (9, 10) := rfl

/- ------------------------------------------------------------------ -/
/- Part 4: slot and range writes; worker-order independence            -/
/- ------------------------------------------------------------------ -/

/-- A result-slot array as a function `Nat → Nat`; a chunk write replaces
    one slot. For `par.chunks` chunk `j` writes slot `j` and nothing else
    (SPEC 10.2/12); for `par.update`/`par.map` the range form below is
    the per-element version. -/
def slotUpdate (slots : Nat → Nat) (j v : Nat) : Nat → Nat :=
  fun i => if i = j then v else slots i

theorem slotUpdate_self (slots : Nat → Nat) (j v : Nat) :
    slotUpdate slots j v j = v := by
  simp [slotUpdate]

theorem slotUpdate_other {slots : Nat → Nat} {j v i : Nat} (h : i ≠ j) :
    slotUpdate slots j v i = slots i := by
  simp [slotUpdate, h]

/-- Writes to distinct slots commute: the final array does not depend on
    which worker wrote first. -/
theorem slotUpdate_comm {slots : Nat → Nat} {j k v w : Nat} (h : j ≠ k) :
    slotUpdate (slotUpdate slots j v) k w =
      slotUpdate (slotUpdate slots k w) j v := by
  funext i
  by_cases hij : i = j
  · subst hij
    simp [slotUpdate, h]
  · by_cases hik : i = k
    · subst hik
      simp [slotUpdate, hij]
    · simp [slotUpdate, hij, hik]

/-- Chunk `j`'s range write: indices in chunk `j` take the kernel's value
    `f i`, every other index keeps its previous value. This is the
    `par.update` in-place form and, indexwise, the `par.map` form where
    chunk `j` produces destination slots for its elements. -/
def writeChunkRange (slots : Nat → Nat) (lo hi grain j : Nat)
    (f : Nat → Nat) : Nat → Nat :=
  fun i => if i ∈ parChunkRange lo hi grain j then f i else slots i

theorem writeChunkRange_of_mem {slots : Nat → Nat} {lo hi grain j i : Nat}
    {f : Nat → Nat} (h : i ∈ parChunkRange lo hi grain j) :
    writeChunkRange slots lo hi grain j f i = f i := by
  simp [writeChunkRange, h]

theorem writeChunkRange_of_not_mem {slots : Nat → Nat} {lo hi grain j i : Nat}
    {f : Nat → Nat} (h : i ∉ parChunkRange lo hi grain j) :
    writeChunkRange slots lo hi grain j f i = slots i := by
  simp [writeChunkRange, h]

theorem writeChunkRange_comm_of_disjoint {slots : Nat → Nat}
    {lo hi grain j k : Nat} {f g : Nat → Nat}
    (hd : ∀ x, x ∈ parChunkRange lo hi grain j →
      x ∉ parChunkRange lo hi grain k) :
    writeChunkRange (writeChunkRange slots lo hi grain k g) lo hi grain j f =
      writeChunkRange (writeChunkRange slots lo hi grain j f) lo hi grain k g := by
  funext i
  by_cases hj : i ∈ parChunkRange lo hi grain j
  · have hk : i ∉ parChunkRange lo hi grain k := hd i hj
    simp [writeChunkRange, hj, hk]
  · by_cases hk : i ∈ parChunkRange lo hi grain k <;>
      simp [writeChunkRange, hj, hk]

/-- Range writes of distinct chunks commute. -/
theorem writeChunkRange_comm {slots : Nat → Nat} {lo hi grain j k : Nat}
    {f g : Nat → Nat} (hg : grain ≠ 0) (hjk : j ≠ k) :
    writeChunkRange (writeChunkRange slots lo hi grain k g) lo hi grain j f =
      writeChunkRange (writeChunkRange slots lo hi grain j f) lo hi grain k g :=
  writeChunkRange_comm_of_disjoint (parChunkRanges_disjoint hg hjk)

/-- Read back after the join barrier: chunk `j`'s value at its indices
    survives any later write by a different chunk. -/
theorem chunkRange_write_readback {slots : Nat → Nat} {lo hi grain j k i : Nat}
    {f g : Nat → Nat} (hg : grain ≠ 0) (hjk : j ≠ k)
    (hx : i ∈ parChunkRange lo hi grain j) :
    writeChunkRange (writeChunkRange slots lo hi grain j f) lo hi grain k g i =
      f i := by
  rw [writeChunkRange_of_not_mem (parChunkRanges_disjoint hg hjk i hx),
    writeChunkRange_of_mem hx]

/-- Slot `j` read back after another chunk's slot write keeps chunk
    `j`'s value. -/
theorem chunkSlot_write_readback {slots : Nat → Nat} {j k v w : Nat}
    (hjk : j ≠ k) :
    slotUpdate (slotUpdate slots j v) k w j = v := by
  simp [slotUpdate, hjk]

/-- Applying a list of chunk slot writes in order. -/
def runSlotWrites (slots : Nat → Nat) : List (Nat × Nat) → Nat → Nat
  | [] => slots
  | (j, v) :: rest => runSlotWrites (slotUpdate slots j v) rest

/-- Writes by chunks other than `i`'s chunk never disturb slot `i`. -/
theorem runSlotWrites_of_ne {slots : Nat → Nat} {i : Nat}
    {ws : List (Nat × Nat)}
    (h : ∀ jv ∈ ws, jv.1 ≠ i) :
    runSlotWrites slots ws i = slots i := by
  induction ws generalizing slots with
  | nil => rfl
  | cons jv rest ih =>
    obtain ⟨j, v⟩ := jv
    have hj : j ≠ i := h (j, v) (by simp)
    have htail : ∀ jv ∈ rest, jv.1 ≠ i :=
      fun jv hjv => h jv (List.mem_cons_of_mem _ hjv)
    show runSlotWrites (slotUpdate slots j v) rest i = slots i
    rw [ih htail]
    exact slotUpdate_other (Ne.symm hj)

/-- Two chunk writes in either worker order give the same array. -/
theorem runSlotWrites_two_comm {slots : Nat → Nat} {j k v w : Nat}
    (h : j ≠ k) :
    runSlotWrites slots [(j, v), (k, w)] =
      runSlotWrites slots [(k, w), (j, v)] := by
  show slotUpdate (slotUpdate slots j v) k w =
    slotUpdate (slotUpdate slots k w) j v
  exact slotUpdate_comm h

/-- Guarded slot ledger: a slot may be written once. The second write to
    the same slot is rejected; this is the double-write mutant target. -/
def slotLedgerStep (written : List Nat) (j : Nat) : Option (List Nat) :=
  if j ∈ written then none else some (j :: written)

def runSlotLedger (written : List Nat) : List Nat → Option (List Nat)
  | [] => some written
  | j :: rest =>
    match slotLedgerStep written j with
    | none => none
    | some written' => runSlotLedger written' rest

theorem slotLedgerStep_requires_unwritten {written written' : List Nat}
    {j : Nat} (h : slotLedgerStep written j = some written') :
    j ∉ written := by
  by_cases hj : j ∈ written
  · simp [slotLedgerStep, hj] at h
  · exact hj

theorem slot_second_write_rejected {written written' : List Nat} {j : Nat}
    (h : slotLedgerStep written j = some written') :
    slotLedgerStep written' j = none := by
  have hj : j ∉ written := slotLedgerStep_requires_unwritten h
  have hstep : slotLedgerStep written j = some (j :: written) := by
    simp [slotLedgerStep, hj]
  rw [hstep] at h
  cases h
  simp [slotLedgerStep]

theorem double_slot_write_trace_rejected :
    runSlotLedger [] [1, 1] = none := by
  simp [runSlotLedger, slotLedgerStep]

theorem distinct_slot_writes_accepted :
    (runSlotLedger [] [0, 1, 2]).isSome = true := by
  simp [runSlotLedger, slotLedgerStep]

/- ------------------------------------------------------------------ -/
/- Part 5: nested tasks join before the parent (SPEC 9.1/10.2)         -/
/- ------------------------------------------------------------------ -/

/-- A task's implicit region: the region its own body runs in, where the
    tasks it spawns are listed. The runtime gives every task its own region
    and joins it when the task finishes, before the parent's join returns
    (`compiler/DECISIONS.md`, "task execution"). The offset keeps these ids
    apart from the small program region ids a trace pushes. -/
def implicitRegion (t : TaskId) : RegionId := 1000 + t

/-- Ordered task step: joining a task is accepted only once its implicit
    region has been exited, so a parent join cannot complete while a nested
    task is still pending in that region. Every other operation is the
    ordinary `taskStep`. -/
def orderedTaskStep (s : TaskWorld) : TOp → Option TaskWorld
  | .join t =>
    if implicitRegion t ∈ s.regionStack then none else taskStep s (.join t)
  | op => taskStep s op

def runOrdered (s : TaskWorld) : List TOp → Option TaskWorld
  | [] => some s
  | op :: rest =>
    match orderedTaskStep s op with
    | none => none
    | some s' => runOrdered s' rest

/-- The parent cannot be joined while its implicit region is still open. -/
theorem parent_join_while_implicit_open_rejected {s : TaskWorld} {t : TaskId}
    (h : implicitRegion t ∈ s.regionStack) :
    orderedTaskStep s (.join t) = none := by
  simp [orderedTaskStep, h]

/-- An accepted ordered join implies the implicit region was already closed. -/
theorem ordered_join_requires_closed_region {s s' : TaskWorld} {t : TaskId}
    (h : orderedTaskStep s (.join t) = some s') :
    implicitRegion t ∉ s.regionStack := by
  by_cases hmem : implicitRegion t ∈ s.regionStack
  · simp [orderedTaskStep, hmem] at h
  · exact hmem

/-- A task's implicit region is entered like any other region and cannot be
    entered twice, so nested spawns all land in the one region. -/
theorem implicit_region_reenter_rejected {s : TaskWorld} {t : TaskId}
    (h : implicitRegion t ∈ s.regionStack) :
    taskStep s (.enterRegion (implicitRegion t)) = none := by
  simp [taskStep, h]

/-- Exiting the implicit region joins every task spawned inside it: the
    nested children are joined before the parent join can run. This is
    `exit_joins_region_tasks` at `r = implicitRegion t`, so the two agree. -/
theorem nested_region_exit_joins_children {s s' : TaskWorld} {t : TaskId}
    {rest : List RegionId} (hs : s.regionStack = implicitRegion t :: rest)
    (hrest : rest ≠ []) (accepted : taskStep s .exitRegion = some s') :
    ∀ u task, s.tasks u = some task → task.region = implicitRegion t →
      s'.tasks u = some { task with status := .joined } :=
  (exit_joins_region_tasks hs hrest accepted).2

/-- After the implicit region exits and the parent handle is joined, no task
    that was pending in the implicit region is still pending: the parent's
    join only completes after the nested joins. -/
theorem no_nested_task_pending_after_parent_join {s s1 s2 : TaskWorld}
    {t : TaskId} {rest : List RegionId}
    (hs : s.regionStack = implicitRegion t :: rest) (hrest : rest ≠ [])
    (hexit : taskStep s .exitRegion = some s1)
    (houter : ∀ task, s.tasks t = some task → task.region ≠ implicitRegion t)
    (hjoin : taskStep s1 (.join t) = some s2) :
    ∀ u task, s.tasks u = some task → task.region = implicitRegion t →
      task.status = .pending →
      s2.tasks u = some { task with status := .joined } := by
  intro u task ht hregion _hpending
  have hjoined : s1.tasks u = some { task with status := .joined } :=
    (exit_joins_region_tasks hs hrest hexit).2 u task ht hregion
  have htu : u ≠ t := by
    intro heq
    exact houter task (by simpa [heq] using ht) hregion
  cases ht2 : s1.tasks t with
  | none => simp [taskStep, ht2] at hjoin
  | some pt =>
    by_cases guard : pt.status = .pending ∧ pt.region ∈ s1.regionStack
    · simp [taskStep, ht2, guard] at hjoin
      cases hjoin
      rw [TaskWorld.setTask_ne _ _ _ htu]
      exact hjoined
    · simp [taskStep, ht2, guard] at hjoin

/-- Concrete trace: spawn parent 1, enter its implicit region, spawn child 2,
    exit the region (joining child 2), then join parent 1. -/
theorem nested_exit_then_parent_join_accepted :
    (runOrdered initialTaskWorld [.spawn 1, .enterRegion (implicitRegion 1),
      .spawn 2, .exitRegion, .join 1]).isSome = true := by
  simp [runOrdered, orderedTaskStep, taskStep, initialTaskWorld, TaskWorld.setTask,
    TaskWorld.closeRegion, implicitRegion]

/-- Bad trace: joining the parent while its implicit region is open is
    rejected, so a parent join never returns before the nested joins. -/
theorem parent_join_before_nested_exit_rejected :
    runOrdered initialTaskWorld [.spawn 1, .enterRegion (implicitRegion 1),
      .spawn 2, .join 1] = none := by
  simp [runOrdered, orderedTaskStep, taskStep, initialTaskWorld, TaskWorld.setTask,
    implicitRegion]

/-- Bad trace: the child was joined by the implicit region exit, so a second
    join of the child after the parent's join is rejected. -/
theorem nested_child_second_join_rejected :
    runOrdered initialTaskWorld [.spawn 1, .enterRegion (implicitRegion 1),
      .spawn 2, .exitRegion, .join 1, .join 2] = none := by
  simp [runOrdered, orderedTaskStep, taskStep, initialTaskWorld, TaskWorld.setTask,
    TaskWorld.closeRegion, implicitRegion]

end BoofheadLean.Concurrency
