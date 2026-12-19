import LeanTax.Cert.Check
/-!
# The accumulator as a linear form, and weak duality one row at a time
-/
namespace LeanTax.Cert

/-- The linear form an accumulator represents: `Σ_k (value at k) · V k`. -/
def Acc.dot : Nat → Acc → (Nat → Rat) → Rat
  | _, .nil, _ => 0
  | 0, .node v _ _, V => v * V 0
  | f + 1, .node v z o, V => v * V 0 + Acc.dot f z (fun k => V (2 * k)) + Acc.dot f o (fun k => V (2 * k + 1))

theorem Acc.dot_nil (f : Nat) (V : Nat → Rat) : Acc.dot f .nil V = 0 := by cases f <;> rfl

theorem Acc.dot_add : ∀ (f : Nat) (t : Acc) (k : Nat) (x : Rat) (V : Nat → Rat), k < 2 ^ f →
    Acc.dot f (Acc.add f t k x) V = Acc.dot f t V + x * V k
  | 0, .nil, 0, x, V, _ => by simp only [Acc.add, Acc.dot]; grind
  | f + 1, .nil, 0, x, V, _ => by simp only [Acc.add, Acc.dot, Acc.dot_nil]; grind
  | 0, .node v z o, 0, x, V, _ => by simp only [Acc.add, Acc.dot]; grind
  | f + 1, .node v z o, 0, x, V, _ => by simp only [Acc.add, Acc.dot]; grind
  | 0, t, k + 1, x, V, h => by simp at h
  | f + 1, .nil, k + 1, x, V, h => by
    have hm : (k + 1) / 2 < 2 ^ f := by rw [Nat.pow_succ] at h; omega
    by_cases he : (k + 1) % 2 = 0
    · simp only [Acc.add, he, ite_true, Acc.dot, Acc.dot_nil]
      rw [Acc.dot_add f .nil _ x _ hm, Acc.dot_nil]
      have : 2 * ((k + 1) / 2) = k + 1 := by omega
      simp only [this]; grind
    · simp only [Acc.add, he, ite_false, Acc.dot, Acc.dot_nil]
      rw [Acc.dot_add f .nil _ x _ hm, Acc.dot_nil]
      have : 2 * ((k + 1) / 2) + 1 = k + 1 := by omega
      simp only [this]; grind
  | f + 1, .node v z o, k + 1, x, V, h => by
    have hm : (k + 1) / 2 < 2 ^ f := by rw [Nat.pow_succ] at h; omega
    by_cases he : (k + 1) % 2 = 0
    · simp only [Acc.add, he, ite_true, Acc.dot]
      rw [Acc.dot_add f z _ x _ hm]
      have : 2 * ((k + 1) / 2) = k + 1 := by omega
      simp only [this]; grind
    · simp only [Acc.add, he, ite_false, Acc.dot]
      rw [Acc.dot_add f o _ x _ hm]
      have : 2 * ((k + 1) / 2) + 1 = k + 1 := by omega
      simp only [this]; grind

theorem Acc.dot_allZero : ∀ (f : Nat) (t : Acc) (V : Nat → Rat), t.allZero = true → Acc.dot f t V = 0
  | f, .nil, V, _ => Acc.dot_nil f V
  | 0, .node v z o, V, h => by
    simp only [Acc.allZero, Bool.and_eq_true, beq_iff_eq] at h
    simp [Acc.dot, h.1.1]
  | f + 1, .node v z o, V, h => by
    simp only [Acc.allZero, Bool.and_eq_true, beq_iff_eq] at h
    simp only [Acc.dot, h.1.1, Acc.dot_allZero f z _ h.1.2, Acc.dot_allZero f o _ h.2]
    grind

theorem Acc.dot_single : ∀ (f : Nat) (t : Acc) (k : Nat) (c : Rat) (V : Nat → Rat),
    Acc.single f t k c = true → Acc.dot f t V = c * V k
  | f, .nil, k, c, V, h => by
    simp only [Acc.single, beq_iff_eq] at h
    simp [Acc.dot_nil, h]
  | 0, .node v z o, 0, c, V, h => by
    simp only [Acc.single, Bool.and_eq_true, beq_iff_eq] at h
    simp [Acc.dot, h.1.1]
  | f + 1, .node v z o, 0, c, V, h => by
    simp only [Acc.single, Bool.and_eq_true, beq_iff_eq] at h
    simp only [Acc.dot, h.1.1, Acc.dot_allZero f z _ h.1.2, Acc.dot_allZero f o _ h.2]
    grind
  | 0, .node v z o, k + 1, c, V, h => by simp [Acc.single] at h
  | f + 1, .node v z o, k + 1, c, V, h => by
    simp only [Acc.single, Bool.and_eq_true, beq_iff_eq] at h
    obtain ⟨hv, h⟩ := h
    by_cases he : (k + 1) % 2 = 0
    · simp only [he, ite_true, Bool.and_eq_true] at h
      simp only [Acc.dot, hv, Acc.dot_single f z _ c _ h.1, Acc.dot_allZero f o _ h.2]
      have : 2 * ((k + 1) / 2) = k + 1 := by omega
      simp only [this]; grind
    · simp only [he, ite_false, Bool.and_eq_true] at h
      simp only [Acc.dot, hv, Acc.dot_allZero f z _ h.1, Acc.dot_single f o _ c _ h.2]
      have : 2 * ((k + 1) / 2) + 1 = k + 1 := by omega
      simp only [this]; grind

/-! ## Rows -/

def rowDot (a : List (Nat × Rat)) (V : Nat → Rat) : Rat := a.foldr (fun x s => x.2 * V x.1 + s) 0

def Row.holds (V : Nat → Rat) (r : Row) : Prop :=
  if r.eq then rowDot r.a V = r.rhs else rowDot r.a V ≤ r.rhs

theorem dot_foldl_add (mu : Rat) (V : Nat → Rat) : ∀ (a : List (Nat × Rat)) (acc : Acc),
    (a.all fun x => decide (x.1 < 2 ^ fuel)) = true →
    Acc.dot fuel (a.foldl (fun t x => Acc.add fuel t x.1 (mu * x.2)) acc) V =
      Acc.dot fuel acc V + mu * rowDot a V
  | [], acc, _ => by simp only [rowDot, List.foldl_nil, List.foldr_nil]; grind
  | (k, c) :: a, acc, h => by
    simp only [List.all_cons, Bool.and_eq_true, decide_eq_true_eq] at h
    simp only [List.foldl_cons]
    rw [dot_foldl_add mu V a _ h.2, Acc.dot_add fuel acc k _ V h.1]
    simp only [rowDot, List.foldr_cons]
    grind

/-- One step of weak duality: adding a valid row with a valid multiplier keeps `form ≤ rhs-sum`. -/
theorem addRow_sound (V : Nat → Rat) (acc : Acc) (r mu : Rat) (row : Row) (acc' : Acc) (r' : Rat)
    (h : addRow acc r mu row = some (acc', r')) (hrow : row.holds V) (hinv : Acc.dot fuel acc V ≤ r) :
    Acc.dot fuel acc' V ≤ r' := by
  unfold addRow at h
  split at h
  · rename_i hc
    simp only [Option.some.injEq, Prod.mk.injEq] at h
    obtain ⟨rfl, rfl⟩ := h
    simp only [Bool.and_eq_true, Bool.or_eq_true, decide_eq_true_eq] at hc
    obtain ⟨hm, hk⟩ := hc
    rw [dot_foldl_add mu V _ _ hk]
    unfold Row.holds at hrow
    by_cases he : row.eq = true
    · simp only [he, ite_true] at hrow
      rw [hrow]; grind
    · simp only [he, Bool.false_eq_true, ite_false] at hrow
      have hmu : 0 ≤ mu := by simp at he; cases hm with | inl h => simp [he] at h | inr h => exact h
      have := Rat.mul_le_mul_of_nonneg_left hrow hmu
      grind
  · simp at h

end LeanTax.Cert
