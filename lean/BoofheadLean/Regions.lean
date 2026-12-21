/- Boofhead region depth and escape model.

   SPEC.md 5.4: a value of depth k may be stored into, passed to, or returned
   as a destination of depth j exactly when k <= j. Depth 0 is program memory;
   entering a `region` block raises the depth by one. `Vec`/`Buf`/`Map` values
   carry the depth of the memory they point at.

   The model keeps an environment of bindings (each with a declared capacity
   depth `cap` and an optional value `(allocation id, value depth)`) plus the
   set of live allocations with their allocation depths. A region exit frees
   every allocation deeper than the enclosing depth and drops every binding
   declared inside the region. The preservation theorem shows no surviving
   binding can reach a freed allocation. -/
namespace BoofheadLean.Regions

set_option linter.unusedSimpArgs false

abbrev Slot := Nat
abbrev AllocId := Nat

structure Binding where
  cap : Nat
  val : Option (AllocId × Nat)
  deriving DecidableEq, Repr

structure State where
  depth : Nat
  env : Slot → Option Binding
  alloc : AllocId → Option Nat

def initialState : State := ⟨0, fun _ => none, fun _ => none⟩

def State.setEnv (s : State) (slot : Slot) (b : Binding) : State :=
  { s with env := fun x => if x = slot then some b else s.env x }

def State.setAlloc (s : State) (id : AllocId) (k : Nat) : State :=
  { s with alloc := fun x => if x = id then some k else s.alloc x }

@[simp] theorem State.setEnv_same (s : State) (slot : Slot) (b : Binding) :
    (s.setEnv slot b).env slot = some b := by simp [State.setEnv]

@[simp] theorem State.setEnv_ne (s : State) (slot : Slot) (b : Binding) {x : Slot}
    (ne : x ≠ slot) : (s.setEnv slot b).env x = s.env x := by simp [State.setEnv, ne]

@[simp] theorem State.setAlloc_same (s : State) (id : AllocId) (k : Nat) :
    (s.setAlloc id k).alloc id = some k := by simp [State.setAlloc]

@[simp] theorem State.setAlloc_ne (s : State) (id : AllocId) (k : Nat) {x : AllocId}
    (ne : x ≠ id) : (s.setAlloc id k).alloc x = s.alloc x := by simp [State.setAlloc, ne]

def pruneEnv (e : Slot → Option Binding) (d : Nat) : Slot → Option Binding :=
  fun x =>
    match e x with
    | some b => if b.cap > d then none else some b
    | none => none

def pruneAlloc (a : AllocId → Option Nat) (d : Nat) : AllocId → Option Nat :=
  fun x =>
    match a x with
    | some k => if k > d then none else some k
    | none => none

private theorem pruneEnv_some {e : Slot → Option Binding} {d : Nat} {x : Slot} {b : Binding}
    (h : pruneEnv e d x = some b) : e x = some b ∧ b.cap ≤ d := by
  unfold pruneEnv at h
  cases hx : e x with
  | none => simp [hx] at h
  | some b0 =>
    by_cases deep : b0.cap > d
    · simp [hx, deep] at h
    · simp only [hx, if_neg deep, Option.some.injEq] at h
      subst h
      exact ⟨rfl, Nat.le_of_not_gt deep⟩

private theorem pruneAlloc_some {a : AllocId → Option Nat} {d : Nat} {x : AllocId} {k : Nat}
    (h : pruneAlloc a d x = some k) : a x = some k ∧ k ≤ d := by
  unfold pruneAlloc at h
  cases ha : a x with
  | none => simp [ha] at h
  | some k0 =>
    by_cases deep : k0 > d
    · simp [ha, deep] at h
    · simp only [ha, if_neg deep, Option.some.injEq] at h
      subst h
      exact ⟨rfl, Nat.le_of_not_gt deep⟩

inductive Action where
  | enter
  | exit
  | declare (slot : Slot) (cap : Nat)
  | alloc (id : AllocId) (depth : Nat)
  | store (slot : Slot) (id : AllocId)
  | escape (id : AllocId) (destDepth : Nat)
  deriving DecidableEq, Repr

/-- One checked transition. The `store` and `escape` guards are the single
    comparison `value depth <= destination depth` from SPEC.md 5.4. -/
def step (s : State) : Action → Option State
  | .enter => some { s with depth := s.depth + 1 }
  | .exit =>
    if s.depth = 0 then none
    else
      let d := s.depth - 1
      some { s with
        depth := d
        env := pruneEnv s.env d
        alloc := pruneAlloc s.alloc d }
  | .declare slot cap =>
    if s.env slot = none ∧ cap ≤ s.depth then
      some (s.setEnv slot ⟨cap, none⟩)
    else none
  | .alloc id k =>
    if s.alloc id = none ∧ k ≤ s.depth then
      some (s.setAlloc id k)
    else none
  | .store slot id =>
    match s.env slot, s.alloc id with
    | some b, some k =>
      if k ≤ b.cap then
        some (s.setEnv slot { b with val := some (id, k) })
      else none
    | _, _ => none
  | .escape id j =>
    match s.alloc id with
    | some k => if k ≤ j then some s else none
    | none => none

/-- Scope, capacity and liveness invariants:
    - every binding is declared at or below the current depth;
    - every stored value is a live allocation whose depth fits the binding cap;
    - every live allocation is at or below the current depth. -/
def WellFormed (s : State) : Prop :=
  (∀ slot b, s.env slot = some b → b.cap ≤ s.depth) ∧
  (∀ slot b id k, s.env slot = some b → b.val = some (id, k) →
    s.alloc id = some k ∧ k ≤ b.cap) ∧
  (∀ id k, s.alloc id = some k → k ≤ s.depth)

theorem initial_wellFormed : WellFormed initialState := by
  refine ⟨?_, ?_, ?_⟩ <;> simp [initialState]

theorem step_preserves_wellFormed {s s' : State} {a : Action}
    (wf : WellFormed s) (accepted : step s a = some s') : WellFormed s' := by
  obtain ⟨hcap, hval, halloc⟩ := wf
  cases a with
  | enter =>
    simp only [step] at accepted
    cases accepted
    exact ⟨fun slot b hb => Nat.le_trans (hcap slot b hb) (Nat.le_succ _),
      fun slot b id k hb hv => hval slot b id k hb hv,
      fun id k ha => Nat.le_trans (halloc id k ha) (Nat.le_succ _)⟩
  | exit =>
    by_cases hzero : s.depth = 0
    · simp [step, hzero] at accepted
    · simp [step, hzero] at accepted
      cases accepted
      refine ⟨?_, ?_, ?_⟩
      · intro slot b hb
        obtain ⟨_, hbcap⟩ := pruneEnv_some hb
        exact hbcap
      · intro slot b id k hb hv
        obtain ⟨oldEnv, hbcap⟩ := pruneEnv_some hb
        obtain ⟨alloc, valcap⟩ := hval slot b id k oldEnv hv
        refine ⟨?_, valcap⟩
        have keep : k ≤ s.depth - 1 := by omega
        show (pruneAlloc s.alloc (s.depth - 1)) id = some k
        unfold pruneAlloc
        rw [alloc]
        simp [keep]
      · intro id k ha
        exact (pruneAlloc_some ha).2
  | declare slot cap =>
    simp only [step] at accepted
    split at accepted
    · rename_i guard
      obtain ⟨empty, fits⟩ := guard
      cases accepted
      refine ⟨?_, ?_, ?_⟩
      · intro x b hb
        by_cases xs : x = slot
        · subst xs
          simp at hb
          cases hb
          exact fits
        · simp [State.setEnv, xs] at hb
          exact hcap x b hb
      · intro x b id k hb hv
        by_cases xs : x = slot
        · subst xs
          simp at hb
          cases hb
          simp at hv
        · simp [State.setEnv, xs] at hb hv
          exact hval x b id k hb hv
      · intro id k ha
        exact halloc id k ha
    · cases accepted
  | alloc id k =>
    simp only [step] at accepted
    split at accepted
    · rename_i guard
      obtain ⟨fresh, fits⟩ := guard
      cases accepted
      refine ⟨?_, ?_, ?_⟩
      · intro slot b hb
        exact hcap slot b hb
      · intro slot b id' k' hb hv
        obtain ⟨live, cap⟩ := hval slot b id' k' hb hv
        have id'_ne : id' ≠ id := by
          intro same
          subst same
          rw [fresh] at live
          cases live
        refine ⟨?_, cap⟩
        simp [State.setAlloc, id'_ne, live]
      · intro id' k' ha
        by_cases same : id' = id
        · subst same
          simp at ha
          cases ha
          exact fits
        · simp [State.setAlloc, same] at ha
          exact halloc id' k' ha
    · cases accepted
  | store slot id =>
    simp only [step] at accepted
    cases hb : s.env slot with
    | none => simp [hb] at accepted
    | some b =>
      cases ha : s.alloc id with
      | none => simp [hb, ha] at accepted
      | some k =>
        by_cases fit : k ≤ b.cap
        · simp [hb, ha, fit] at accepted
          cases accepted
          refine ⟨?_, ?_, ?_⟩
          · intro x b' hx
            by_cases xs : x = slot
            · subst xs
              simp at hx
              cases hx
              exact hcap x b hb
            · simp [State.setEnv, xs] at hx
              exact hcap x b' hx
          · intro x b' id' k' hx hv
            by_cases xs : x = slot
            · subst xs
              simp at hx
              cases hx
              simp only [Option.some.injEq, Prod.mk.injEq] at hv
              obtain ⟨rfl, rfl⟩ := hv
              exact ⟨ha, fit⟩
            · simp [State.setEnv, xs] at hx hv
              exact hval x b' id' k' hx hv
          · intro id' k' ha'
            exact halloc id' k' ha'
        · simp [hb, ha, fit] at accepted
  | escape id j =>
    simp only [step] at accepted
    cases ha : s.alloc id with
    | none => simp [ha] at accepted
    | some k =>
      by_cases fits : k ≤ j
      · simp [ha, fits] at accepted
        cases accepted
        exact ⟨hcap, hval, halloc⟩
      · simp [ha, fits] at accepted

/-- The store guard is exactly the escape rule: a value of depth k is accepted
    into a destination binding with capacity j only when k <= j. -/
theorem store_enforces_cap {s s' : State} {slot : Slot} {id : AllocId}
    (accepted : step s (.store slot id) = some s') :
    ∃ b k, s.env slot = some b ∧ s.alloc id = some k ∧ k ≤ b.cap := by
  simp only [step] at accepted
  cases hb : s.env slot with
  | none => simp [hb] at accepted
  | some b =>
    cases ha : s.alloc id with
    | none => simp [hb, ha] at accepted
    | some k =>
      by_cases fit : k ≤ b.cap
      · simp [hb, ha, fit] at accepted
        exact ⟨b, k, rfl, rfl, fit⟩
      · simp [hb, ha, fit] at accepted

/-- A return / escape check accepts allocation id at depth k into destination
    depth j only when k <= j. -/
theorem escape_rule {s s' : State} {id : AllocId} {j : Nat}
    (accepted : step s (.escape id j) = some s') :
    ∃ k, s.alloc id = some k ∧ k ≤ j := by
  simp only [step] at accepted
  cases ha : s.alloc id with
  | none => simp [ha] at accepted
  | some k =>
    by_cases fits : k ≤ j
    · simp [ha, fits] at accepted
      exact ⟨k, rfl, fits⟩
    · simp [ha, fits] at accepted

/-- After a region exit, every binding still in scope has a value whose
    allocation is still live and no deeper than the enclosing depth. This is
    the no-dangling-pointer theorem for region exit. -/
theorem no_dangling_after_exit {s s' : State}
    (wf : WellFormed s) (accepted : step s .exit = some s') :
    ∀ slot b id k, s'.env slot = some b → b.val = some (id, k) →
      s'.alloc id = some k ∧ k ≤ s'.depth := by
  have wf' := step_preserves_wellFormed wf accepted
  obtain ⟨hcap, hval, _⟩ := wf'
  intro slot b id k hb hv
  obtain ⟨live, cap⟩ := hval slot b id k hb hv
  exact ⟨live, Nat.le_trans cap (hcap slot b hb)⟩

def run (s : State) : List Action → Option State
  | [] => some s
  | a :: rest =>
    match step s a with
    | none => none
    | some s' => run s' rest

/-- Returning a depth-1 value to depth 0 is rejected (k = 1 > j = 0). -/
theorem deep_escape_rejected :
    run initialState [.enter, .alloc 7 1, .escape 7 0] = none := by
  simp [run, step, initialState, State.setAlloc]

/-- The same value is accepted at its own depth (k = 1 <= j = 1). -/
theorem equal_depth_escape_accepted :
    (run initialState [.enter, .alloc 7 1, .escape 7 1]).isSome = true := by
  simp [run, step, initialState, State.setAlloc]

/-- Storing a depth-1 allocation into a depth-0 binding is rejected by the
    ordered guard `k <= j`. -/
theorem deep_store_rejected :
    run initialState [.declare 1 0, .enter, .alloc 7 1, .store 1 7] = none := by
  simp [run, step, initialState, State.setAlloc, State.setEnv]

/-- A value allocated at depth 1 may be stored into a depth-1 binding inside
    the region, and the trace is accepted. -/
theorem same_depth_store_accepted :
    (run initialState [.enter, .declare 1 1, .alloc 7 1, .store 1 7]).isSome = true := by
  simp [run, step, initialState, State.setAlloc, State.setEnv]

/-- A deep binding is removed when its region exits. -/
theorem exit_drops_deep_binding :
    (match run initialState [.enter, .declare 1 1, .alloc 7 1, .store 1 7, .exit] with
     | some s' => s'.depth == 0 && s'.env 1 == none && s'.alloc 7 == none
     | none => false) = true := by
  decide

/-- A depth-0 binding survives a region exit and remains well formed. -/
theorem exit_keeps_shallow_binding :
    (run initialState [.declare 1 0, .enter, .exit]).isSome = true := by
  simp [run, step, initialState, State.setEnv, pruneEnv, pruneAlloc]

/- ## Resource close order at region exit (SPEC.md 5.3 and 7.5)

   A Cyclone-style LIFO stack of per-region open-resource lists. This is a
   self-contained additive model: it does not change `State`, `Action`, or
   `step` above. Each region frame lists its resources in open order
   (oldest first); the stack head is the innermost region. `exitRegion`
   pops only the innermost frame and appends its `closeSequence` (the
   reverse of its open list) to the closed trace, so nested regions close
   inner-before-outer and the exited frame's list is gone. -/

abbrev ResourceId := Nat

/-- The close sequence for one region: exact reverse of open order. -/
def closeSequence (opened : List ResourceId) : List ResourceId :=
  opened.reverse

theorem resource_closeSequence_reverse_open_order (a b c : ResourceId) :
    closeSequence [a, b, c] = [c, b, a] :=
  rfl

theorem resource_closeSequence_length (opened : List ResourceId) :
    (closeSequence opened).length = opened.length := by
  simp [closeSequence]

theorem resource_closeSequence_mem {r : ResourceId} {opened : List ResourceId} :
    r ∈ closeSequence opened ↔ r ∈ opened := by
  simp [closeSequence]

theorem resource_closeSequence_reverse_reverse (opened : List ResourceId) :
    (closeSequence opened).reverse = opened := by
  simp [closeSequence]

/-- Opening one more resource appends it at the end of the open list, so
    it is the first of that region to close. -/
theorem resource_last_opened_closes_first (opened : List ResourceId)
    (r : ResourceId) :
    closeSequence (opened ++ [r]) = r :: closeSequence opened := by
  simp [closeSequence, List.reverse_append]

structure ResourceState where
  stack : List (List ResourceId)
  closed : List ResourceId
  deriving DecidableEq, Repr

/-- The program/call region: one empty frame, nothing closed yet. -/
def initialResourceState : ResourceState := ⟨[[]], []⟩

/-- All currently open resources, flattened from the region stack. -/
def openResources (s : ResourceState) : List ResourceId :=
  s.stack.flatten

inductive ResourceAction where
  | enterRegion
  | openResource (r : ResourceId)
  | exitRegion
  deriving DecidableEq, Repr

def resourceStep (s : ResourceState) : ResourceAction → Option ResourceState
  | .enterRegion => some ⟨[] :: s.stack, s.closed⟩
  | .openResource r =>
    match s.stack with
    | [] => none
    | top :: rest => some ⟨(top ++ [r]) :: rest, s.closed⟩
  | .exitRegion =>
    match s.stack with
    | [] => none
    | top :: rest => some ⟨rest, s.closed ++ closeSequence top⟩

def runResources (s : ResourceState) : List ResourceAction → Option ResourceState
  | [] => some s
  | a :: rest =>
    match resourceStep s a with
    | none => none
    | some s' => runResources s' rest

/-- Opening appends to the innermost frame's open-order list. -/
theorem resource_open_appends {s s' : ResourceState} {top : List ResourceId} {rest : List (List ResourceId)}
    {r : ResourceId} (hstack : s.stack = top :: rest)
    (accepted : resourceStep s (.openResource r) = some s') :
    s'.stack = (top ++ [r]) :: rest ∧ s'.closed = s.closed := by
  cases hs : s.stack with
  | nil => simp [hs] at hstack
  | cons top' rest' =>
    have htop : top' :: rest' = top :: rest := hs.symm.trans hstack
    simp only [List.cons.injEq] at htop
    obtain ⟨rfl, rfl⟩ := htop
    simp only [resourceStep, hs] at accepted
    cases accepted
    exact ⟨rfl, rfl⟩

/-- Exit pops exactly the innermost frame and appends its reverse-open
    close sequence to the closed trace. No other frame is touched. -/
theorem resource_exit_closes_reverse_open_order {s s' : ResourceState}
    (accepted : resourceStep s .exitRegion = some s') :
    ∃ top rest, s.stack = top :: rest ∧ s'.stack = rest ∧
      s'.closed = s.closed ++ closeSequence top := by
  cases hs : s.stack with
  | nil => simp [resourceStep, hs] at accepted
  | cons top rest =>
      refine ⟨top, rest, rfl, ?_, ?_⟩ <;>
        · simp only [resourceStep, hs] at accepted
          cases accepted
          rfl

/-- Exit empties the exited region: its frame is removed from the stack,
    so its resources are no longer open resources. -/
theorem resource_exit_empties_innermost_region {s s' : ResourceState}
    {top : List ResourceId} {rest : List (List ResourceId)} {r : ResourceId}
    (hstack : s.stack = top :: rest)
    (accepted : resourceStep s .exitRegion = some s') :
    s'.stack = rest ∧ openResources s' = rest.flatten ∧
      (r ∈ top → r ∉ rest.flatten → r ∉ openResources s') := by
  obtain ⟨top', rest', htop, hstack', hclosed⟩ :=
    resource_exit_closes_reverse_open_order accepted
  rw [hstack] at htop
  simp only [List.cons.injEq] at htop
  obtain ⟨rfl, rfl⟩ := htop
  refine ⟨hstack', ?_, ?_⟩
  · simp [openResources, hstack']
  · intro _ hnot
    simp [openResources, hstack', hnot]

/-- The resource opened last in a region is the first closed at its exit. -/
theorem resource_opened_last_closed_first {s s' s'' : ResourceState}
    {top : List ResourceId} {rest : List (List ResourceId)} {r : ResourceId}
    (hstack : s.stack = top :: rest)
    (opened : resourceStep s (.openResource r) = some s')
    (exited : resourceStep s' .exitRegion = some s'') :
    s''.closed = s.closed ++ (r :: closeSequence top) ∧
      s''.stack = rest := by
  obtain ⟨hopenStack, hopenClosed⟩ := resource_open_appends hstack opened
  obtain ⟨top', rest', htop, hexitStack, hexitClosed⟩ :=
    resource_exit_closes_reverse_open_order exited
  rw [hopenStack] at htop
  simp only [List.cons.injEq] at htop
  obtain ⟨rfl, rfl⟩ := htop
  refine ⟨?_, hexitStack⟩
  rw [hexitClosed, hopenClosed, resource_last_opened_closes_first]

/-- Nested regions close inner-before-outer: the first exit appends the
    whole reversed inner list, and only the second exit appends the
    outer list afterwards. -/
theorem nested_resources_close_inner_before_outer {s s₁ s₂ : ResourceState}
    {inner outer : List ResourceId} {rest : List (List ResourceId)}
    (hstack : s.stack = inner :: outer :: rest)
    (first : resourceStep s .exitRegion = some s₁)
    (second : resourceStep s₁ .exitRegion = some s₂) :
    s₁.stack = outer :: rest ∧
      s₁.closed = s.closed ++ closeSequence inner ∧
      s₂.stack = rest ∧
      s₂.closed = s.closed ++ closeSequence inner ++ closeSequence outer := by
  obtain ⟨inner', rest₁, h1, hs₁, hc₁⟩ :=
    resource_exit_closes_reverse_open_order first
  rw [hstack] at h1
  simp only [List.cons.injEq] at h1
  obtain ⟨rfl, rfl⟩ := h1
  obtain ⟨outer', rest₂, h2, hs₂, hc₂⟩ :=
    resource_exit_closes_reverse_open_order second
  rw [hs₁] at h2
  simp only [List.cons.injEq] at h2
  obtain ⟨rfl, rfl⟩ := h2
  refine ⟨hs₁, hc₁, hs₂, ?_⟩
  rw [hc₂, hc₁]

/-- One region opened 1, 2, 3 closes in exact reverse order 3, 2, 1. -/
theorem resource_single_region_close_trace :
    runResources initialResourceState
        [.enterRegion, .openResource 1, .openResource 2, .openResource 3,
          .exitRegion]
      = some ⟨[[]], [3, 2, 1]⟩ := by
  decide

/-- The inner region's resources close (in reverse) while the outer
    resource 10 is still open. -/
theorem resource_nested_inner_closes_first_trace :
    runResources initialResourceState
        [.openResource 10, .enterRegion, .openResource 20, .openResource 21,
          .exitRegion]
      = some ⟨[[10]], [21, 20]⟩ := by
  decide

/-- Full nested trace: inner 21, 20 close before outer 11, 10, and every
    frame — hence every open resource — is gone at the end. -/
theorem resource_nested_full_close_trace :
    runResources initialResourceState
        [.openResource 10, .enterRegion, .openResource 20, .openResource 21,
          .exitRegion, .openResource 11, .exitRegion]
      = some ⟨[], [21, 20, 11, 10]⟩ := by
  decide

/- ## Depth joins at control-flow merges (SPEC.md 5.4)

   Depths join with `max` at `if`/`else`, `match`, and loop back edges.
   Two readings of the same `max`, both needed by the checker:

   - joined destination: a value of depth `k` fits a destination whose
     depth is the join `max d₁ d₂` iff `k ≤ max d₁ d₂`, i.e. iff it fits
     at least one branch depth; if `k > max d₁ d₂` it is rejected at
     both branch depths `d₁` and `d₂`;
   - joined value: a value whose depth is the join `max k₁ k₂` (deep on
     one branch only) fits destination `j` iff both branch depths fit,
     so one deep branch is enough to reject it at the merge. -/

def joinDepth (d₁ d₂ : Nat) : Nat := max d₁ d₂

theorem le_joinDepth_left (d₁ d₂ : Nat) : d₁ ≤ joinDepth d₁ d₂ := by
  unfold joinDepth
  exact Nat.le_max_left d₁ d₂

theorem le_joinDepth_right (d₁ d₂ : Nat) : d₂ ≤ joinDepth d₁ d₂ := by
  unfold joinDepth
  exact Nat.le_max_right d₁ d₂

theorem joinDepth_comm (d₁ d₂ : Nat) :
    joinDepth d₁ d₂ = joinDepth d₂ d₁ := by
  simp [joinDepth, Nat.max_comm]

theorem joinDepth_assoc (d₁ d₂ d₃ : Nat) :
    joinDepth (joinDepth d₁ d₂) d₃ = joinDepth d₁ (joinDepth d₂ d₃) := by
  simp [joinDepth, Nat.max_assoc]

theorem joinDepth_idempotent (d : Nat) : joinDepth d d = d := by
  simp [joinDepth]

/-- A loop back-edge join is stable: joining the loop-head depth again
    with the already-joined depth changes nothing. -/
theorem joinDepth_loop_stable (d e : Nat) :
    joinDepth d (joinDepth d e) = joinDepth d e := by
  unfold joinDepth
  omega

/-- Joined value fits iff both branch values fit the destination. -/
theorem joinDepth_le_iff {d₁ d₂ j : Nat} :
    joinDepth d₁ d₂ ≤ j ↔ d₁ ≤ j ∧ d₂ ≤ j := by
  unfold joinDepth
  omega

/-- Value fits a joined destination iff it fits at least one branch depth. -/
theorem le_joinDepth_iff {k d₁ d₂ : Nat} :
    k ≤ joinDepth d₁ d₂ ↔ k ≤ d₁ ∨ k ≤ d₂ := by
  unfold joinDepth
  omega

/-- Deeper than the join means rejected at every branch depth. -/
theorem joined_dest_rejects_both {k d₁ d₂ : Nat}
    (h : joinDepth d₁ d₂ < k) : ¬ k ≤ d₁ ∧ ¬ k ≤ d₂ := by
  unfold joinDepth at h
  omega

/-- A value that fits either branch depth fits the joined destination. -/
theorem branch_value_fits_joined_dest_left {k d₁ d₂ : Nat}
    (h : k ≤ d₁) : k ≤ joinDepth d₁ d₂ :=
  Nat.le_trans h (le_joinDepth_left d₁ d₂)

theorem branch_value_fits_joined_dest_right {k d₁ d₂ : Nat}
    (h : k ≤ d₂) : k ≤ joinDepth d₁ d₂ :=
  Nat.le_trans h (le_joinDepth_right d₁ d₂)

/-- The joined value depth fits `j` iff both branch depths do; hence a
    value deep on one branch only is rejected at the merge. -/
theorem joined_value_fits_iff {k₁ k₂ j : Nat} :
    joinDepth k₁ k₂ ≤ j ↔ k₁ ≤ j ∧ k₂ ≤ j :=
  joinDepth_le_iff

theorem joined_deep_one_branch_rejected {k₁ k₂ j : Nat}
    (hdeep : j < k₁) : ¬ joinDepth k₁ k₂ ≤ j := by
  intro hfit
  have := (joinDepth_le_iff.mp hfit).1
  omega

theorem joined_shallow_both_accepted {k₁ k₂ j : Nat}
    (h₁ : k₁ ≤ j) (h₂ : k₂ ≤ j) : joinDepth k₁ k₂ ≤ j :=
  joinDepth_le_iff.mpr ⟨h₁, h₂⟩

/-- Connection to the existing `escape` guard: escaping allocation `id`
    to the joined destination depth `max d₁ d₂` is accepted iff its
    depth fits the join. -/
theorem escape_at_joined_depth_iff {s : State} {id : AllocId}
    {d₁ d₂ k : Nat} (ha : s.alloc id = some k) :
    (∃ s', step s (.escape id (joinDepth d₁ d₂)) = some s') ↔
      k ≤ joinDepth d₁ d₂ := by
  constructor
  · rintro ⟨s', hs'⟩
    obtain ⟨k', hk', hfit⟩ := escape_rule hs'
    rw [ha] at hk'
    cases hk'
    exact hfit
  · intro hk
    exact ⟨s, by simp [step, ha, hk]⟩

/-- Connection to the existing `store` guard: storing into a binding
    whose capacity is the joined depth `max d₁ d₂` is accepted iff the
    value depth fits the join. -/
theorem store_at_joined_cap_iff {s : State} {slot : Slot} {id : AllocId}
    {d₁ d₂ k : Nat} {b : Binding}
    (hb : s.env slot = some b) (hcap : b.cap = joinDepth d₁ d₂)
    (ha : s.alloc id = some k) :
    (∃ s', step s (.store slot id) = some s') ↔ k ≤ joinDepth d₁ d₂ := by
  constructor
  · rintro ⟨s', hs'⟩
    obtain ⟨b', k', hb', ha', hfit⟩ := store_enforces_cap hs'
    rw [hb] at hb'
    cases hb'
    rw [ha] at ha'
    cases ha'
    rwa [hcap] at hfit
  · intro hk
    have hkcap : k ≤ b.cap := by rwa [hcap]
    exact ⟨s.setEnv slot { b with val := some (id, k) },
      by simp [step, hb, ha, hkcap]⟩

/-- Deep on one branch only (`max 1 0 = 1`), escaping to depth 0 at the
    merge is rejected by the existing escape guard. -/
theorem joined_deep_one_branch_escape_rejected :
    run initialState [.enter, .alloc 7 (joinDepth 1 0), .escape 7 0] = none := by
  simp [run, step, initialState, State.setAlloc, joinDepth]

/-- Shallow on both branches (`max 0 0 = 0`), escaping to depth 0 at the
    merge is accepted. -/
theorem joined_shallow_both_escape_accepted :
    (run initialState [.alloc 7 (joinDepth 0 0), .escape 7 0]).isSome = true := by
  simp [run, step, initialState, State.setAlloc, joinDepth]

/-- A depth-1 value fits a destination whose depth is the join of the
    branch depths 0 and 1, so the existing store guard accepts it. -/
theorem joined_dest_store_accepted :
    (run initialState
      [.enter, .declare 1 (joinDepth 0 1), .alloc 7 1, .store 1 7]).isSome
      = true := by
  simp [run, step, initialState, State.setAlloc, State.setEnv, joinDepth]

/-- A depth-2 value exceeds the join of branch depths 0 and 1, so the
    existing store guard rejects it into the joined-capacity binding. -/
theorem joined_dest_deep_store_rejected :
    run initialState
      [.enter, .enter, .declare 1 (joinDepth 0 1), .alloc 7 2, .store 1 7]
      = none := by
  simp [run, step, initialState, State.setAlloc, State.setEnv, joinDepth]

end BoofheadLean.Regions
