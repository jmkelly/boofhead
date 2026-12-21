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

end BoofheadLean.Views
