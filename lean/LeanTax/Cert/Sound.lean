import LeanTax.Cert.Sound1
/-!
# Soundness, part 2: a successful `checkTree` implies global optimality

`optimal_of_check : tb.valid inp = true → checkTree inp tb (.tw W) [] [] T = true →
  ∀ P, legal inp P = true → terminalWealth inp P ≤ W`
-/
namespace LeanTax.Cert
open LeanTax

theorem foldlM_inv {α β : Type} (Pr : β → Prop) (f : β → α → Option β) :
    ∀ (l : List α) (b b' : β), (∀ b a b', a ∈ l → Pr b → f b a = some b' → Pr b') → Pr b →
      l.foldlM f b = some b' → Pr b'
  | [], b, b', _, hb, h => by simp at h; subst h; exact hb
  | a :: l, b, b', hf, hb, h => by
    simp only [List.foldlM_cons, Option.bind_eq_bind, Option.bind_eq_some_iff] at h
    obtain ⟨b1, h1, h2⟩ := h
    exact foldlM_inv Pr f l b1 b' (fun b a b' ha => hf b a b' (List.mem_cons_of_mem _ ha))
      (hf b a b1 List.mem_cons_self hb h1) h2

/-- Invariant of the running combination. -/
def Inv (V : Nat → Rat) (st : Acc × Rat) : Prop := Acc.dot fuel st.1 V ≤ st.2

theorem walk_sound (o : Nat) (link : Option (List Nat)) (facts : Facts) (sp : Nat) (V : Nat → Rat) :
    ∀ (ops : List Op) (i : Nat) (ms : Mults) (acc acc' : Acc) (r r' : Rat),
    (∀ (n : Nat) (hn : n < ops.length) (kind : Nat) (row : Row),
        opRow o link (i + n) (regOf facts sp (i + n)) ops[n] kind = some row → row.holds V) →
    Acc.dot fuel acc V ≤ r →
    walk o link facts sp ops i ms acc r = some (acc', r') → Acc.dot fuel acc' V ≤ r'
  | [], i, ms, acc, acc', r, r', _, hinv, h => by
    simp only [walk] at h
    split at h
    · simp only [Option.some.injEq, Prod.mk.injEq] at h; obtain ⟨rfl, rfl⟩ := h; exact hinv
    · simp at h
  | op :: ops, i, ms, acc, acc', r, r', hrows, hinv, h => by
    simp only [walk] at h
    split at h
    · rename_i a b heq
      have h1 : Inv V (a, b) := by
        apply foldlM_inv (Inv V) _ _ (acc, r) (a, b) _ hinv heq
        intro st e st' _ hst hstep
        obtain ⟨acc0, r0⟩ := st
        obtain ⟨_, kind, mu⟩ := e
        simp only [Option.bind_eq_some_iff] at hstep
        obtain ⟨row, hrow, hadd⟩ := hstep
        obtain ⟨acc1, r1⟩ := st'
        exact addRow_sound V acc0 r0 mu row acc1 r1 hadd
          (hrows 0 (by simp) kind row (by simpa using hrow)) hst
      apply walk_sound o link facts sp V ops (i + 1) _ a acc' b r' _ h1 h
      intro n hn kind row hr
      have := hrows (n + 1) (by simp; omega) kind row
      simp only [List.getElem_cons_succ] at this
      apply this
      rw [show i + (n + 1) = i + 1 + n by omega]; exact hr
    · simp at h

/-! ## Tables -/

theorem evalAll_congr {p q : Program} (h : p.ops = q.ops) (A : List Rat) : p.evalAll A = q.evalAll A := by
  simp [Program.evalAll, h]

theorem progMatch_eq {p q : Program} (h : progMatch p q = true) :
    p.ops = q.ops ∧ p.obj = q.obj ∧ p.cons = q.cons := by
  simp only [progMatch, Bool.and_eq_true, beq_iff_eq] at h
  exact ⟨h.1.1.1, h.1.1.2, h.1.2⟩

structure HouseFacts (inp : CaseInput) (w : List Bool) (prog : Program) (hs : List YearHandles) : Prop where
  opsEq : (buildProgram inp w).1.ops = prog.ops
  objEq : (buildProgram inp w).1.obj = prog.obj
  consEq : (buildProgram inp w).1.cons = prog.cons
  hsEq : (buildProgram inp w).2 = hs
  wf : prog.wf = true
  len : prog.ops.length ≤ stateBase
  hslen : hs.length = inp.years.length
  handles : ∀ h ∈ hs, h.spend < prog.ops.length ∧ h.taxPaid < prog.ops.length ∧ ∀ m ∈ h.inputs, m < prog.ops.length

theorem house_ok {inp : CaseInput} {tb : Tables} (hval : tb.valid inp = true) {w : List Bool}
    {prog : Program} {hs : List YearHandles} (h : tb.findHouse w = some (prog, hs)) :
    HouseFacts inp w prog hs := by
  simp only [Tables.findHouse, Option.map_eq_some_iff] at h
  obtain ⟨e, he, he2⟩ := h
  have hm := List.mem_of_find?_eq_some he
  have hw := List.find?_some he
  simp only [beq_iff_eq] at hw
  simp only [Tables.valid, Bool.and_eq_true, List.all_eq_true] at hval
  have hok := hval.1.1 e hm
  obtain ⟨w', prog', hs'⟩ := e
  simp only at hw he2; subst hw
  simp only [Prod.mk.injEq] at he2; obtain ⟨rfl, rfl⟩ := he2
  simp only [houseOk, Bool.and_eq_true, beq_iff_eq, decide_eq_true_eq, List.all_eq_true] at hok
  obtain ⟨⟨⟨⟨⟨hpm, hhs⟩, hwf⟩, hlen⟩, hsl⟩, hh⟩ := hok
  obtain ⟨h1, h2, h3⟩ := progMatch_eq hpm
  refine ⟨h1, h2, h3, hhs, hwf, hlen, hsl, ?_⟩
  intro h hm'
  have := hh h hm'
  exact ⟨this.1.1, this.1.2, fun m hm => by simpa using this.2 m hm⟩

theorem state_ok {inp : CaseInput} {tb : Tables} (hval : tb.valid inp = true) {t : Nat} {s : Juris}
    {sp : Program} (h : tb.findState t s = some sp) :
    ∃ y, inp.years[t]? = some y ∧ (stateProgram y s).ops = sp.ops ∧ (stateProgram y s).obj = sp.obj ∧
      sp.wf = true ∧ sp.ops.length ≤ stateStride := by
  simp only [Tables.findState, Option.map_eq_some_iff] at h
  obtain ⟨e, he, he2⟩ := h
  have hm := List.mem_of_find?_eq_some he
  have hw := List.find?_some he
  simp only [Bool.and_eq_true, beq_iff_eq] at hw
  simp only [Tables.valid, Bool.and_eq_true, List.all_eq_true] at hval
  have hok := hval.2 e hm
  obtain ⟨⟨t', s'⟩, sp'⟩ := e
  simp only at hw he2; obtain ⟨rfl, rfl⟩ := hw; subst he2
  simp only [stateOk] at hok
  split at hok
  · rename_i y hy
    simp only [Bool.and_eq_true, decide_eq_true_eq] at hok
    obtain ⟨⟨hpm, hwf⟩, hlen⟩ := hok
    obtain ⟨h1, h2, _⟩ := progMatch_eq hpm
    exact ⟨y, hy, h1, h2, hwf, hlen⟩
  · simp at hok

theorem years_nonneg {inp : CaseInput} {tb : Tables} (hval : tb.valid inp = true) (y : YearInput)
    (hy : y ∈ inp.years) : 0 ≤ y.spending ∧ 0 ≤ y.moveCost := by
  simp only [Tables.valid, Bool.and_eq_true, List.all_eq_true] at hval
  have := hval.1.2 y hy
  simpa using this

/-! ## Unpacking `legal` -/

structure LegalFacts (inp : CaseInput) (P : Plan) : Prop where
  pathlen : P.path.length = inp.years.length
  moves : countMoves inp.home P.path ≤ inp.maxMoves
  amounts : ∀ a ∈ P.amounts, 0 ≤ a
  cons : ∀ c ∈ (program inp P).1.cons, 0 ≤ getV (hv inp P) c
  years : ∀ t (ht : t < inp.years.length) (h : YearHandles), (program inp P).2[t]? = some h →
    spendingFloor (yAt inp t) (prevAt inp P t) (stAt inp P t) ≤ getV (hv inp P) h.spend ∧
    stateLiability (yAt inp t) (stAt inp P t) (xsAt inp P t) ≤ getV (hv inp P) h.taxPaid

theorem legal_facts {inp : CaseInput} {P : Plan} (h : legal inp P = true) : LegalFacts inp P := by
  simp only [legal, Bool.and_eq_true, decide_eq_true_eq, List.all_eq_true] at h
  obtain ⟨⟨⟨hshape, hmoves⟩, hamts⟩, hrest⟩ := h
  have hpl : P.path.length = inp.years.length := by
    simp only [Plan.shapeOk, Bool.and_eq_true, beq_iff_eq] at hshape
    simp [Plan.path, hshape.1]
  rcases hp : program inp P with ⟨prog, hs⟩
  simp only [hp, Bool.and_eq_true, List.all_eq_true, decide_eq_true_eq] at hrest
  have hhv : hv inp P = prog.evalAll P.amounts := by simp [hv, hp]
  refine ⟨hpl, hmoves, fun a ha => by simpa using hamts a ha, ?_, ?_⟩
  · intro c hc; rw [hp] at hc; rw [hhv]; exact hrest.1 c hc
  · intro t ht h hh
    rw [hp] at hh
    simp only at hh
    have htl : t < hs.length := by
      rcases Nat.lt_or_ge t hs.length with h1 | h1
      · exact h1
      · simp [List.getElem?_eq_none h1] at hh
    have hpt : t < P.path.length := by omega
    have hmem := hrest.2 (((stays inp P).zip hs)[t]'(by simp [stays]; omega)) (List.getElem_mem _)
    simp only [stays, List.getElem_zip, Bool.and_eq_true, decide_eq_true_eq] at hmem
    have e1 : hs[t] = h := by simpa [List.getElem?_eq_getElem htl] using hh
    have ey : yAt inp t = inp.years[t] := by
      simp [yAt, List.getD_eq_getElem?_getD, List.getElem?_eq_getElem ht]
    have es : stAt inp P t = P.path[t] := by
      simp [stAt, List.getD_eq_getElem?_getD, List.getElem?_eq_getElem hpt]
    have ep : prevAt inp P t = (inp.home :: P.path)[t]'(by simp; omega) := by
      cases t with
      | zero => simp [prevAt]
      | succ t =>
        simp only [prevAt, Nat.add_one_ne_zero, ite_false, Nat.add_sub_cancel, List.getElem_cons_succ]
        simp [stAt, List.getD_eq_getElem?_getD, List.getElem?_eq_getElem (show t < P.path.length by omega)]
    have ex : xsAt inp P t = h.inputs.map (getV (prog.evalAll P.amounts)) := by
      simp [xsAt, hp, List.getD_eq_getElem?_getD, hh, hhv]
    rw [ey, es, ep, ex, hhv, ← e1]
    exact hmem

/-! ## Leaves -/

theorem stateStep_sound {inp : CaseInput} {tb : Tables} (hval : tb.valid inp = true) {P : Plan}
    {facts : Facts} (hf : FactsHold inp P facts) {w : List Bool} {prog : Program} {hs : List YearHandles}
    (hH : HouseFacts inp w prog hs) (hw : (program inp P).1 = (buildProgram inp w).1 ∧
      (program inp P).2 = (buildProgram inp w).2)
    (st : Acc × Rat) (e : Nat × Mults) (st' : Acc × Rat) (hinv : Inv (Val inp P) st)
    (h : stateStep tb facts hs st e = some st') : Inv (Val inp P) st' := by
  obtain ⟨t, ms⟩ := e
  simp only [stateStep, Option.bind_eq_bind, Option.bind_eq_some_iff] at h
  obtain ⟨s, hs1, sp, hsp, hh, hhh, hwalk⟩ := h
  have hst := onlyState_sound hf hs1
  obtain ⟨y, hy, hops, hobj, hwf, hlen⟩ := state_ok hval hsp
  have hyAt : yAt inp t = y := by simp [yAt, List.getD_eq_getElem?_getD, hy]
  have hspEq : (stateProgram (yAt inp t) (stAt inp P t)).ops = sp.ops := by rw [hyAt, hst, hops]
  have hhAt : ((program inp P).2).getD t default = hh := by
    rw [hw.2, hH.hsEq]; simp [List.getD_eq_getElem?_getD, hhh]
  have hhmem : hh ∈ hs := List.mem_of_getElem? hhh
  obtain ⟨_, _, hin⟩ := hH.handles hh hhmem
  obtain ⟨acc, r⟩ := st
  obtain ⟨acc', r'⟩ := st'
  apply walk_sound (stateOffset t) (some hh.inputs) facts (t + 1) (Val inp P) sp.ops 0 ms acc acc' r r' _ hinv hwalk
  intro n hn kind row hrow
  simp only [Nat.zero_add] at hrow
  have hnS : n < stateStride := by omega
  have hsv : sv inp P t = sp.evalAll (xsAt inp P t) := by
    simp only [sv]; exact evalAll_congr hspEq _
  refine opRow_sound (A := xsAt inp P t) (vals := sv inp P t)
    ⟨Program.wf_refs sp hwf n hn, ?_, ?_, ?_, ?_⟩ kind row hrow
  · intro k hk
    rw [Val_state inp P t k (by omega), hsv]
  · rw [Val_state inp P t n hnS, hsv, Program.getV_evalAll sp hwf _ n hn]
  · intro b hb
    have := regOf_sound hf hb
    simp only [Q.eval] at this
    have e : (stateProgram (yAt inp t) (stAt inp P t)).ops.getD n default = sp.ops[n] := by
      rw [hspEq]; simp [List.getD_eq_getElem?_getD, List.getElem?_eq_getElem hn]
    rw [e] at this; exact this
  · intro j
    simp only [xsAt, hhAt, List.getD_eq_getElem?_getD, List.getElem?_map]
    cases hj : hh.inputs[j]? with
    | none => simp
    | some m =>
      simp only [Option.map_some, Option.getD_some]
      have hm := hin m (List.mem_of_getElem? hj)
      rw [Val_house inp P m (by have := hH.len; omega)]

/-- What a goal says about a plan. -/
def Goal.holds (inp : CaseInput) (P : Plan) : Goal → Prop
  | .tw W => terminalWealth inp P ≤ W
  | .row a d => rowDot a (Val inp P) ≤ d

/-- Every proved lemma in scope holds at the plan's node values. -/
def LemsHold (inp : CaseInput) (P : Plan) (lems : List Row) : Prop := ∀ r ∈ lems, r.holds (Val inp P)

theorem checkLP_sound {inp : CaseInput} {tb : Tables} {g : Goal} {facts : Facts} {lems : List Row} {c : Rat}
    {house : Mults} {states : List (Nat × Mults)} {cons : List (Nat × Rat)} {floors : List (Nat × Rat)}
    {taxes : List (Nat × Rat)} {lm : List (Nat × Rat)} (hval : tb.valid inp = true) {P : Plan}
    (hleg : legal inp P = true) (hf : FactsHold inp P facts) (hl : LemsHold inp P lems)
    (h : checkLP inp tb g facts lems c house states cons floors taxes lm = true) : g.holds inp P := by
  have L := legal_facts hleg
  simp only [checkLP] at h
  split at h
  · simp at h
  · rename_i prog hs hfind
    simp only [Option.bind_eq_bind, Option.bind_eq_some_iff] at hfind
    obtain ⟨w, hwo, hfh⟩ := hfind
    have hH := house_ok hval hfh
    have hwP := workingOf_sound hf L.pathlen hwo
    have hprog : program inp P = buildProgram inp w := by simp [program, hwP]
    have hw : (program inp P).1 = (buildProgram inp w).1 ∧ (program inp P).2 = (buildProgram inp w).2 :=
      ⟨by rw [hprog], by rw [hprog]⟩
    have hhv : hv inp P = prog.evalAll P.amounts := by
      simp only [hv]; rw [hw.1]; exact evalAll_congr hH.opsEq _
    split at h
    · simp at h
    · rename_i acc r hcomb
      simp only [combine, Option.bind_eq_bind, Option.bind_eq_some_iff] at hcomb
      obtain ⟨st1, hwalk, st2, hstates, st3, hcons, st4, hfloors, st5, htaxes, hlems⟩ := hcomb
      -- household rows
      have i1 : Inv (Val inp P) st1 := by
        obtain ⟨a1, r1⟩ := st1
        apply walk_sound 0 none facts 0 (Val inp P) prog.ops 0 house .nil a1 0 r1 _ (by simp [Acc.dot_nil]) hwalk
        intro n hn kind row hrow
        simp only [Nat.zero_add] at hrow
        have hnB : n < stateBase := by have := hH.len; omega
        refine opRow_sound (A := P.amounts) (vals := hv inp P)
          ⟨Program.wf_refs prog hH.wf n hn, ?_, ?_, ?_, ?_⟩ kind row hrow
        · intro k hk; rw [Nat.zero_add, Val_house inp P k (by omega), hhv]
        · rw [Nat.zero_add, Val_house inp P n hnB, hhv, Program.getV_evalAll prog hH.wf _ n hn]
        · intro b hb
          have := regOf_sound hf hb
          simp only [Q.eval] at this
          have e : (program inp P).1.ops.getD n default = prog.ops[n] := by
            rw [hw.1, hH.opsEq]; simp [List.getD_eq_getElem?_getD, List.getElem?_eq_getElem hn]
          rw [e] at this; exact this
        · intro j
          simp only [List.getD_eq_getElem?_getD]
          cases hj : P.amounts[j]? with
          | none => simp
          | some a => simpa using L.amounts a (List.mem_of_getElem? hj)
      -- state programs of known years
      have i2 : Inv (Val inp P) st2 :=
        foldlM_inv _ _ states st1 st2 (fun b e b' _ hb hstep => stateStep_sound hval hf hH hw b e b' hb hstep)
          i1 hstates
      -- requirements of the household program
      have i3 : Inv (Val inp P) st3 := by
        apply foldlM_inv _ _ cons st2 st3 _ i2 hcons
        intro b e b' _ hb hstep
        obtain ⟨pos, mu⟩ := e
        simp only [consStep, Option.bind_eq_bind, Option.bind_eq_some_iff] at hstep
        obtain ⟨k, hk, hadd⟩ := hstep
        obtain ⟨a0, r0⟩ := b; obtain ⟨a1, r1⟩ := b'
        apply addRow_sound _ a0 r0 mu _ a1 r1 hadd _ hb
        have hkmem : k ∈ prog.cons := List.mem_of_getElem? hk
        have hklt : k < prog.ops.length := by
          have := hH.wf
          simp only [Program.wf, Bool.and_eq_true, List.all_eq_true, decide_eq_true_eq] at this
          exact this.2 k hkmem
        have hc := L.cons k (by rw [hw.1, hH.consEq]; exact hkmem)
        simp only [Row.holds, Bool.false_eq_true, ite_false, rowDot_cons, rowDot_nil]
        rw [Val_house inp P k (by have := hH.len; omega)]
        grind
      -- spending floors
      have i4 : Inv (Val inp P) st4 := by
        apply foldlM_inv _ _ floors st3 st4 _ i3 hfloors
        intro b e b' _ hb hstep
        obtain ⟨t, mu⟩ := e
        simp only [floorStep, Option.bind_eq_bind, Option.bind_eq_some_iff] at hstep
        obtain ⟨hh, hhh, y, hy, hadd⟩ := hstep
        obtain ⟨a0, r0⟩ := b; obtain ⟨a1, r1⟩ := b'
        apply addRow_sound _ a0 r0 mu _ a1 r1 hadd _ hb
        have ht : t < inp.years.length := by
          rcases Nat.lt_or_ge t inp.years.length with h1 | h1
          · exact h1
          · simp [List.getElem?_eq_none h1] at hy
        have hhP : (program inp P).2[t]? = some hh := by rw [hw.2, hH.hsEq]; exact hhh
        have hyl := (L.years t ht hh hhP).1
        have hyAt : yAt inp t = y := by simp [yAt, List.getD_eq_getElem?_getD, hy]
        rw [hyAt] at hyl
        obtain ⟨hsp, hmc⟩ := years_nonneg hval y (List.mem_of_getElem? hy)
        have hfl := floor_le hf t y hsp hmc
        obtain ⟨hlt, _, _⟩ := hH.handles hh (List.mem_of_getElem? hhh)
        simp only [Row.holds, Bool.false_eq_true, ite_false, rowDot_cons, rowDot_nil]
        rw [Val_house inp P hh.spend (by have := hH.len; omega)]
        grind
      -- state tax paid ≥ owed
      have i5 : Inv (Val inp P) st5 := by
        apply foldlM_inv _ _ taxes st4 st5 _ i4 htaxes
        intro b e b' _ hb hstep
        obtain ⟨t, mu⟩ := e
        simp only [taxStep, Option.bind_eq_bind, Option.bind_eq_some_iff] at hstep
        obtain ⟨s, hs1, sp, hsp, hh, hhh, hadd⟩ := hstep
        obtain ⟨a0, r0⟩ := b; obtain ⟨a1, r1⟩ := b'
        apply addRow_sound _ a0 r0 mu _ a1 r1 hadd _ hb
        have hst := onlyState_sound hf hs1
        obtain ⟨y, hy, hops, hobj, hwf, hlen⟩ := state_ok hval hsp
        have ht : t < inp.years.length := by
          rcases Nat.lt_or_ge t inp.years.length with h1 | h1
          · exact h1
          · simp [List.getElem?_eq_none h1] at hy
        have hhP : (program inp P).2[t]? = some hh := by rw [hw.2, hH.hsEq]; exact hhh
        have hyl := (L.years t ht hh hhP).2
        have hyAt : yAt inp t = y := by simp [yAt, List.getD_eq_getElem?_getD, hy]
        obtain ⟨_, hlt, _⟩ := hH.handles hh (List.mem_of_getElem? hhh)
        have hobjlt : sp.obj < stateStride := by
          have := hwf
          simp only [Program.wf, Bool.and_eq_true, decide_eq_true_eq] at this
          omega
        simp only [Row.holds, Bool.false_eq_true, ite_false, rowDot_cons, rowDot_nil]
        rw [Val_state inp P t sp.obj hobjlt, Val_house inp P hh.taxPaid (by have := hH.len; omega)]
        have : getV (sv inp P t) sp.obj = stateLiability (yAt inp t) (stAt inp P t) (xsAt inp P t) := by
          simp only [stateLiability, sv]; rw [hyAt, hst, hobj]
        rw [this]
        grind
      -- proved lemmas
      have i6 : Inv (Val inp P) (acc, r) := by
        apply foldlM_inv _ _ lm st5 (acc, r) _ i5 hlems
        intro b e b' _ hb hstep
        obtain ⟨n, mu⟩ := e
        simp only [lemStep, Option.bind_eq_bind, Option.bind_eq_some_iff] at hstep
        obtain ⟨row, hrow, hadd⟩ := hstep
        obtain ⟨a0, r0⟩ := b; obtain ⟨a1, r1⟩ := b'
        exact addRow_sound _ a0 r0 mu _ a1 r1 hadd (hl row (List.mem_of_getElem? hrow)) hb
      -- conclusion
      unfold Inv at i6
      simp only at i6
      cases g with
      | tw W =>
        simp only [goalOk, Bool.and_eq_true, Bool.or_eq_true, beq_iff_eq, decide_eq_true_eq] at h
        obtain ⟨hsingle, hc⟩ := h
        have hdot := Acc.dot_single fuel acc prog.obj c (Val inp P) hsingle
        have hobjlt : prog.obj < stateBase := by
          have := hH.wf
          simp only [Program.wf, Bool.and_eq_true, decide_eq_true_eq] at this
          have := hH.len; omega
        have htw : terminalWealth inp P = Val inp P prog.obj := by
          rw [Val_house inp P _ hobjlt, hhv]
          simp only [terminalWealth]
          rw [hw.1, hH.objEq, evalAll_congr hH.opsEq]
        rw [hdot] at i6
        show terminalWealth inp P ≤ W
        rcases hc with ⟨rfl, hr⟩ | ⟨rfl, hr⟩
        · rw [htw]; grind
        · grind
      | row a d =>
        simp only [goalOk, Bool.and_eq_true, Bool.or_eq_true, beq_iff_eq, decide_eq_true_eq] at h
        obtain ⟨⟨hall, hz⟩, hc⟩ := h
        have h1 := dot_foldl_add (-c) (Val inp P) a acc hall
        rw [Acc.dot_allZero fuel _ (Val inp P) hz] at h1
        show rowDot a (Val inp P) ≤ d
        rcases hc with ⟨rfl, hr⟩ | ⟨rfl, hr⟩ <;> grind

theorem checkLeaf_sound {inp : CaseInput} {tb : Tables} {g : Goal} {facts : Facts} {lems : List Row} (l : Leaf)
    (hval : tb.valid inp = true) {P : Plan} (hleg : legal inp P = true) (hf : FactsHold inp P facts)
    (hl : LemsHold inp P lems) (h : checkLeaf inp tb g facts lems l = true) : g.holds inp P := by
  cases l with
  | lp c house states cons floors taxes lm => exact checkLP_sound hval hleg hf hl h
  | empty =>
    simp only [checkLeaf, List.any_eq_true, List.mem_range, beq_iff_eq] at h
    obtain ⟨t, _, ht⟩ := h
    exact absurd ht (maskOf_ne_zero hf t)
  | moves =>
    have L := legal_facts hleg
    simp only [checkLeaf, decide_eq_true_eq] at h
    have := moves_le hf L.pathlen
    have := L.moves
    exfalso; omega

theorem checkTree_sound {inp : CaseInput} {tb : Tables} (hval : tb.valid inp = true) {P : Plan}
    (hleg : legal inp P = true) : ∀ (T : Tree) (g : Goal) (facts : Facts) (lems : List Row),
      FactsHold inp P facts → LemsHold inp P lems → checkTree inp tb g facts lems T = true → g.holds inp P
  | .leaf l, g, facts, lems, hf, hl, h => checkLeaf_sound l hval hleg hf hl h
  | .split q yes no, g, facts, lems, hf, hl, h => by
    simp only [checkTree, Bool.and_eq_true] at h
    cases hb : Q.eval inp P q
    · apply checkTree_sound hval hleg no g ((q, false) :: facts) lems _ hl h.2
      intro f hfm
      rcases List.mem_cons.mp hfm with rfl | hm
      · exact hb
      · exact hf f hm
    · apply checkTree_sound hval hleg yes g ((q, true) :: facts) lems _ hl h.1
      intro f hfm
      rcases List.mem_cons.mp hfm with rfl | hm
      · exact hb
      · exact hf f hm
  | .lemma a d proof child, g, facts, lems, hf, hl, h => by
    simp only [checkTree, Bool.and_eq_true] at h
    have hp := checkTree_sound hval hleg proof (.row a d) facts lems hf hl h.1
    apply checkTree_sound hval hleg child g facts _ hf _ h.2
    intro r hr
    rcases List.mem_cons.mp hr with rfl | hm
    · simp only [Row.holds, Bool.false_eq_true, ite_false]; exact hp
    · exact hl r hm

/-- **Main soundness theorem.** If the tables are valid and the certificate tree checks, no legal plan has
terminal wealth above `W`. -/
theorem optimal_of_check (inp : CaseInput) (tb : Tables) (W : Rat) (T : Tree) (hval : tb.valid inp = true)
    (hT : checkTree inp tb (.tw W) [] [] T = true) : ∀ P, legal inp P = true → terminalWealth inp P ≤ W :=
  fun _ hleg => checkTree_sound hval hleg T (.tw W) [] [] (fun _ h => by simp at h) (fun _ h => by simp at h) hT

end LeanTax.Cert
