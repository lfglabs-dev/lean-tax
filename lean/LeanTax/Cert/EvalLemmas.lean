import LeanTax.Dsl.Basic
/-!
# Facts about program evaluation

`evalAll` computes node `i` from the values of nodes `0..i-1`; for a well-formed program every node's value is its
op applied to the full value list.
-/
namespace LeanTax

theorem evalOps_length (A : List Rat) : ∀ (ops : List Op) (vals : List Rat),
    (evalOps A vals ops).length = vals.length + ops.length
  | [], vals => by simp [evalOps]
  | op :: ops, vals => by
    simp only [evalOps, evalOps_length A ops, List.length_append, List.length_cons, List.length_nil]
    omega

theorem evalOps_getElem_prefix (A : List Rat) : ∀ (ops : List Op) (vals : List Rat) (k : Nat)
    (hk : k < vals.length), (evalOps A vals ops)[k]'(by rw [evalOps_length]; omega) = vals[k]
  | [], vals, k, hk => by simp [evalOps]
  | op :: ops, vals, k, hk => by
    simp only [evalOps]
    rw [evalOps_getElem_prefix A ops _ k (by simp; omega)]
    simp [List.getElem_append_left hk]

theorem evalOps_take (A : List Rat) (ops : List Op) (vals : List Rat) :
    (evalOps A vals ops).take vals.length = vals := by
  apply List.ext_getElem
  · simp [evalOps_length]
  · intro k h1 h2
    simp only [List.getElem_take]
    exact evalOps_getElem_prefix A ops vals k h2

theorem evalOps_getElem_new (A : List Rat) : ∀ (ops : List Op) (vals : List Rat) (i : Nat)
    (hi : i < ops.length),
    (evalOps A vals ops)[vals.length + i]'(by rw [evalOps_length]; omega) =
      ops[i].eval A ((evalOps A vals ops).take (vals.length + i))
  | [], _, i, hi => by simp at hi
  | op :: ops, vals, 0, _ => by
    simp only [evalOps, Nat.add_zero, List.getElem_cons_zero]
    have hl : (vals ++ [op.eval A vals]).length = vals.length + 1 := by simp
    rw [evalOps_getElem_prefix A ops _ vals.length (by simp)]
    have ht := evalOps_take A ops (vals ++ [op.eval A vals])
    rw [hl] at ht
    have : (evalOps A (vals ++ [op.eval A vals]) ops).take vals.length = vals := by
      have := congrArg (List.take vals.length) ht
      rw [List.take_take, Nat.min_eq_left (by omega)] at this
      simpa using this
    rw [this]; simp
  | op :: ops, vals, i + 1, hi => by
    simp only [evalOps, List.getElem_cons_succ]
    have hl : (vals ++ [op.eval A vals]).length = vals.length + 1 := by simp
    have := evalOps_getElem_new A ops (vals ++ [op.eval A vals]) i (by simp at hi; omega)
    simp only [hl] at this
    have e : vals.length + (i + 1) = vals.length + 1 + i := by omega
    simp only [e]
    exact this

theorem getV_take (l : List Rat) (i k : Nat) (hk : k < i) : getV (l.take i) k = getV l k := by
  simp only [getV, List.getD_eq_getElem?_getD, List.getElem?_take]
  simp [hk]

theorem dotNodes_take (l : List Rat) (i : Nat) :
    ∀ ts : List (Nat × Rat), (ts.all fun x => decide (x.1 < i)) = true →
      dotNodes (l.take i) ts = dotNodes l ts
  | [], _ => rfl
  | (k, a) :: ts, h => by
    simp only [List.all_cons, Bool.and_eq_true, decide_eq_true_eq] at h
    simp only [dotNodes, getV_take l i k h.1, dotNodes_take l i ts h.2]

theorem Op.eval_take (A : List Rat) (l : List Rat) (i : Nat) (op : Op) (h : op.refsBelow i = true) :
    op.eval A (l.take i) = op.eval A l := by
  cases op with
  | var j => rfl
  | lin c ts => simp only [Op.refsBelow] at h; simp only [Op.eval, dotNodes_take l i ts h]
  | relu k b => simp only [Op.refsBelow, decide_eq_true_eq] at h; simp only [Op.eval, getV_take l i k h]
  | step k b s => simp only [Op.refsBelow, decide_eq_true_eq] at h; simp only [Op.eval, getV_take l i k h]
  | gate k b s x =>
    simp only [Op.refsBelow, Bool.and_eq_true, decide_eq_true_eq] at h
    simp only [Op.eval, getV_take l i k h.1, getV_take l i x h.2]

theorem Program.evalAll_length (p : Program) (A : List Rat) : (p.evalAll A).length = p.ops.length := by
  simp [Program.evalAll, evalOps_length]

theorem Program.wf_refs (p : Program) (hwf : p.wf = true) (i : Nat) (hi : i < p.ops.length) :
    p.ops[i].refsBelow i = true := by
  simp only [Program.wf, Bool.and_eq_true, List.all_eq_true] at hwf
  have := hwf.1.1 (p.ops[i], i) (by simp [List.mem_iff_getElem?]; exact ⟨i, by simp [hi]⟩)
  simpa using this

/-- In a well-formed program, node `i` equals its op evaluated on all node values. -/
theorem Program.getV_evalAll (p : Program) (hwf : p.wf = true) (A : List Rat) (i : Nat)
    (hi : i < p.ops.length) : getV (p.evalAll A) i = p.ops[i].eval A (p.evalAll A) := by
  have h := evalOps_getElem_new A p.ops [] i hi
  simp only [List.length_nil, Nat.zero_add] at h
  simp only [getV, Program.evalAll, List.getD_eq_getElem?_getD]
  rw [List.getElem?_eq_getElem (by rw [evalOps_length]; simp; omega)]
  simp only [Option.getD_some]
  rw [h, Op.eval_take _ _ _ _ (p.wf_refs hwf i hi)]

end LeanTax
