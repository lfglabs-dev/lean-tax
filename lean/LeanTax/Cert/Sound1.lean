import LeanTax.Cert.RowLemmas
/-!
# Soundness, part 1: what facts mean, and what they imply about states, wages, moves and spending
-/
namespace LeanTax.Cert
open LeanTax

/-! ## Juris and bit masks -/

theorem Juris.idx_lt (s : Juris) : s.idx < 51 := by cases s <;> decide

theorem Juris.getElem?_all_idx (s : Juris) : Juris.all[s.idx]? = some s := by cases s <;> decide

theorem Juris.idx_inj {s s' : Juris} (h : s.idx = s'.idx) : s = s' := by
  have h1 := Juris.getElem?_all_idx s
  have h2 := Juris.getElem?_all_idx s'
  rw [h] at h1
  rw [h1] at h2
  exact Option.some.inj h2

theorem Juris.mem_all (s : Juris) : s ∈ Juris.all := by
  have := Juris.getElem?_all_idx s
  exact List.mem_of_getElem? this

theorem testBit_allStates (s : Juris) : allStates.testBit s.idx = true := by
  simp only [allStates, Nat.testBit_two_pow_sub_one, decide_eq_true_eq]
  exact Juris.idx_lt s

theorem testBit_bit (s s' : Juris) : (bit s).testBit s'.idx = true ↔ s = s' := by
  simp only [bit, Nat.testBit_two_pow, decide_eq_true_eq]
  exact ⟨fun h => Juris.idx_inj h, fun h => h ▸ rfl⟩

/-! ## Semantics of facts for a plan -/

section Semantics
variable (inp : CaseInput) (P : Plan)

/-- Household node values. -/
def hv : List Rat := (program inp P).1.evalAll P.amounts
def stAt (t : Nat) : Juris := P.path.getD t inp.home
def prevAt (t : Nat) : Juris := if t = 0 then inp.home else stAt inp P (t - 1)
def yAt (t : Nat) : YearInput := inp.years.getD t default
def xsAt (t : Nat) : List Rat := (((program inp P).2).getD t default).inputs.map (getV (hv inp P))
/-- Node values of the state-tax program of year `t` (for the state actually lived in). -/
def sv (t : Nat) : List Rat := (stateProgram (yAt inp t) (stAt inp P t)).evalAll (xsAt inp P t)

/-- The LP variables' true values. -/
def Val (k : Nat) : Rat :=
  if k < stateBase then getV (hv inp P) k
  else getV (sv inp P ((k - stateBase) / stateStride)) ((k - stateBase) % stateStride)

def Q.eval : Q → Bool
  | .reg 0 i => Op.test (hv inp P) ((program inp P).1.ops.getD i default)
  | .reg (t + 1) i => Op.test (sv inp P t) ((stateProgram (yAt inp t) (stAt inp P t)).ops.getD i default)
  | .mem t mask => mask.testBit (stAt inp P t).idx

def FactsHold (facts : Facts) : Prop := ∀ f ∈ facts, Q.eval inp P f.1 = f.2

end Semantics

theorem Val_house (inp : CaseInput) (P : Plan) (k : Nat) (hk : k < stateBase) :
    Val inp P k = getV (hv inp P) k := by simp [Val, hk]

theorem Val_state (inp : CaseInput) (P : Plan) (t i : Nat) (hi : i < stateStride) :
    Val inp P (stateOffset t + i) = getV (sv inp P t) i := by
  simp only [Val, stateOffset, stateBase, stateStride] at hi ⊢
  have h1 : ¬ (4096 + t * 1024 + i < 4096) := by omega
  have h2 : (4096 + t * 1024 + i - 4096) / 1024 = t := by omega
  have h3 : (4096 + t * 1024 + i - 4096) % 1024 = i := by omega
  simp only [h1, ite_false, h2, h3]

theorem regOf_sound {inp : CaseInput} {P : Plan} {facts : Facts} (hf : FactsHold inp P facts)
    {sp i : Nat} {b : Bool} (h : regOf facts sp i = some b) : Q.eval inp P (.reg sp i) = b := by
  simp only [regOf, Option.map_eq_some_iff] at h
  obtain ⟨x, hx, rfl⟩ := h
  have hm := List.mem_of_find?_eq_some hx
  have hq := List.find?_some hx
  simp only [beq_iff_eq] at hq
  have := hf x hm
  rw [hq] at this
  exact this

theorem maskOf_testBit {inp : CaseInput} {P : Plan} (t : Nat) :
    ∀ (facts : Facts) (m : Nat), FactsHold inp P facts → m.testBit (stAt inp P t).idx = true →
      (facts.foldl (fun m (q, b) => match q with
        | .mem t' mask => if t' = t then (if b then m &&& mask else m &&& (allStates ^^^ mask)) else m
        | .reg .. => m) m).testBit (stAt inp P t).idx = true
  | [], m, _, hm => hm
  | (q, b) :: facts, m, hf, hm => by
    simp only [List.foldl_cons]
    apply maskOf_testBit t facts _ (fun f hf' => hf f (List.mem_cons_of_mem _ hf'))
    have hq := hf (q, b) List.mem_cons_self
    cases q with
    | reg sp i => exact hm
    | mem t' mask =>
      simp only [Q.eval] at hq
      by_cases ht : t' = t
      · subst ht
        cases b
        · simp only [ite_true, Bool.false_eq_true, ite_false, Nat.testBit_and, Nat.testBit_xor, hm,
            testBit_allStates, hq, Bool.true_and]; rfl
        · simp only [ite_true, Nat.testBit_and, hm, hq, Bool.true_and]
      · simp only [ht, ite_false]; exact hm

theorem mem_maskOf {inp : CaseInput} {P : Plan} {facts : Facts} (hf : FactsHold inp P facts) (t : Nat) :
    (maskOf facts t).testBit (stAt inp P t).idx = true :=
  maskOf_testBit t facts allStates hf (testBit_allStates _)

theorem maskOf_ne_zero {inp : CaseInput} {P : Plan} {facts : Facts} (hf : FactsHold inp P facts) (t : Nat) :
    maskOf facts t ≠ 0 := by
  intro h
  have := mem_maskOf hf t
  rw [h, Nat.zero_testBit] at this
  exact Bool.false_ne_true this

theorem onlyState_sound {inp : CaseInput} {P : Plan} {facts : Facts} (hf : FactsHold inp P facts) {t : Nat}
    {s : Juris} (h : onlyState facts t = some s) : stAt inp P t = s := by
  simp only [onlyState] at h
  have hq := List.find?_some h
  simp only [beq_iff_eq] at hq
  have := mem_maskOf hf t
  rw [hq, testBit_bit] at this
  exact this.symm

/-! ## Wages -/

theorem workingAt_sound {inp : CaseInput} {P : Plan} {facts : Facts} (hf : FactsHold inp P facts)
    (y : YearInput) (t : Nat) (b : Bool) (h : workingAt inp facts y t = some b) :
    b = !(y.wagesTied && stAt inp P t != inp.home) := by
  simp only [workingAt] at h
  by_cases hw : y.wagesTied = true
  · simp only [hw, Bool.not_true, Bool.false_eq_true, ite_false] at h
    have hmem := mem_maskOf hf t
    by_cases h1 : (maskOf facts t == bit inp.home) = true
    · simp only [h1, ite_true, Option.some.injEq] at h
      simp only [beq_iff_eq] at h1
      rw [h1, testBit_bit] at hmem
      subst h; simp [hw, hmem]
    · simp only [h1, Bool.false_eq_true, ite_false] at h
      by_cases h2 : (maskOf facts t &&& bit inp.home == 0) = true
      · simp only [h2, ite_true, Option.some.injEq] at h
        subst h
        simp only [beq_iff_eq] at h2
        have hne : stAt inp P t ≠ inp.home := by
          intro he
          have := Nat.testBit_and (maskOf facts t) (bit inp.home) (stAt inp P t).idx
          rw [h2, Nat.zero_testBit, hmem, he, (testBit_bit inp.home inp.home).mpr rfl] at this
          simp at this
        simp [hw, hne]
      · simp [h2] at h
  · simp only [Bool.not_eq_true] at hw
    simp only [hw, Bool.not_false, ite_true, Option.some.injEq] at h
    subst h; simp [hw]

theorem mapM_some {α β : Type} (f : α → Option β) : ∀ (l : List α) (r : List β), l.mapM f = some r →
    r.length = l.length ∧ ∀ (i : Nat) (hi : i < l.length) (hr : i < r.length), f l[i] = some r[i]
  | [], r, h => by simp at h; subst h; simp
  | a :: l, r, h => by
    simp only [List.mapM_cons, Option.bind_eq_bind, Option.bind_eq_some_iff, Option.pure_def,
      Option.some.injEq] at h
    obtain ⟨b, hb, bs, hbs, rfl⟩ := h
    obtain ⟨hl, hi⟩ := mapM_some f l bs hbs
    refine ⟨by simp [hl], ?_⟩
    intro i h1 h2
    cases i with
    | zero => simpa using hb
    | succ i => simpa using hi i (by simp at h1; omega) (by simp at h2; omega)

theorem workingOf_sound {inp : CaseInput} {P : Plan} {facts : Facts} (hf : FactsHold inp P facts)
    (hlen : P.path.length = inp.years.length) {w : List Bool} (h : workingOf inp facts = some w) :
    w = workingFlags inp P.path := by
  obtain ⟨hl, hi⟩ := mapM_some _ _ _ h
  simp only [List.length_zipIdx] at hl
  apply List.ext_getElem
  · simp [workingFlags, hl, hlen]
  · intro i h1 h2
    have := hi i (by simp; omega) h1
    simp only [List.getElem_zipIdx, Nat.zero_add] at this
    have hb := workingAt_sound hf _ _ _ this
    simp only [workingFlags, List.getElem_map, List.getElem_zip]
    rw [hb]
    have : stAt inp P i = P.path[i] := by
      simp [stAt, List.getD_eq_getElem?_getD, List.getElem?_eq_getElem (show i < P.path.length by omega)]
    rw [this]

/-! ## Moves -/

theorem forced_count_le (F : Nat → Bool) : ∀ (l : List Juris) (h : Juris),
    (∀ t (ht : t < l.length), F t = true → l[t] ≠ (if t = 0 then h else l[t - 1]'(by omega))) →
    ((List.range l.length).filter F).length ≤ countMoves h l
  | [], _, _ => by simp [countMoves]
  | a :: l, h, hF => by
    simp only [List.length_cons, List.range_succ_eq_map, List.filter_cons, countMoves]
    have ih := forced_count_le (fun t => F (t + 1)) l a (by
      intro t ht hFt
      have := hF (t + 1) (by simp; omega) hFt
      simp only [Nat.add_one_ne_zero, ite_false, List.getElem_cons_succ, Nat.add_sub_cancel] at this
      cases t with
      | zero => simpa using this
      | succ t => simpa using this)
    have h0 : F 0 = true → a ≠ h := by
      intro h0; have := hF 0 (by simp) h0; simpa using this
    have e : (List.filter F (List.map Nat.succ (List.range l.length))).length =
        (List.filter (fun t => F (t + 1)) (List.range l.length)).length := by
      rw [List.filter_map, List.length_map]; rfl
    by_cases hf0 : F 0 = true
    · simp only [hf0, ite_true, List.length_cons, e]
      have := h0 hf0
      simp only [show (a == h) = false by simp [this], Bool.false_eq_true, ite_false]
      omega
    · simp only [hf0, Bool.false_eq_true, ite_false, e]
      split <;> omega

theorem forced_sound {inp : CaseInput} {P : Plan} {facts : Facts} (hf : FactsHold inp P facts) (t : Nat)
    (h : forcedMove inp facts t = true) : stAt inp P t ≠ prevAt inp P t := by
  intro he
  simp only [forcedMove, beq_iff_eq] at h
  have h1 := mem_maskOf hf t
  have h2 : (if t = 0 then bit inp.home else maskOf facts (t - 1)).testBit (stAt inp P t).idx = true := by
    by_cases ht : t = 0
    · subst ht; simp only [ite_true]; rw [he]; simp only [prevAt, ite_true]; exact (testBit_bit _ _).mpr rfl
    · simp only [ht, ite_false]; rw [he]; simp only [prevAt, ht, ite_false]; exact mem_maskOf hf (t - 1)
  have := Nat.testBit_and (maskOf facts t) (if t = 0 then bit inp.home else maskOf facts (t - 1))
    (stAt inp P t).idx
  rw [h, Nat.zero_testBit, h1, h2] at this
  simp at this

theorem moves_le {inp : CaseInput} {P : Plan} {facts : Facts} (hf : FactsHold inp P facts)
    (hlen : P.path.length = inp.years.length) :
    ((List.range inp.years.length).filter (forcedMove inp facts)).length ≤ countMoves inp.home P.path := by
  rw [← hlen]
  apply forced_count_le
  intro t ht hF
  have := forced_sound hf t hF
  have e1 : stAt inp P t = P.path[t] := by
    simp [stAt, List.getD_eq_getElem?_getD, List.getElem?_eq_getElem ht]
  rw [e1] at this
  by_cases h0 : t = 0
  · simpa [prevAt, h0] using this
  · have e2 : stAt inp P (t - 1) = P.path[t - 1] := by
      simp [stAt, List.getD_eq_getElem?_getD, List.getElem?_eq_getElem (show t - 1 < P.path.length by omega)]
    simpa [prevAt, h0, e2] using this

/-! ## Spending floors -/

theorem colMin_le (y : YearInput) (mask : Nat) (s : Juris) (hs : mask.testBit s.idx = true) :
    ∀ (l : List Juris) (acc : Option Rat), (s ∈ l ∨ ∃ a, acc = some a ∧ a ≤ (y.stateOf s).col) →
      ∃ c, l.foldl (fun acc s' => if mask.testBit s'.idx then
        (match acc with | none => some (y.stateOf s').col | some c => some (min c (y.stateOf s').col))
        else acc) acc = some c ∧ c ≤ (y.stateOf s).col
  | [], acc, h => by
    rcases h with h | ⟨a, ha, hle⟩
    · simp at h
    · exact ⟨a, by simp [ha], hle⟩
  | s' :: l, acc, h => by
    simp only [List.foldl_cons]
    apply colMin_le y mask s hs l
    rcases h with h | ⟨a, ha, hle⟩
    · rcases List.mem_cons.mp h with h | h
      · subst h
        right
        simp only [hs, ite_true]
        cases acc with
        | none => exact ⟨_, rfl, Rat.le_refl⟩
        | some c => exact ⟨_, rfl, by grind⟩
      · left; exact h
    · right
      split
      · cases acc with
        | none => simp at ha
        | some c =>
          simp only [Option.some.injEq] at ha; subst ha
          exact ⟨_, rfl, by grind⟩
      · exact ⟨a, ha, hle⟩

theorem floor_le {inp : CaseInput} {P : Plan} {facts : Facts} (hf : FactsHold inp P facts) (t : Nat)
    (y : YearInput) (hsp : 0 ≤ y.spending) (hmc : 0 ≤ y.moveCost) :
    floorBound inp facts t y ≤ spendingFloor y (prevAt inp P t) (stAt inp P t) := by
  simp only [floorBound, spendingFloor]
  obtain ⟨c, hc, hle⟩ := colMin_le y (maskOf facts t) (stAt inp P t) (mem_maskOf hf t) Juris.all none
    (Or.inl (Juris.mem_all _))
  simp only [colMin, hc, Option.getD_some]
  have h1 := Rat.mul_le_mul_of_nonneg_left hle hsp
  by_cases hF : forcedMove inp facts t = true
  · have := forced_sound hf t hF
    simp only [hF, ite_true, bne_iff_ne, ne_eq, this, not_false_eq_true]
    grind
  · simp only [hF, Bool.false_eq_true, ite_false]
    split <;> grind

end LeanTax.Cert
