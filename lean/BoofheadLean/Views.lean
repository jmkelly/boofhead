/- Boofhead statement-scoped views and exclusivity model.

   SPEC.md 5.5-5.6:
   - `mut T` gives exclusive access for the call;
   - `view T` and `[]T` give read-only access for one statement;
   - a view cannot be stored or returned;
   - a statement must not have two `mut` arguments rooted at the same binding
     (E0401);
   - a call must not combine a `mut` argument with a view of the same root
     (E0402).

   A `Summary` records which access kinds have been used on one root in the
   current statement. `Session.setActive` updates the summary for the root of
   one call argument; `beginStmt` and `endStmt` reset every summary so views
   expire at the statement boundary. -/
namespace BoofheadLean.Views

set_option linter.unusedSimpArgs false

abbrev Root := Nat

inductive Mode where
  | copyArg
  | viewArg
  | mutArg
  deriving DecidableEq, Repr

structure Summary where
  hasMut : Bool
  hasView : Bool
  hasCopy : Bool
  deriving DecidableEq, Repr

private theorem bool_false_of_not_true {b : Bool} (h : ¬ b = true) : b = false := by
  cases b <;> simp_all

def Summary.empty : Summary := ⟨false, false, false⟩

def Summary.add (s : Summary) : Mode → Option Summary
  | .copyArg => some ⟨s.hasMut, s.hasView, true⟩
  | .viewArg => if s.hasMut then none else some ⟨s.hasMut, true, s.hasCopy⟩
  | .mutArg =>
    if s.hasMut || s.hasView then none
    else some ⟨true, s.hasView, s.hasCopy⟩

def Summary.Exclusive (s : Summary) : Prop :=
  s.hasMut = true → s.hasView = false

theorem empty_summary_exclusive : Summary.empty.Exclusive := by
  intro h
  simp [Summary.empty] at h

private theorem add_copy_exclusive {s next : Summary}
    (accepted : s.add .copyArg = some next) {_invariant : s.Exclusive} : next.Exclusive := by
  simp only [Summary.add, Option.some.injEq] at accepted
  subst accepted
  simpa [Summary.Exclusive] using _invariant

private theorem add_view_exclusive {s : Summary} (_exclusive : s.Exclusive)
    {next : Summary} (accepted : s.add .viewArg = some next) : next.Exclusive := by
  by_cases hm : s.hasMut = true
  · simp [Summary.add, hm] at accepted
  · have hmf : s.hasMut = false := bool_false_of_not_true hm
    simp [Summary.add, hmf] at accepted
    cases accepted
    simp [Summary.Exclusive]

private theorem add_mut_exclusive {s : Summary} (_exclusive : s.Exclusive)
    {next : Summary} (accepted : s.add .mutArg = some next) : next.Exclusive := by
  by_cases conflict : (s.hasMut || s.hasView) = true
  · simp [Summary.add, conflict] at accepted
  · have cf : (s.hasMut || s.hasView) = false := bool_false_of_not_true conflict
    have parts : s.hasMut = false ∧ s.hasView = false := by
      simpa [Bool.or_eq_false_iff] using cf
    simp [Summary.add, conflict] at accepted
    cases accepted
    simp [Summary.Exclusive, parts.2]

private theorem add_mut_hasMut {s next : Summary}
    (h : s.add .mutArg = some next) : next.hasMut = true := by
  by_cases conflict : (s.hasMut || s.hasView) = true
  · simp [Summary.add, conflict] at h
  · simp [Summary.add, conflict] at h
    cases h
    rfl

private theorem add_view_hasView {s next : Summary}
    (h : s.add .viewArg = some next) : next.hasView = true := by
  by_cases hm : s.hasMut = true
  · simp [Summary.add, hm] at h
  · have hmf : s.hasMut = false := bool_false_of_not_true hm
    simp [Summary.add, hmf] at h
    cases h
    rfl

structure Session where
  stmtId : Nat
  active : Root → Summary

def emptySession : Session := ⟨0, fun _ => Summary.empty⟩

def Session.setActive (s : Session) (r : Root) (m : Summary) : Session :=
  { s with active := fun x => if x = r then m else s.active x }

@[simp] theorem Session.setActive_same (s : Session) (r : Root) (m : Summary) :
    (s.setActive r m).active r = m := by simp [Session.setActive]

@[simp] theorem Session.setActive_ne (s : Session) (r : Root) (m : Summary) {x : Root}
    (ne : x ≠ r) : (s.setActive r m).active x = s.active x := by
  simp [Session.setActive, ne]

def clearActive (s : Session) (next : Nat) : Session :=
  { s with stmtId := next, active := fun _ => Summary.empty }

inductive Action where
  | beginStmt
  | endStmt
  | arg (root : Root) (mode : Mode)
  | storeView (root : Root)
  | returnView (root : Root)
  deriving DecidableEq, Repr

def step (s : Session) : Action → Option Session
  | .beginStmt => some (clearActive s (s.stmtId + 1))
  | .endStmt => some (clearActive s (s.stmtId + 1))
  | .arg root mode =>
    match (s.active root).add mode with
    | none => none
    | some next => some (s.setActive root next)
  | .storeView _ => none
  | .returnView _ => none

def run (s : Session) : List Action → Option Session
  | [] => some s
  | a :: rest =>
    match step s a with
    | none => none
    | some s' => run s' rest

/-- Every root's summary in the current statement is exclusive. -/
def AllExclusive (s : Session) : Prop :=
  ∀ root, (s.active root).Exclusive

theorem empty_exclusive : AllExclusive emptySession := by
  intro root
  exact empty_summary_exclusive

theorem step_preserves_exclusive {s s' : Session} {a : Action}
    (inv : AllExclusive s) (accepted : step s a = some s') : AllExclusive s' := by
  cases a with
  | beginStmt =>
    simp only [step] at accepted
    cases accepted
    intro root
    exact empty_summary_exclusive
  | endStmt =>
    simp only [step] at accepted
    cases accepted
    intro root
    exact empty_summary_exclusive
  | arg root mode =>
    simp only [step] at accepted
    cases hs : (s.active root).add mode with
    | none => simp [hs] at accepted
    | some next =>
      simp [hs] at accepted
      cases accepted
      intro r
      by_cases same : r = root
      · subst same
        simp only [Session.setActive_same]
        cases mode with
        | copyArg => exact add_copy_exclusive hs (_invariant := inv r)
        | viewArg => exact add_view_exclusive (inv r) hs
        | mutArg => exact add_mut_exclusive (inv r) hs
      · simp [Session.setActive, same]
        exact inv r
  | storeView root =>
    simp [step] at accepted
  | returnView root =>
    simp [step] at accepted

/-- E0401: two `mut` arguments for one root are rejected. -/
theorem two_mut_same_root_rejected {s s' : Session} {r : Root}
    (accepted : step s (.arg r .mutArg) = some s') :
    step s' (.arg r .mutArg) = none := by
  simp only [step] at accepted
  cases hs : (s.active r).add .mutArg with
  | none => simp [hs] at accepted
  | some next =>
    simp [hs] at accepted
    cases accepted
    have hmut : next.hasMut = true := add_mut_hasMut hs
    simp [step, Session.setActive_same, Summary.add, hmut]

/-- E0402: a `mut` argument after a view of the same root is rejected. -/
theorem mut_after_view_rejected {s s' : Session} {r : Root}
    (accepted : step s (.arg r .viewArg) = some s') :
    step s' (.arg r .mutArg) = none := by
  simp only [step] at accepted
  cases hs : (s.active r).add .viewArg with
  | none => simp [hs] at accepted
  | some next =>
    simp [hs] at accepted
    cases accepted
    have hview : next.hasView = true := add_view_hasView hs
    simp [step, Session.setActive_same, Summary.add, hview]

/-- E0402 in the other order: a view after a `mut` argument of the same root
    is rejected. -/
theorem view_after_mut_rejected {s s' : Session} {r : Root}
    (accepted : step s (.arg r .mutArg) = some s') :
    step s' (.arg r .viewArg) = none := by
  simp only [step] at accepted
  cases hs : (s.active r).add .mutArg with
  | none => simp [hs] at accepted
  | some next =>
    simp [hs] at accepted
    cases accepted
    have hmut : next.hasMut = true := add_mut_hasMut hs
    simp [step, Session.setActive_same, Summary.add, hmut]

/-- Storing a view is rejected (a view lives only for one statement). -/
theorem store_view_rejected (s : Session) (r : Root) :
    step s (.storeView r) = none := by
  simp [step]

/-- Returning a view is rejected. -/
theorem return_view_rejected (s : Session) (r : Root) :
    step s (.returnView r) = none := by
  simp [step]

/-- Leaving a statement clears every active summary, so no view survives to
    the next statement. -/
theorem end_statement_drops_views {s s' : Session}
    (accepted : step s .endStmt = some s') :
    ∀ root, (s'.active root).hasView = false ∧ (s'.active root).hasMut = false := by
  simp only [step] at accepted
  cases accepted
  intro root
  simp [clearActive, Summary.empty]

/-- Two read-only views of the same root may coexist. -/
theorem two_views_same_root_accepted :
    (run emptySession [.beginStmt, .arg 1 .viewArg, .arg 1 .viewArg]).isSome = true := by
  simp [run, step, emptySession, clearActive, Session.setActive, Summary.add, Summary.empty]

/-- A mut argument on one root and a view on a disjoint root are accepted. -/
theorem disjoint_mut_and_view_accepted :
    (run emptySession [.beginStmt, .arg 1 .mutArg, .arg 2 .viewArg]).isSome = true := by
  simp [run, step, emptySession, clearActive, Session.setActive, Summary.add, Summary.empty]

/-- The concrete E0401 trace: two mut arguments of one root. -/
theorem alias_mut_trace_rejected :
    run emptySession [.beginStmt, .arg 1 .mutArg, .arg 1 .mutArg] = none := by
  simp [run, step, emptySession, clearActive, Session.setActive, Summary.add, Summary.empty]

/-- The concrete E0402 trace: mut plus view of one root. -/
theorem alias_mut_view_trace_rejected :
    run emptySession [.beginStmt, .arg 1 .mutArg, .arg 1 .viewArg] = none := by
  simp [run, step, emptySession, clearActive, Session.setActive, Summary.add, Summary.empty]

/-- A stored view trace is rejected. -/
theorem stored_view_trace_rejected :
    run emptySession [.beginStmt, .arg 1 .viewArg, .storeView 1] = none := by
  simp [run, step, emptySession, clearActive, Session.setActive, Summary.add, Summary.empty]

/- Nested places (SPEC 5.5-5.6 and 6.6).

A place is a root binding plus a path of field/index components: `v`,
`v.a`, `v[i]`, `v[i].name`. Field names and indices are encoded as `Nat`
identifiers; the model does not check path well-formedness, types or bounds,
only the access root. Place reduction discards the whole path at once, in
the Oxide-style pattern of repeatedly peeling projections until the leftmost
binding remains.

This pins SPEC 5.6 deliberately, not a finer PCG-style rule. SPEC 5.6 states
that the access root is the leftmost identifier and rejects, for one root,
two `mut` arguments (E0401) and a `mut` argument combined with a view
(E0402), even between syntactically disjoint fields such as `v.a` and
`v[i]`. A path-sensitive exclusivity rule that allowed disjoint-field
`mut`/`view` pairs would contradict that same-root wording. Copy reads are
different: SPEC 5.6 leaves copy-out reads unrestricted, and the root
`Summary.add` already accepts `copyArg` in every summary. -/

inductive PlaceComponent where
  | field (name : Nat)
  | index (idx : Nat)
  deriving DecidableEq, Repr

structure Place where
  root : Root
  path : List PlaceComponent
  deriving DecidableEq, Repr

/-- The access root of a place: its leftmost identifier (SPEC 5.6). -/
def Place.accessRoot (p : Place) : Root := p.root

/-- Append one field/index projection to a place. -/
def Place.extend (p : Place) (c : PlaceComponent) : Place :=
  ⟨p.root, p.path ++ [c]⟩

/-- Append a field projection, as in `v.name`. -/
def Place.fieldAccess (p : Place) (name : Nat) : Place :=
  p.extend (.field name)

/-- Append an index projection, as in `v[i]`. -/
def Place.indexAccess (p : Place) (idx : Nat) : Place :=
  p.extend (.index idx)

/-- Extending a place by one projection cannot change its access root. -/
theorem accessRoot_extend (p : Place) (c : PlaceComponent) :
    (p.extend c).accessRoot = p.accessRoot := rfl

/-- A field projection cannot change the access root. -/
theorem accessRoot_fieldAccess (p : Place) (name : Nat) :
    (p.fieldAccess name).accessRoot = p.accessRoot := rfl

/-- An index projection cannot change the access root. -/
theorem accessRoot_indexAccess (p : Place) (idx : Nat) :
    (p.indexAccess idx).accessRoot = p.accessRoot := rfl

/-- Reduction amount is irrelevant: appending any suffix path keeps the root. -/
theorem accessRoot_append_path (r : Root) (path more : List PlaceComponent) :
    (⟨r, path ++ more⟩ : Place).accessRoot = r := rfl

/-- Any two places of one root have the same access root, whatever their paths. -/
theorem accessRoot_eq_of_same_root {r : Root} (path more : List PlaceComponent) :
    (⟨r, path⟩ : Place).accessRoot = (⟨r, more⟩ : Place).accessRoot := rfl

inductive PlaceAction where
  | beginStmt
  | endStmt
  | arg (place : Place) (mode : Mode)
  | storeView (place : Place)
  | returnView (place : Place)
  deriving DecidableEq, Repr

/-- A nested-place action acts on the existing root model through the root
    of its place. This is the place-reduction step used by every theorem
    below: the path never reaches `Session` or `Summary`. -/
def PlaceAction.toAction : PlaceAction → Action
  | .beginStmt => .beginStmt
  | .endStmt => .endStmt
  | .arg place mode => .arg place.accessRoot mode
  | .storeView place => .storeView place.accessRoot
  | .returnView place => .returnView place.accessRoot

def placeStep (s : Session) (a : PlaceAction) : Option Session :=
  step s a.toAction

def placeRun (s : Session) : List PlaceAction → Option Session
  | [] => some s
  | a :: rest =>
    match placeStep s a with
    | none => none
    | some s' => placeRun s' rest

private theorem add_view_hasMut_false {s next : Summary}
    (h : s.add .viewArg = some next) : next.hasMut = false := by
  by_cases hm : s.hasMut = true
  · simp [Summary.add, hm] at h
  · have hmf : s.hasMut = false := bool_false_of_not_true hm
    simp [Summary.add, hmf] at h
    cases h
    simp

private theorem step_view_after_view_same_root_accepted {s s' : Session} {r : Root}
    (accepted : step s (.arg r .viewArg) = some s') :
    ∃ s'', step s' (.arg r .viewArg) = some s'' := by
  simp only [step] at accepted
  cases hs : (s.active r).add .viewArg with
  | none => simp [hs] at accepted
  | some next =>
    simp [hs] at accepted
    cases accepted
    have hmut : next.hasMut = false := add_view_hasMut_false hs
    refine ⟨(s.setActive r next).setActive r ⟨next.hasMut, true, next.hasCopy⟩, ?_⟩
    simp [step, Session.setActive_same, Summary.add, hmut]

private theorem step_view_after_mut_disjoint_root_accepted {s s' : Session} {r q : Root}
    (accepted : step s (.arg r .mutArg) = some s') (hne : q ≠ r)
    (hnoMut : (s.active q).hasMut = false) :
    ∃ s'', step s' (.arg q .viewArg) = some s'' := by
  simp only [step] at accepted
  cases hs : (s.active r).add .mutArg with
  | none => simp [hs] at accepted
  | some next =>
    simp [hs] at accepted
    cases accepted
    have hqact : (s.setActive r next).active q = s.active q :=
      Session.setActive_ne s r next hne
    have hqadd : ((s.setActive r next).active q).add .viewArg =
        some ⟨(s.active q).hasMut, true, (s.active q).hasCopy⟩ := by
      rw [hqact]
      simp [Summary.add, hnoMut]
    refine ⟨(s.setActive r next).setActive q
      ⟨(s.active q).hasMut, true, (s.active q).hasCopy⟩, ?_⟩
    simp [step, hqadd]

/-- E0402 for nested places: a `mut` place after a view place of the same
    root is rejected, for any paths. -/
theorem nested_mut_after_view_same_root_rejected {s s' : Session} {p q : Place}
    (same : q.accessRoot = p.accessRoot)
    (accepted : placeStep s (.arg p .viewArg) = some s') :
    placeStep s' (.arg q .mutArg) = none := by
  have hacc : step s (.arg p.accessRoot .viewArg) = some s' := accepted
  have hrej := mut_after_view_rejected hacc
  have hgoal : step s' (.arg q.accessRoot .mutArg) = none := by
    rw [same]
    exact hrej
  exact hgoal

/-- E0402 for nested places in the other order: a view place after a `mut`
    place of the same root is rejected, for any paths. -/
theorem nested_view_after_mut_same_root_rejected {s s' : Session} {p q : Place}
    (same : q.accessRoot = p.accessRoot)
    (accepted : placeStep s (.arg p .mutArg) = some s') :
    placeStep s' (.arg q .viewArg) = none := by
  have hacc : step s (.arg p.accessRoot .mutArg) = some s' := accepted
  have hrej := view_after_mut_rejected hacc
  have hgoal : step s' (.arg q.accessRoot .viewArg) = none := by
    rw [same]
    exact hrej
  exact hgoal

/-- E0401 for nested places: a second `mut` place of the same root is
    rejected, for any paths. -/
theorem nested_two_mut_same_root_rejected {s s' : Session} {p q : Place}
    (same : q.accessRoot = p.accessRoot)
    (accepted : placeStep s (.arg p .mutArg) = some s') :
    placeStep s' (.arg q .mutArg) = none := by
  have hacc : step s (.arg p.accessRoot .mutArg) = some s' := accepted
  have hrej := two_mut_same_root_rejected hacc
  have hgoal : step s' (.arg q.accessRoot .mutArg) = none := by
    rw [same]
    exact hrej
  exact hgoal

/-- Disjoint fields do not help: `mut v[a]` plus a view of `v[b]` is still
    one root, so E0402 rejects it (SPEC 5.6). The `_hab` hypothesis records
    that the fields are distinct; root equality alone already suffices. -/
theorem nested_disjoint_fields_mut_view_rejected {s s' : Session} {r a b : Nat}
    (_hab : a ≠ b)
    (accepted : placeStep s (.arg ⟨r, [.field a]⟩ .mutArg) = some s') :
    placeStep s' (.arg ⟨r, [.field b]⟩ .viewArg) = none :=
  nested_view_after_mut_same_root_rejected rfl accepted

/-- A `mut` field place plus a view index place of one root is rejected:
    `v.a` against `v[i]` (SPEC 5.6). -/
theorem nested_field_mut_index_view_rejected {s s' : Session} {r a i : Nat}
    (accepted : placeStep s (.arg ⟨r, [.field a]⟩ .mutArg) = some s') :
    placeStep s' (.arg ⟨r, [.index i]⟩ .viewArg) = none :=
  nested_view_after_mut_same_root_rejected rfl accepted

/-- Two views of nested places of one root may coexist, for any paths. -/
theorem nested_view_after_view_same_root_accepted {s s' : Session} {p q : Place}
    (same : q.accessRoot = p.accessRoot)
    (accepted : placeStep s (.arg p .viewArg) = some s') :
    ∃ s'', placeStep s' (.arg q .viewArg) = some s'' := by
  have hacc : step s (.arg p.accessRoot .viewArg) = some s' := accepted
  obtain ⟨s'', h⟩ := step_view_after_view_same_root_accepted hacc
  have h' : step s' (.arg q.accessRoot .viewArg) = some s'' := by
    rw [same]
    exact h
  exact ⟨s'', h'⟩

/-- A view place of a different root after a `mut` place is accepted,
    provided that root has no `mut` yet in this statement (the update to the
    first root leaves the other root's summary untouched). -/
theorem nested_view_after_mut_disjoint_root_accepted {s s' : Session} {p q : Place}
    (accepted : placeStep s (.arg p .mutArg) = some s')
    (hne : q.accessRoot ≠ p.accessRoot)
    (hnoMut : (s.active q.accessRoot).hasMut = false) :
    ∃ s'', placeStep s' (.arg q .viewArg) = some s'' := by
  have hacc : step s (.arg p.accessRoot .mutArg) = some s' := accepted
  obtain ⟨s'', h⟩ := step_view_after_mut_disjoint_root_accepted hacc hne hnoMut
  exact ⟨s'', h⟩

/-- Beginning a statement clears nested-place views (and muts) of every root. -/
theorem nested_begin_statement_clears_views {s s' : Session}
    (accepted : placeStep s .beginStmt = some s') (p : Place) :
    (s'.active p.accessRoot).hasView = false ∧
      (s'.active p.accessRoot).hasMut = false := by
  have hacc : step s .beginStmt = some s' := accepted
  simp only [step] at hacc
  cases hacc
  simp [clearActive, Summary.empty]

/-- Ending a statement clears nested-place views (and muts) of every root,
    so no nested-place view survives the statement boundary. -/
theorem nested_end_statement_clears_views {s s' : Session}
    (accepted : placeStep s .endStmt = some s') (p : Place) :
    (s'.active p.accessRoot).hasView = false ∧
      (s'.active p.accessRoot).hasMut = false :=
  end_statement_drops_views accepted p.accessRoot

/-- Storing a nested-place view is rejected. -/
theorem nested_store_view_rejected (s : Session) (p : Place) :
    placeStep s (.storeView p) = none :=
  store_view_rejected s p.accessRoot

/-- Returning a nested-place view is rejected. -/
theorem nested_return_view_rejected (s : Session) (p : Place) :
    placeStep s (.returnView p) = none :=
  return_view_rejected s p.accessRoot

/-- Concrete trace: views through `v[i].name` and `v.a` (root 1, different
    paths) coexist. -/
theorem nested_two_views_same_root_accepted :
    (placeRun emptySession [
      .beginStmt,
      .arg ⟨1, [.index 2, .field 3]⟩ .viewArg,
      .arg ⟨1, [.field 4]⟩ .viewArg]).isSome = true := by
  simp [placeRun, placeStep, PlaceAction.toAction, Place.accessRoot, step,
    emptySession, clearActive, Session.setActive, Summary.add, Summary.empty]

/-- Concrete trace: a `mut` place of root 1 and a view place of root 2 are
    accepted. -/
theorem nested_disjoint_roots_mut_view_accepted :
    (placeRun emptySession [
      .beginStmt,
      .arg ⟨1, [.field 4]⟩ .mutArg,
      .arg ⟨2, [.index 5, .field 6]⟩ .viewArg]).isSome = true := by
  simp [placeRun, placeStep, PlaceAction.toAction, Place.accessRoot, step,
    emptySession, clearActive, Session.setActive, Summary.add, Summary.empty]

/-- Concrete trace: a copy place of the same root after a `mut` place is
    accepted; copies are not views (SPEC 5.6, `set v[i] = v[j]`). -/
theorem nested_copy_after_mut_same_root_accepted :
    (placeRun emptySession [
      .beginStmt,
      .arg ⟨1, [.field 4]⟩ .mutArg,
      .arg ⟨1, [.index 2, .field 3]⟩ .copyArg]).isSome = true := by
  simp [placeRun, placeStep, PlaceAction.toAction, Place.accessRoot, step,
    emptySession, clearActive, Session.setActive, Summary.add, Summary.empty]

/-- Concrete trace: after a view of `v[i].name`, a `mut` of `v.a` in the same
    statement is rejected (E0402 through nested places). This is the
    bad-trace theorem for a path-sensitive mutant: making exclusivity key on
    the whole place instead of its root would accept this trace. -/
theorem nested_mut_after_view_trace_rejected :
    placeRun emptySession [
      .beginStmt,
      .arg ⟨1, [.index 2, .field 3]⟩ .viewArg,
      .arg ⟨1, [.field 4]⟩ .mutArg] = none := by
  simp [placeRun, placeStep, PlaceAction.toAction, Place.accessRoot, step,
    emptySession, clearActive, Session.setActive, Summary.add, Summary.empty]

/-- Concrete trace: a `mut` of `v.a` plus a view of `v[i].name` in one
    statement is rejected (E0402; disjoint paths, one root). -/
theorem nested_alias_mut_view_trace_rejected :
    placeRun emptySession [
      .beginStmt,
      .arg ⟨1, [.field 4]⟩ .mutArg,
      .arg ⟨1, [.index 2, .field 3]⟩ .viewArg] = none := by
  simp [placeRun, placeStep, PlaceAction.toAction, Place.accessRoot, step,
    emptySession, clearActive, Session.setActive, Summary.add, Summary.empty]

/-- Concrete trace: `mut` places of `v.a` and `v[i].name` in one statement
    are rejected (E0401; disjoint paths, one root). -/
theorem nested_alias_mut_trace_rejected :
    placeRun emptySession [
      .beginStmt,
      .arg ⟨1, [.field 4]⟩ .mutArg,
      .arg ⟨1, [.index 2, .field 3]⟩ .mutArg] = none := by
  simp [placeRun, placeStep, PlaceAction.toAction, Place.accessRoot, step,
    emptySession, clearActive, Session.setActive, Summary.add, Summary.empty]

/-- Concrete trace: storing a view taken through a nested place is rejected,
    even when the stored place is a different path of the same root. -/
theorem nested_stored_view_trace_rejected :
    placeRun emptySession [
      .beginStmt,
      .arg ⟨1, [.index 2, .field 3]⟩ .viewArg,
      .storeView ⟨1, [.field 4]⟩] = none := by
  simp [placeRun, placeStep, PlaceAction.toAction, Place.accessRoot, step,
    emptySession, clearActive, Session.setActive, Summary.add, Summary.empty]

/-- Concrete trace: returning a view taken through a nested place is rejected. -/
theorem nested_returned_view_trace_rejected :
    placeRun emptySession [
      .beginStmt,
      .arg ⟨1, [.index 2, .field 3]⟩ .viewArg,
      .returnView ⟨1, [.index 2, .field 3]⟩] = none := by
  simp [placeRun, placeStep, PlaceAction.toAction, Place.accessRoot, step,
    emptySession, clearActive, Session.setActive, Summary.add, Summary.empty]

/-- Concrete trace: a nested-place view is dropped at `endStmt`, so a `mut`
    place of the same root is accepted in the next statement. -/
theorem nested_view_cleared_then_mut_accepted :
    (placeRun emptySession [
      .beginStmt,
      .arg ⟨1, [.index 2, .field 3]⟩ .viewArg,
      .endStmt,
      .arg ⟨1, [.field 4]⟩ .mutArg]).isSome = true := by
  simp [placeRun, placeStep, PlaceAction.toAction, Place.accessRoot, step,
    emptySession, clearActive, Session.setActive, Summary.add, Summary.empty]

end BoofheadLean.Views
