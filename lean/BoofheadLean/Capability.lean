/- Boofhead unconditional capability rules model.

   SPEC.md 9.1 and compiler/DECISIONS.md make the capability rules always
   active:
   - a direct call to an effectful builtin (`io`, `os`, `time`, `rand`, `par`,
     `task`) outside `main` or a `provider` body is `E0210`;
   - a named `provider` function called or used as a function value outside
     `main` or another `provider` body is `E0211`;
   - root `main` cannot be called or used as a function value by any body
     (including `main` and `provider` bodies), `E0212`;
   - an indirect call through an injected function-pointer parameter or a
     callable struct field is unrestricted, because the value was named and
     wired by `main` or a `provider` body first.

   The reference transition system records the checked references of one
   declaration body. `Session.Safe` is the capability invariant: every
   recorded reference is permitted by the current declaration kind. `step`
   runs the reference checker and rejects a forbidden reference with `none`,
   so accepted transitions preserve `Safe`. Concrete bad traces correspond to
   E0210, E0211 and E0212, and positive traces cover provider/main rights and
   injected function values. -/
namespace BoofheadLean.Capability

set_option linter.unusedSimpArgs false

/-- The three declaration classes after parsing the `provider` suffix.
    Root `main` is its own class even when marked `provider`; the suffix is
    accepted and redundant because `main` already has provider rights. -/
inductive DeclKind where
  | ordinary
  | provider
  | main
  deriving DecidableEq, Repr

/-- Classify one declaration from whether it is root `main` and whether it
    carries the `provider` suffix. -/
def classifyDecl (isRootMain : Bool) (providerSuffix : Bool) : DeclKind :=
  if isRootMain then .main
  else if providerSuffix then .provider
  else .ordinary

def DeclKind.mayUseEffects : DeclKind → Bool
  | .main => true
  | .provider => true
  | .ordinary => false

def DeclKind.mayUseProviders : DeclKind → Bool
  | .main => true
  | .provider => true
  | .ordinary => false

theorem classify_root_main_provider :
    classifyDecl true true = .main := rfl

theorem classify_root_main_plain :
    classifyDecl true false = .main := rfl

theorem classify_provider :
    classifyDecl false true = .provider := rfl

theorem classify_ordinary :
    classifyDecl false false = .ordinary := rfl

/-- A direct call or function-value occurrence at one checked site. -/
inductive Reference where
  | effectfulBuiltin
  | ordinaryCall
  | ordinaryValue
  | providerCall
  | providerValue
  | rootMainCall
  | rootMainValue
  | injectedFnPointer
  | injectedCallableField
  deriving DecidableEq, Repr

/-- Capability diagnostics corresponding to E0210, E0211 and E0212. -/
inductive Diag where
  | e0210
  | e0211
  | e0212
  deriving DecidableEq, Repr

/-- The diagnostic reported by the reference checker, if the reference is
    rejected. -/
def diagnostic? : DeclKind → Reference → Option Diag
  | .ordinary, .effectfulBuiltin => some .e0210
  | .ordinary, .providerCall => some .e0211
  | .ordinary, .providerValue => some .e0211
  | _, .rootMainCall => some .e0212
  | _, .rootMainValue => some .e0212
  | _, _ => none

/-- The capability invariant for one reference, stated independently of the
    executable checker: ordinary bodies never directly reach effectful
    builtins, providers or root `main`; provider/main bodies get the host
    effect and provider rights; no body reaches root `main`; ordinary calls
    and injected function values are always allowed. -/
def Permitted (ctx : DeclKind) (r : Reference) : Prop :=
  match ctx, r with
  | .ordinary, .effectfulBuiltin => False
  | .ordinary, .providerCall => False
  | .ordinary, .providerValue => False
  | _, .rootMainCall => False
  | _, .rootMainValue => False
  | _, .ordinaryCall => True
  | _, .ordinaryValue => True
  | _, .injectedFnPointer => True
  | _, .injectedCallableField => True
  | _, .effectfulBuiltin => True
  | _, .providerCall => True
  | _, .providerValue => True

theorem diagnostic_none_iff_permitted (ctx : DeclKind) (r : Reference) :
    diagnostic? ctx r = none ↔ Permitted ctx r := by
  cases ctx <;> cases r <;> simp [diagnostic?, Permitted]

theorem provider_main_rights :
    (classifyDecl true true).mayUseEffects = true ∧
      (classifyDecl true true).mayUseProviders = true := by
  decide

theorem ordinary_no_host_rights :
    (classifyDecl false false).mayUseEffects = false ∧
      (classifyDecl false false).mayUseProviders = false := by
  decide

theorem provider_has_host_rights :
    (classifyDecl false true).mayUseEffects = true ∧
      (classifyDecl false true).mayUseProviders = true := by
  decide

inductive Action where
  | beginDecl (kind : DeclKind)
  | reference (r : Reference)
  deriving DecidableEq, Repr

/-- The checked references recorded for the current declaration body. -/
structure Session where
  ctx : DeclKind
  refs : List Reference
  deriving DecidableEq, Repr

def emptySession (ctx : DeclKind) : Session := { ctx := ctx, refs := [] }

/-- The capability invariant: every reference accepted into the current body
    is permitted by the declaration class. -/
def Session.Safe (s : Session) : Prop :=
  ∀ r, r ∈ s.refs → Permitted s.ctx r

/-- Reference transition system for one declaration body. Starting a
    declaration clears the recorded references; a reference is accepted only
    when the capability checker reports no diagnostic. -/
def step (s : Session) : Action → Option Session
  | .beginDecl kind => some { ctx := kind, refs := [] }
  | .reference r =>
    match diagnostic? s.ctx r with
    | some _ => none
    | none => some { s with refs := r :: s.refs }

def run (s : Session) : List Action → Option Session
  | [] => some s
  | a :: rest =>
    match step s a with
    | none => none
    | some s' => run s' rest

theorem empty_safe (ctx : DeclKind) : (emptySession ctx).Safe := by
  intro r hr
  simp [emptySession] at hr

theorem step_preserves_safe {s s' : Session} {a : Action}
    (safe : s.Safe) (accepted : step s a = some s') : s'.Safe := by
  cases a with
  | beginDecl kind =>
    simp only [step, Option.some.injEq] at accepted
    subst accepted
    intro r hr
    simp at hr
  | reference r =>
    unfold step at accepted
    cases hdiag : diagnostic? s.ctx r with
    | some d => simp [hdiag] at accepted
    | none =>
      simp [hdiag] at accepted
      cases accepted
      have hperm : Permitted s.ctx r := by
        cases hctx : s.ctx <;> cases r <;>
          simp [diagnostic?, Permitted, hctx] at hdiag ⊢
      intro r' hr'
      simp only [List.mem_cons] at hr'
      rcases hr' with rfl | hmem
      · exact hperm
      · exact safe r' hmem

theorem run_preserves_safe {s s' : Session} {ops : List Action}
    (safe : s.Safe) (accepted : run s ops = some s') : s'.Safe := by
  induction ops generalizing s with
  | nil =>
    simp only [run, Option.some.injEq] at accepted
    subst accepted
    exact safe
  | cons a rest ih =>
    simp only [run] at accepted
    cases hstep : step s a with
    | none => simp [hstep] at accepted
    | some s1 =>
      simp [hstep] at accepted
      exact ih (step_preserves_safe safe hstep) accepted

theorem run_append (s : Session) (xs ys : List Action) :
    run s (xs ++ ys) =
      match run s xs with
      | none => none
      | some s' => run s' ys := by
  induction xs generalizing s with
  | nil => simp [run]
  | cons a xs ih =>
    simp only [List.cons_append, run]
    cases h : step s a with
    | none => simp
    | some s' => simp [ih]

/-- Concrete E0210 rejection trace: an ordinary body calling an effectful
    builtin directly. -/
theorem ordinary_effectful_trace_rejected :
    run (emptySession .ordinary) [.reference .effectfulBuiltin] = none := by
  decide

/-- Concrete E0211 rejection trace: an ordinary body calling a provider. -/
theorem ordinary_provider_call_trace_rejected :
    run (emptySession .ordinary) [.reference .providerCall] = none := by
  decide

/-- Concrete E0211 rejection trace: an ordinary body taking a provider name
    as a function value. -/
theorem ordinary_provider_value_trace_rejected :
    run (emptySession .ordinary) [.reference .providerValue] = none := by
  decide

/-- Concrete E0212 rejection traces: root `main` is rejected in an ordinary,
    provider and main body, as a call or as a function value. -/
theorem ordinary_main_call_trace_rejected :
    run (emptySession .ordinary) [.reference .rootMainCall] = none := by
  decide

theorem ordinary_main_value_trace_rejected :
    run (emptySession .ordinary) [.reference .rootMainValue] = none := by
  decide

theorem provider_main_call_trace_rejected :
    run (emptySession .provider) [.reference .rootMainCall] = none := by
  decide

theorem provider_main_value_trace_rejected :
    run (emptySession .provider) [.reference .rootMainValue] = none := by
  decide

theorem main_self_call_trace_rejected :
    run (emptySession .main) [.reference .rootMainCall] = none := by
  decide

theorem main_self_value_trace_rejected :
    run (emptySession .main) [.reference .rootMainValue] = none := by
  decide

/-- Provider and main bodies are allowed to reach effectful builtins and
    provider functions. -/
theorem provider_capability_trace_accepted :
    run (emptySession .provider)
      [.reference .effectfulBuiltin, .reference .providerCall,
       .reference .providerValue, .reference .injectedCallableField] =
      some { ctx := .provider,
             refs := [.injectedCallableField, .providerValue,
                      .providerCall, .effectfulBuiltin] } := by
  decide

theorem main_capability_trace_accepted :
    run (emptySession .main)
      [.reference .effectfulBuiltin, .reference .providerCall,
       .reference .injectedFnPointer] =
      some { ctx := .main,
             refs := [.injectedFnPointer, .providerCall,
                      .effectfulBuiltin] } := by
  decide

/-- Injected function-pointer parameters and callable struct fields are
    allowed in ordinary bodies. -/
theorem ordinary_injected_fn_pointer_accepted :
    step (emptySession .ordinary) (.reference .injectedFnPointer) =
      some { ctx := .ordinary, refs := [.injectedFnPointer] } := by
  decide

theorem ordinary_injected_callable_field_accepted :
    step (emptySession .ordinary) (.reference .injectedCallableField) =
      some { ctx := .ordinary, refs := [.injectedCallableField] } := by
  decide

/-- Ordinary calls and names stay allowed in every declaration class. -/
theorem ordinary_call_accepted_in_ordinary :
    step (emptySession .ordinary) (.reference .ordinaryCall) =
      some { ctx := .ordinary, refs := [.ordinaryCall] } := by
  decide

/-- Starting a new declaration clears the previous body's reference ledger,
    so a provider body's effects do not leak into the next ordinary body. -/
theorem begin_decl_clears_references :
    step { ctx := .provider, refs := [.effectfulBuiltin] }
      (.beginDecl .ordinary) = some (emptySession .ordinary) := by
  decide

/-- The exact diagnostics for the three capability codes. -/
theorem ordinary_effectful_diagnostic_e0210 :
    diagnostic? .ordinary .effectfulBuiltin = some .e0210 := rfl

theorem ordinary_provider_call_diagnostic_e0211 :
    diagnostic? .ordinary .providerCall = some .e0211 := rfl

theorem ordinary_provider_value_diagnostic_e0211 :
    diagnostic? .ordinary .providerValue = some .e0211 := rfl

theorem root_main_call_diagnostic_e0212 :
    ∀ ctx, diagnostic? ctx .rootMainCall = some .e0212 := by
  intro ctx
  cases ctx <;> rfl

theorem root_main_value_diagnostic_e0212 :
    ∀ ctx, diagnostic? ctx .rootMainValue = some .e0212 := by
  intro ctx
  cases ctx <;> rfl

theorem provider_effectful_no_diagnostic :
    diagnostic? .provider .effectfulBuiltin = none := rfl

theorem main_provider_no_diagnostic :
    diagnostic? .main .providerCall = none := rfl

theorem ordinary_injected_no_diagnostic :
    diagnostic? .ordinary .injectedFnPointer = none ∧
      diagnostic? .ordinary .injectedCallableField = none := by
  decide

end BoofheadLean.Capability
