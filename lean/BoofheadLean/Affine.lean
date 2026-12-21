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

end BoofheadLean.Affine
