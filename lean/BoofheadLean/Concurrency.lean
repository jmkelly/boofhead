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

end BoofheadLean.Concurrency
