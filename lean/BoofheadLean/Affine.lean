/- Boofhead affine ownership model.

   Boofhead has affine values (Vec, Buf, Map, Task, and aggregates containing
   them). Moving a value leaves the source binding moved; using a moved or
   released binding is E0410. A consuming release (vec.release, buf.release,
   map.release) frees the storage once and leaves the binding released.

   This file models one heap of binding slots. A token is the identity of one
   affine allocation. `step` is the reference checker for one ownership edge.
   It rejects any use, release or move from a slot that is not `owned`, and a
   move requires the destination slot to be empty. -/
namespace BoofheadLean.Affine

set_option linter.unusedSimpArgs false

abbrev Slot := Nat
abbrev Token := Nat

inductive SlotState where
  | empty
  | owned (tok : Token)
  | moved (tok : Token)
  | released (tok : Token)
  deriving DecidableEq, Repr

/-- The token identity of a slot, if the slot names one. -/
def SlotState.token? : SlotState → Option Token
  | .empty => none
  | .owned t | .moved t | .released t => some t

structure Heap where
  cell : Slot → SlotState
  issued : List Token

def emptyHeap : Heap := ⟨fun _ => .empty, []⟩

def Heap.setCell (h : Heap) (s : Slot) (st : SlotState) : Heap :=
  { h with cell := fun x => if x = s then st else h.cell x }

@[simp] theorem Heap.setCell_same (h : Heap) (s : Slot) (st : SlotState) :
    (h.setCell s st).cell s = st := by
  simp [Heap.setCell]

@[simp] theorem Heap.setCell_ne (h : Heap) (s : Slot) (st : SlotState) {x : Slot}
    (ne : x ≠ s) : (h.setCell s st).cell x = h.cell x := by
  simp [Heap.setCell, ne]

inductive Action where
  | bind (slot : Slot) (tok : Token)
  | move (src dst : Slot)
  | use (slot : Slot)
  | release (slot : Slot)
  deriving DecidableEq, Repr

/-- The reference transition system for one statement's affine actions.
    Every failed guard rejects the edge (`none`). -/
def step (h : Heap) : Action → Option Heap
  | .bind slot tok =>
    if h.cell slot = .empty ∧ tok ∉ h.issued then
      some { h with
        cell := fun x => if x = slot then .owned tok else h.cell x
        issued := tok :: h.issued }
    else none
  | .move src dst =>
    match h.cell src, h.cell dst with
    | .owned tok, .empty =>
      some ((h.setCell src (.moved tok)).setCell dst (.owned tok))
    | _, _ => none
  | .use slot =>
    match h.cell slot with
    | .owned _ => some h
    | _ => none
  | .release slot =>
    match h.cell slot with
    | .owned tok => some (h.setCell slot (.released tok))
    | _ => none

/-- Every token recorded in a slot was issued by a fresh allocation. -/
def TokensIssued (h : Heap) : Prop :=
  ∀ s tok, (h.cell s).token? = some tok → tok ∈ h.issued

/-- At most one slot owns any allocation token. -/
def UniqueOwner (h : Heap) : Prop :=
  ∀ a b tok, h.cell a = .owned tok → h.cell b = .owned tok → a = b

def WellFormed (h : Heap) : Prop := TokensIssued h ∧ UniqueOwner h

theorem step_preserves_wellFormed {h h' : Heap} {a : Action}
    (wf : WellFormed h) (accepted : step h a = some h') : WellFormed h' := by
  obtain ⟨issued, unique⟩ := wf
  cases a with
  | bind slot tok =>
    simp only [step] at accepted
    split at accepted
    · rename_i guard
      obtain ⟨empty, fresh⟩ := guard
      cases accepted
      constructor
      · intro s t ht
        by_cases hs : s = slot
        · subst hs
          simp at ht
          cases ht
          simp [fresh]
        · simp [Heap.setCell, hs] at ht
          exact List.mem_cons_of_mem _ (issued s t ht)
      · intro x y t cx cy
        by_cases xs : x = slot
        · by_cases ys : y = slot
          · exact xs.trans ys.symm
          · subst xs
            simp at cx
            cases cx
            simp [Heap.setCell, ys] at cy
            have hy : (h.cell y).token? = some tok := by rw [cy]; rfl
            exact False.elim (fresh (issued y tok hy))
        · by_cases ys : y = slot
          · subst ys
            simp at cy
            cases cy
            simp [Heap.setCell, xs] at cx
            have hx : (h.cell x).token? = some tok := by rw [cx]; rfl
            exact False.elim (fresh (issued x tok hx))
          · simp [Heap.setCell, xs, ys] at cx cy
            exact unique x y t cx cy
    · cases accepted
  | move src dst =>
    simp only [step] at accepted
    cases hs : h.cell src with
    | empty => simp [hs] at accepted
    | moved t => simp [hs] at accepted
    | released t => simp [hs] at accepted
    | owned tok =>
      cases hd : h.cell dst with
      | empty =>
        simp [hs, hd] at accepted
        cases accepted
        have src_ne_dst : src ≠ dst := by
          intro same
          cases same
          rw [hs] at hd
          cases hd
        have tok_mem : tok ∈ h.issued := issued src tok (by rw [hs]; rfl)
        constructor
        · intro s t ht
          by_cases ss : s = src
          · subst ss
            by_cases sd : s = dst
            · exact False.elim (src_ne_dst sd)
            · simp [Heap.setCell, sd] at ht
              cases ht
              exact tok_mem
          · by_cases sd : s = dst
            · subst sd
              simp [Heap.setCell, ss] at ht
              cases ht
              exact tok_mem
            · simp [Heap.setCell, ss, sd] at ht
              exact issued s t ht
        · intro x y t cx cy
          by_cases xd : x = dst
          · rw [xd] at cx
            simp [Heap.setCell, src_ne_dst] at cx
            -- cx : tok = t
            have ht : t = tok := cx.symm
            subst t
            by_cases yd : y = dst
            · exact xd.trans yd.symm
            · exfalso
              by_cases ys : y = src
              · rw [ys] at cy
                simp [Heap.setCell, xd, src_ne_dst] at cy
              · simp [Heap.setCell, ys, yd, src_ne_dst] at cy
                have hys : y = src := unique y src tok cy hs
                exact ys hys
          · by_cases yd : y = dst
            · rw [yd] at cy
              simp [Heap.setCell, src_ne_dst] at cy
              have ht : t = tok := cy.symm
              subst t
              exfalso
              by_cases xs : x = src
              · rw [xs] at cx
                simp [Heap.setCell, xd, src_ne_dst] at cx
              · simp [Heap.setCell, xs, xd, src_ne_dst] at cx
                have hxs : x = src := unique x src tok cx hs
                exact xs hxs
            · by_cases xs : x = src
              · rw [xs] at cx
                simp [Heap.setCell, xd, src_ne_dst] at cx
              · by_cases ysrc : y = src
                · rw [ysrc] at cy
                  simp [Heap.setCell, yd, src_ne_dst] at cy
                · simp [Heap.setCell, xs, xd, src_ne_dst] at cx
                  simp [Heap.setCell, ysrc, yd, src_ne_dst] at cy
                  exact unique x y t cx cy
      | moved t => simp [hs, hd] at accepted
      | released t => simp [hs, hd] at accepted
      | owned t => simp [hs, hd] at accepted
  | use slot =>
    simp only [step] at accepted
    cases hc : h.cell slot <;> simp [hc] at accepted
    rename_i tok
    cases accepted
    exact ⟨issued, unique⟩
  | release slot =>
    simp only [step] at accepted
    cases hc : h.cell slot with
    | empty => simp [hc] at accepted
    | moved t => simp [hc] at accepted
    | released t => simp [hc] at accepted
    | owned tok =>
      simp [hc] at accepted
      cases accepted
      have tok_mem : tok ∈ h.issued := issued slot tok (by rw [hc]; rfl)
      constructor
      · intro s t ht
        by_cases same : s = slot
        · subst same
          simp at ht
          cases ht
          exact tok_mem
        · simp [Heap.setCell, same] at ht
          exact issued s t ht
      · intro x y t cx cy
        by_cases xs : x = slot
        · subst xs
          simp at cx
        · by_cases ys : y = slot
          · subst ys
            simp at cy
          · simp [Heap.setCell, xs, ys] at cx cy
            exact unique x y t cx cy

public theorem use_requires_owned {h h' : Heap} {s : Slot}
    (accepted : step h (.use s) = some h') :
    ∃ tok, h.cell s = .owned tok ∧ h' = h := by
  simp only [step] at accepted
  cases hc : h.cell s <;> simp [hc] at accepted
  rename_i tok
  exact ⟨tok, rfl, accepted.symm⟩

public theorem release_requires_owned {h h' : Heap} {s : Slot}
    (accepted : step h (.release s) = some h') :
    ∃ tok, h.cell s = .owned tok ∧ h' = h.setCell s (.released tok) := by
  simp only [step] at accepted
  cases hc : h.cell s <;> simp [hc] at accepted
  rename_i tok
  exact ⟨tok, rfl, accepted.symm⟩

public theorem move_requires_owned_empty {h h' : Heap} {src dst : Slot}
    (accepted : step h (.move src dst) = some h') :
    ∃ tok, h.cell src = .owned tok ∧ h.cell dst = .empty ∧
      h' = (h.setCell src (.moved tok)).setCell dst (.owned tok) := by
  simp only [step] at accepted
  cases hs : h.cell src <;> cases hd : h.cell dst <;> simp [hs, hd] at accepted
  rename_i tok
  exact ⟨tok, rfl, rfl, accepted.symm⟩

/-- Any slot that holds a moved token rejects every use, release and move:
    a use-after-move is never accepted. -/
theorem moved_slot_rejects {h : Heap} {src dst : Slot} {tok : Token}
    (hmoved : h.cell src = .moved tok) :
    step h (.use src) = none ∧ step h (.release src) = none ∧
    step h (.move src dst) = none := by
  simp [step, hmoved]

/-- A released binding rejects use, second release and move. -/
theorem released_slot_rejects {h : Heap} {src dst : Slot} {tok : Token}
    (hrel : h.cell src = .released tok) :
    step h (.use src) = none ∧ step h (.release src) = none ∧
    step h (.move src dst) = none := by
  simp [step, hrel]

def run (h : Heap) : List Action → Option Heap
  | [] => some h
  | a :: rest =>
    match step h a with
    | none => none
    | some h' => run h' rest

/-- A moved binding's use-after-move trace is rejected by the checker. -/
theorem use_after_move_rejected (tok : Token) :
    run emptyHeap [.bind 1 tok, .move 1 2, .use 1] = none := by
  simp [run, step, emptyHeap, Heap.setCell]

theorem use_after_move_old_slot_rejected (tok : Token) :
    run emptyHeap [.bind 1 tok, .move 1 2, .use 1] = none :=
  use_after_move_rejected tok

/-- A move transfers the token: source becomes moved and destination owned. -/
theorem move_transfers_owner {h h' : Heap} {src dst : Slot}
    (accepted : step h (.move src dst) = some h') :
    ∃ tok, h'.cell src = .moved tok ∧ h'.cell dst = .owned tok := by
  obtain ⟨tok, hs, hd, rfl⟩ := move_requires_owned_empty accepted
  have src_ne_dst : src ≠ dst := by
    intro same
    cases same
    rw [hs] at hd
    cases hd
  refine ⟨tok, ?_, ?_⟩
  · simp [Heap.setCell, src_ne_dst]
  · simp [Heap.setCell]

/-- The destination of a move accepts a use of the same token. -/
theorem moved_owner_usable {h : Heap} {dst : Slot} {tok : Token}
    (owned : h.cell dst = .owned tok) : step h (.use dst) = some h := by
  simp [step, owned]

/-- Consuming release is accepted once; a second release is rejected. -/
theorem double_release_rejected (tok : Token) :
    run emptyHeap [.bind 1 tok, .release 1, .release 1] = none := by
  simp [run, step, emptyHeap, Heap.setCell]

/-- Use after consuming release is rejected. -/
theorem use_after_release_rejected (tok : Token) :
    run emptyHeap [.bind 1 tok, .release 1, .use 1] = none := by
  simp [run, step, emptyHeap, Heap.setCell]

/-- A released slot still cannot be moved from or into. -/
theorem move_after_release_rejected (tok dst : Token) :
    run emptyHeap [.bind 1 tok, .release 1, .move 1 dst] = none := by
  simp [run, step, emptyHeap, Heap.setCell]

/-- Doubly moving the same source is rejected. -/
theorem moved_twice_rejected (tok : Token) :
    run emptyHeap [.bind 1 tok, .move 1 2, .move 1 3] = none := by
  simp [run, step, emptyHeap, Heap.setCell]

/-- Moving into an occupied destination is rejected. -/
theorem move_into_occupied_rejected (tok : Token) :
    run emptyHeap [.bind 1 tok, .bind 2 tok, .move 1 2] = none := by
  simp [run, step, emptyHeap, Heap.setCell]

/-- Binding the same token twice is rejected by the freshness guard. -/
theorem duplicate_token_bind_rejected (tok : Token) :
    run emptyHeap [.bind 1 tok, .bind 2 tok] = none := by
  simp [run, step, emptyHeap, Heap.setCell]

/-- A slot never accepts a use/release unless it is currently owned. -/
theorem accepted_use_owned {h h' : Heap} {s : Slot}
    (accepted : step h (.use s) = some h') : ∃ tok, h.cell s = .owned tok := by
  obtain ⟨tok, hc, _⟩ := use_requires_owned accepted
  exact ⟨tok, hc⟩

/- ## Control-flow join

   Branch-end heaps merge slot-wise at a control-flow junction, as in the
   symbolic-environment joins of Aeneas/Oxide. The slot lattice is flat:

   * identical states join to themselves;
   * `owned t` survives only when both branches own the same token `t` at the
     slot — ownership after the merge must hold on every reaching path;
   * `empty` survives only when both branches are empty — otherwise a
     post-join `bind` or move into the slot could clobber a value the other
     branch still owns;
   * every other disagreement (owned vs moved/released/empty, two different
     tokens, moved vs released, …) joins to `moved _`, a dead state that
     rejects use, release and move-out just like a moved binding.

   The token kept in a dead `moved` is `min t u` of the branch tokens (the one
   present token when the other side is empty). It carries no ownership; it
   only records provenance for `TokensIssued`, and `min` makes the choice
   symmetric. Slots stay binding-granular, matching SPEC 5.2: Boofhead has
   no partial moves, so there are no per-field slots to join. -/

/-- Slot-wise join of two branch-end states at a control-flow merge. -/
def joinSlot (a b : SlotState) : SlotState :=
  if a = b then a
  else
    match a.token?, b.token? with
    | some t, some u => .moved (min t u)
    | some t, none => .moved t
    | none, some u => .moved u
    | none, none => .empty

/-- Join two branch-end heaps slot-wise. `issued` is the append (union) of the
    branch issued lists, so a post-join `bind` must be fresh with respect to
    both branches; membership is order-insensitive (`join_issued_mem`), so
    commutativity and idempotence below are stated for cells, which is all
    `step`'s guards inspect. -/
def Heap.join (h1 h2 : Heap) : Heap :=
  ⟨fun s => joinSlot (h1.cell s) (h2.cell s), h1.issued ++ h2.issued⟩

/-- Bad trace: the left branch moves slot 1 away; a use of slot 1 after the
    merge is rejected. -/
theorem move_in_left_branch_use_after_join_rejected (tok : Token) {h1 h2 : Heap}
    (hleft : run emptyHeap [.bind 1 tok, .move 1 2] = some h1)
    (hright : run emptyHeap [.bind 1 tok] = some h2) :
    step (h1.join h2) (.use 1) = none := by
  simp [run, step, emptyHeap, Heap.setCell] at hleft hright
  cases hleft
  cases hright
  simp [Heap.join, joinSlot, SlotState.token?, step, Heap.setCell]

/-- Bad trace, mirrored: the right branch moves slot 1 away. -/
theorem move_in_right_branch_use_after_join_rejected (tok : Token) {h1 h2 : Heap}
    (hleft : run emptyHeap [.bind 1 tok] = some h1)
    (hright : run emptyHeap [.bind 1 tok, .move 1 2] = some h2) :
    step (h1.join h2) (.use 1) = none := by
  simp [run, step, emptyHeap, Heap.setCell] at hleft hright
  cases hleft
  cases hright
  simp [Heap.join, joinSlot, SlotState.token?, step, Heap.setCell]

/-- Bad trace: one branch releases slot 1 (consuming release); a use of the
    slot after the merge is rejected. -/
theorem release_in_one_branch_use_after_join_rejected (tok : Token) {h1 h2 : Heap}
    (hleft : run emptyHeap [.bind 1 tok, .release 1] = some h1)
    (hright : run emptyHeap [.bind 1 tok] = some h2) :
    step (h1.join h2) (.use 1) = none := by
  simp [run, step, emptyHeap, Heap.setCell] at hleft hright
  cases hleft
  cases hright
  simp [Heap.join, joinSlot, SlotState.token?, step, Heap.setCell]

/-- Good trace: slot 1 stays owned by the same token in both branches, so a
    use after the merge is accepted. -/
theorem use_in_both_branches_accepted_after_join (tok : Token) {h1 h2 : Heap}
    (hleft : run emptyHeap [.bind 1 tok, .use 1] = some h1)
    (hright : run emptyHeap [.bind 1 tok] = some h2) :
    step (h1.join h2) (.use 1) = some (h1.join h2) := by
  simp [run, step, emptyHeap, Heap.setCell] at hleft hright
  cases hleft
  cases hright
  simp [Heap.join, joinSlot, SlotState.token?, step, Heap.setCell]

theorem joinSlot_idempotent (a : SlotState) : joinSlot a a = a := by
  simp [joinSlot]

theorem joinSlot_comm (a b : SlotState) : joinSlot a b = joinSlot b a := by
  by_cases hab : a = b
  · subst hab
    rfl
  · unfold joinSlot
    rw [if_neg hab, if_neg (fun h => hab h.symm)]
    cases a <;> cases b <;> simp_all [SlotState.token?, Nat.min_comm]

theorem joinSlot_eq_owned_iff {a b : SlotState} {tok : Token} :
    joinSlot a b = .owned tok ↔ a = .owned tok ∧ b = .owned tok := by
  constructor
  · intro hj
    by_cases hab : a = b
    · subst hab
      simp [joinSlot] at hj
      exact ⟨hj, hj⟩
    · unfold joinSlot at hj
      rw [if_neg hab] at hj
      cases a <;> cases b <;> simp_all [SlotState.token?]
  · rintro ⟨rfl, rfl⟩
    simp [joinSlot]

theorem joinSlot_eq_empty_iff {a b : SlotState} :
    joinSlot a b = .empty ↔ a = .empty ∧ b = .empty := by
  constructor
  · intro hj
    by_cases hab : a = b
    · subst hab
      simp [joinSlot] at hj
      exact ⟨hj, hj⟩
    · unfold joinSlot at hj
      rw [if_neg hab] at hj
      cases a <;> cases b <;> simp_all [SlotState.token?]
  · rintro ⟨rfl, rfl⟩
    simp [joinSlot]

/-- The token recorded by a join is a token recorded by one of the branches,
    so token provenance is preserved by merging. -/
theorem joinSlot_token_mem {a b : SlotState} {tok : Token}
    (h : (joinSlot a b).token? = some tok) :
    a.token? = some tok ∨ b.token? = some tok := by
  have hmin : ∀ t u k : Token, min t u = k → t = k ∨ u = k := by
    intro t u k hk
    rcases Nat.le_total t u with hle | hle
    · rw [Nat.min_eq_left hle] at hk
      exact Or.inl hk
    · rw [Nat.min_eq_right hle] at hk
      exact Or.inr hk
  by_cases hab : a = b
  · subst hab
    exact Or.inl (by simpa [joinSlot] using h)
  · unfold joinSlot at h
    rw [if_neg hab] at h
    cases a <;> cases b <;> simp [SlotState.token?] at h ⊢ <;>
      first | exact h | exact hmin _ _ _ h

@[simp] theorem Heap.join_cell (h1 h2 : Heap) (s : Slot) :
    (h1.join h2).cell s = joinSlot (h1.cell s) (h2.cell s) := rfl

theorem join_cell_comm (h1 h2 : Heap) (s : Slot) :
    (h1.join h2).cell s = (h2.join h1).cell s := by
  simp [Heap.join_cell, joinSlot_comm]

theorem join_cell_idempotent (h : Heap) (s : Slot) :
    (h.join h).cell s = h.cell s := by
  simp [Heap.join_cell, joinSlot_idempotent]

theorem join_issued_mem {h1 h2 : Heap} {tok : Token} :
    tok ∈ (h1.join h2).issued ↔ tok ∈ h1.issued ∨ tok ∈ h2.issued :=
  List.mem_append

/-- The join of two well-formed branch-end heaps is well-formed, with no
    token-compatibility precondition. Ownership in the join requires ownership
    by the same token at the same slot in *both* branches
    (`joinSlot_eq_owned_iff`), so `h1`'s unique-owner fact alone applies; and
    every token the join records came from a branch (`joinSlot_token_mem`)
    whose issued list is included in the joined issued list. -/
theorem join_preserves_wellFormed {h1 h2 : Heap}
    (wf1 : WellFormed h1) (wf2 : WellFormed h2) : WellFormed (h1.join h2) := by
  obtain ⟨issued1, unique1⟩ := wf1
  obtain ⟨issued2, unique2⟩ := wf2
  constructor
  · intro s tok ht
    rw [Heap.join_cell] at ht
    rcases joinSlot_token_mem ht with h | h
    · exact List.mem_append_left _ (issued1 s tok h)
    · exact List.mem_append_right _ (issued2 s tok h)
  · intro x y tok cx cy
    rw [Heap.join_cell, joinSlot_eq_owned_iff] at cx cy
    exact unique1 x y tok cx.1 cy.1

theorem use_rejected_of_not_owned {h : Heap} {s : Slot}
    (hnot : ∀ tok, h.cell s ≠ .owned tok) : step h (.use s) = none := by
  cases hc : h.cell s with
  | empty => simp [step, hc]
  | moved _ => simp [step, hc]
  | released _ => simp [step, hc]
  | owned tok => exact absurd hc (hnot tok)

theorem release_rejected_of_not_owned {h : Heap} {s : Slot}
    (hnot : ∀ tok, h.cell s ≠ .owned tok) : step h (.release s) = none := by
  cases hc : h.cell s with
  | empty => simp [step, hc]
  | moved _ => simp [step, hc]
  | released _ => simp [step, hc]
  | owned tok => exact absurd hc (hnot tok)

theorem move_rejected_of_not_owned {h : Heap} {src dst : Slot}
    (hnot : ∀ tok, h.cell src ≠ .owned tok) : step h (.move src dst) = none := by
  cases hc : h.cell src with
  | owned tok => exact absurd hc (hnot tok)
  | empty => cases hd : h.cell dst <;> simp [step, hc, hd]
  | moved _ => cases hd : h.cell dst <;> simp [step, hc, hd]
  | released _ => cases hd : h.cell dst <;> simp [step, hc, hd]

/-- A slot the branches do not both own under one token rejects use, release
    and move-out after the join: the merged state is `moved`-like. -/
theorem join_rejects_unless_both_owned {h1 h2 : Heap} {s : Slot}
    (h : ∀ tok, ¬ (h1.cell s = .owned tok ∧ h2.cell s = .owned tok)) :
    step (h1.join h2) (.use s) = none ∧ step (h1.join h2) (.release s) = none ∧
    ∀ dst, step (h1.join h2) (.move s dst) = none := by
  have hnot : ∀ tok, (h1.join h2).cell s ≠ .owned tok := by
    intro tok ht
    rw [Heap.join_cell, joinSlot_eq_owned_iff] at ht
    exact h tok ht
  exact ⟨use_rejected_of_not_owned hnot, release_rejected_of_not_owned hnot,
    fun dst => move_rejected_of_not_owned hnot⟩

/-- Moved or released in either branch, the slot is dead after the join. -/
theorem join_dead_branch_rejects {h1 h2 : Heap} {s : Slot} {tok : Token}
    (hdead : h1.cell s = .moved tok ∨ h1.cell s = .released tok ∨
      h2.cell s = .moved tok ∨ h2.cell s = .released tok) :
    step (h1.join h2) (.use s) = none ∧ step (h1.join h2) (.release s) = none ∧
    ∀ dst, step (h1.join h2) (.move s dst) = none := by
  apply join_rejects_unless_both_owned
  intro t hboth
  rcases hdead with hd | hd | hd | hd
  · rw [hd] at hboth; cases hboth.1
  · rw [hd] at hboth; cases hboth.1
  · rw [hd] at hboth; cases hboth.2
  · rw [hd] at hboth; cases hboth.2

/-- Owned by the same token in both branches, the slot stays usable. -/
theorem join_owned_both_usable {h1 h2 : Heap} {s : Slot} {tok : Token}
    (h1o : h1.cell s = .owned tok) (h2o : h2.cell s = .owned tok) :
    step (h1.join h2) (.use s) = some (h1.join h2) := by
  have hc : (h1.join h2).cell s = .owned tok := by
    rw [Heap.join_cell, joinSlot_eq_owned_iff]
    exact ⟨h1o, h2o⟩
  simp only [step, hc]

/-- Owned by the same token in both branches, the slot can be released. -/
theorem join_owned_both_releasable {h1 h2 : Heap} {s : Slot} {tok : Token}
    (h1o : h1.cell s = .owned tok) (h2o : h2.cell s = .owned tok) :
    step (h1.join h2) (.release s) = some ((h1.join h2).setCell s (.released tok)) := by
  have hc : (h1.join h2).cell s = .owned tok := by
    rw [Heap.join_cell, joinSlot_eq_owned_iff]
    exact ⟨h1o, h2o⟩
  simp only [step, hc]

/-- The join does not over-reject a legitimate post-merge move: owned under
    one token (source) and empty (destination) in both branches still moves. -/
theorem join_move_accepted_of_both_owned_empty {h1 h2 : Heap} {src dst : Slot}
    {tok : Token}
    (hs1 : h1.cell src = .owned tok) (hs2 : h2.cell src = .owned tok)
    (hd1 : h1.cell dst = .empty) (hd2 : h2.cell dst = .empty) :
    step (h1.join h2) (.move src dst) =
      some (((h1.join h2).setCell src (.moved tok)).setCell dst (.owned tok)) := by
  have hs : (h1.join h2).cell src = .owned tok := by
    rw [Heap.join_cell, joinSlot_eq_owned_iff]
    exact ⟨hs1, hs2⟩
  have hd : (h1.join h2).cell dst = .empty := by
    rw [Heap.join_cell, joinSlot_eq_empty_iff]
    exact ⟨hd1, hd2⟩
  simp only [step, hs, hd]

end BoofheadLean.Affine
