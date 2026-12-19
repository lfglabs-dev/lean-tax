import LeanTax.Cert.AccLemmas
import LeanTax.Cert.EvalLemmas
/-!
# Every row `opRow` emits is satisfied by the true node values
-/
namespace LeanTax.Cert

theorem rowDot_cons (k : Nat) (a : Rat) (rest : List (Nat × Rat)) (V : Nat → Rat) :
    rowDot ((k, a) :: rest) V = a * V k + rowDot rest V := rfl

theorem rowDot_nil (V : Nat → Rat) : rowDot [] V = 0 := rfl

theorem rowDot_lin (o i : Nat) (V : Nat → Rat) (vals : List Rat) (hV : ∀ k < i, V (o + k) = getV vals k) :
    ∀ ts : List (Nat × Rat), (ts.all fun x => decide (x.1 < i)) = true →
      rowDot (ts.map fun x => (o + x.1, -x.2)) V = -dotNodes vals ts
  | [], _ => by simp only [List.map_nil, rowDot_nil, dotNodes]; grind
  | (k, a) :: ts, h => by
    simp only [List.all_cons, Bool.and_eq_true, decide_eq_true_eq] at h
    simp only [List.map_cons, rowDot_cons, dotNodes, rowDot_lin o i V vals hV ts h.2, hV k h.1]
    grind

/-- What the caller knows about node `i` of the program the rows come from. -/
structure NodeCtx (o : Nat) (link : Option (List Nat)) (i : Nat) (reg : Option Bool) (op : Op)
    (V : Nat → Rat) (A vals : List Rat) : Prop where
  refs : op.refsBelow i = true
  below : ∀ k < i, V (o + k) = getV vals k
  self : V (o + i) = op.eval A vals
  reg_ok : ∀ b, reg = some b → Op.test vals op = b
  var_ok : match link with
    | none => ∀ j, 0 ≤ A.getD j 0
    | some ins => ∀ j, A.getD j 0 = (match ins[j]? with | some m => V m | none => 0)

theorem opRow_sound {o : Nat} {link : Option (List Nat)} {i : Nat} {reg : Option Bool} {op : Op}
    {V : Nat → Rat} {A vals : List Rat} (c : NodeCtx o link i reg op V A vals) (kind : Nat) (row : Row)
    (h : opRow o link i reg op kind = some row) : row.holds V := by
  have hself := c.self
  have hreg := c.reg_ok
  cases op with
  | var j =>
    have hv := c.var_ok
    rcases kind with _ | kind
    · cases link with
      | none =>
        simp only [opRow, Option.some.injEq] at h; subst h
        simp only [Row.holds, Bool.false_eq_true, ite_false, rowDot_cons, rowDot_nil]
        simp only [Op.eval] at hself
        have := hv j; grind
      | some ins =>
        simp only [opRow, Option.some.injEq] at h; subst h
        simp only [Row.holds, ite_true, rowDot_cons]
        simp only [Op.eval] at hself
        have := hv j
        cases hj : ins[j]? with
        | none => simp only [hj] at this ⊢; simp only [rowDot_nil]; grind
        | some m => simp only [hj] at this ⊢; simp only [rowDot_cons, rowDot_nil]; grind
    · simp [opRow] at h
  | lin cst ts =>
    have hr := c.refs
    simp only [Op.refsBelow] at hr
    rcases kind with _ | kind
    · simp only [opRow, Option.some.injEq] at h; subst h
      simp only [Row.holds, ite_true, rowDot_cons, rowDot_lin o i V vals c.below ts hr]
      simp only [Op.eval] at hself
      grind
    · simp [opRow] at h
  | relu k b =>
    have hr := c.refs
    simp only [Op.refsBelow, decide_eq_true_eq] at hr
    have hk := c.below k hr
    simp only [Op.eval] at hself
    rcases kind with _ | _ | _ | _ | kind
    · simp only [opRow, Option.some.injEq] at h; subst h
      simp only [Row.holds, Bool.false_eq_true, ite_false, rowDot_cons, rowDot_nil]; grind
    · simp only [opRow, Option.some.injEq] at h; subst h
      simp only [Row.holds, Bool.false_eq_true, ite_false, rowDot_cons, rowDot_nil]; grind
    · cases reg with
      | none => simp [opRow] at h
      | some bb =>
        have ht := hreg bb rfl
        simp only [Op.test] at ht
        cases bb
        · simp only [opRow, Option.some.injEq] at h; subst h
          simp only [Row.holds, ite_true, rowDot_cons, rowDot_nil]
          simp only [decide_eq_false_iff_not] at ht; grind
        · simp only [opRow, Option.some.injEq] at h; subst h
          simp only [Row.holds, ite_true, rowDot_cons, rowDot_nil]
          simp only [decide_eq_true_eq] at ht; grind
    · cases reg with
      | none => simp [opRow] at h
      | some bb =>
        have ht := hreg bb rfl
        simp only [Op.test] at ht
        cases bb
        · simp only [opRow, Option.some.injEq] at h; subst h
          simp only [Row.holds, Bool.false_eq_true, ite_false, rowDot_cons, rowDot_nil]
          simp only [decide_eq_false_iff_not] at ht; grind
        · simp only [opRow, Option.some.injEq] at h; subst h
          simp only [Row.holds, Bool.false_eq_true, ite_false, rowDot_cons, rowDot_nil]
          simp only [decide_eq_true_eq] at ht; grind
    · simp [opRow] at h
  | step k b s =>
    have hr := c.refs
    simp only [Op.refsBelow, decide_eq_true_eq] at hr
    have hk := c.below k hr
    simp only [Op.eval] at hself
    rcases kind with _ | _ | _ | _ | kind
    · simp only [opRow, Option.some.injEq] at h; subst h
      simp only [Row.holds, Bool.false_eq_true, ite_false, rowDot_cons, rowDot_nil]
      split at hself <;> grind
    · simp only [opRow, Option.some.injEq] at h; subst h
      simp only [Row.holds, Bool.false_eq_true, ite_false, rowDot_cons, rowDot_nil]
      split at hself <;> grind
    · cases reg with
      | none => simp [opRow] at h
      | some bb =>
        have ht := hreg bb rfl
        simp only [Op.test] at ht
        cases bb
        · simp only [opRow, Option.some.injEq] at h; subst h
          simp only [Row.holds, ite_true, rowDot_cons, rowDot_nil]
          simp only [ht, Bool.false_eq_true, ite_false] at hself; grind
        · simp only [opRow, Option.some.injEq] at h; subst h
          simp only [Row.holds, ite_true, rowDot_cons, rowDot_nil]
          simp only [ht, ite_true] at hself; grind
    · cases reg with
      | none => simp [opRow] at h
      | some bb =>
        have ht := hreg bb rfl
        simp only [Op.test] at ht
        cases bb
        · simp only [opRow, Option.some.injEq] at h; subst h
          simp only [Row.holds, Bool.false_eq_true, ite_false, rowDot_cons, rowDot_nil]
          simp only [testGt] at ht
          cases s <;> simp at ht <;> grind
        · simp only [opRow, Option.some.injEq] at h; subst h
          simp only [Row.holds, Bool.false_eq_true, ite_false, rowDot_cons, rowDot_nil]
          simp only [testGt] at ht
          cases s <;> simp at ht <;> grind
    · simp [opRow] at h
  | gate k b s x =>
    have hr := c.refs
    simp only [Op.refsBelow, Bool.and_eq_true, decide_eq_true_eq] at hr
    have hk := c.below k hr.1
    have hx := c.below x hr.2
    simp only [Op.eval] at hself
    rcases kind with _ | _ | _ | _ | kind
    · simp [opRow] at h
    · simp [opRow] at h
    · cases reg with
      | none => simp [opRow] at h
      | some bb =>
        have ht := hreg bb rfl
        simp only [Op.test] at ht
        cases bb
        · simp only [opRow, Option.some.injEq] at h; subst h
          simp only [Row.holds, ite_true, rowDot_cons, rowDot_nil]
          simp only [ht, Bool.false_eq_true, ite_false] at hself; grind
        · simp only [opRow, Option.some.injEq] at h; subst h
          simp only [Row.holds, ite_true, rowDot_cons, rowDot_nil]
          simp only [ht, ite_true] at hself; grind
    · cases reg with
      | none => simp [opRow] at h
      | some bb =>
        have ht := hreg bb rfl
        simp only [Op.test] at ht
        cases bb
        · simp only [opRow, Option.some.injEq] at h; subst h
          simp only [Row.holds, Bool.false_eq_true, ite_false, rowDot_cons, rowDot_nil]
          simp only [testGt] at ht
          cases s <;> simp at ht <;> grind
        · simp only [opRow, Option.some.injEq] at h; subst h
          simp only [Row.holds, Bool.false_eq_true, ite_false, rowDot_cons, rowDot_nil]
          simp only [testGt] at ht
          cases s <;> simp at ht <;> grind
    · simp [opRow] at h

end LeanTax.Cert
