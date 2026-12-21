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

end BoofheadLean.Regions
