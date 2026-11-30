# Expert matching — criteria, display, and examples

How Niyasaathi decides which coaches/counsellors to show, how scores are
coloured, and what happens when someone writes something broad.

This is the product view. Implementation lives in `niya_triage/classifier.py`,
`niya_triage/matching.py`, `niya_triage/clarify.py`, and
`data/experts_niya.json`.

---

## 1. End-to-end flow

```
Person writes what is going on
        │
        ▼
Safety check (crisis → emergency guidance, no booking shortlist)
        │
        ▼
Is the wording too broad?  ──yes──► Clarifying options (pick one)
        │ no / after clarify              │
        ▼                                 ▼
Classify into a problem category ◄────────┘
        │
        ▼
Hard gates (active, capacity, qualifications, client type…)
        │
        ▼
Score every eligible expert (0–100%)
        │
        ▼
Hide weak matches internally, show the rest ranked with Strong fit / Fair fit labels (never show %)
```

---

## 2. What expertise looks like on an expert

Each expert has two expertise signals (set from their profile / admin):

| Field | Meaning | Example |
| --- | --- | --- |
| **Category experience** | Strength `0–1` on taxonomy categories | `manager_conflict: 0.95` |
| **Capabilities** | Skill tags the category may require | `workplace_coaching`, `leadership_conflict`, `couples_therapy` |

Also used in scoring (soft preferences, not hard filters unless noted):

- Languages, country context, diaspora background  
- Timezone / availability  
- Past outcomes (satisfaction, completion…), moderated until enough sessions  
- Client types served (`student` / `professional` / `couple`) — **hard gate**  
- Clinical / crisis / escalation flags — **hard gate** when the case needs them  

**Price never affects ranking.**

### Current NIYA experts (summary)

| Expert | Best for | Key capabilities |
| --- | --- | --- |
| **Jayashree Venkataraman** | Leadership, workplace conflict, performance | `workplace_coaching`, `leadership_conflict` |
| **Nidhi Lal** | EI, leadership, workplace relationships | `workplace_coaching`, `leadership_conflict` |
| **Yashaswini Devanathan** | Stress, burnout, anxiety, students | `workplace_coaching` (stress), clinical tags — **no** `leadership_conflict` |
| **Venkataramen Janaki** | Clinical depth, couples/family, crisis-capable | `couples_therapy`, clinical + `workplace_coaching` — **no** `leadership_conflict` |

Full structured mapping: `data/experts_niya.json`.

---

## 3. How a case is classified

Free text is scored against phrase lists per category (e.g. “my manager”,
“workplace conflict”, “my partner”). Result:

- **Primary category** (winner)  
- Optional **secondaries**  
- **Confidence** (how sure we are)  
- **Pathway** (e.g. workplace relational, relationship support)

If confidence is low or the wording is vague (e.g. only “relationship
issues”), the person is asked a short clarifying question **before** the
shortlist is shown. Choosing an option appends a clearer sentence and triage
runs again.

### Clarifying prompts (examples)

| If they write something like… | We ask… | Options include… |
| --- | --- | --- |
| “relationship issues” (no partner/family detail) | What kind of relationship? | Partner/spouse · Family · Friends · People at work · Loneliness |
| Broad work wording | What about work feels hardest? | Conflict with manager/team · Performance/burnout · Career change |
| Broad “stress” + low confidence | Where is the stress coming from? | Work/studies · Home/family · Anxiety · Sleep/routine |
| Very low confidence + vague default | Which is closest? | Work · Relationship/family · Mood/anxiety · Loneliness · Grief |

They can also **skip** and see matches on the original text.

---

## 4. Scoring formula (MatchScore)

After hard gates, each eligible expert gets:

| Factor | Weight | What it measures |
| --- | --- | --- |
| Problem fit | **30%** | Category experience + required/preferred capabilities |
| Availability | **20%** | How soon they are free vs pathway SLA + capacity |
| Language fit | **15%** | Shared preferred language |
| Cultural fit | **15%** | Country / diaspora / cultural tags |
| Timezone fit | **10%** | Overlap with the person’s day |
| Historical outcome | **10%** | Past ratings (shrunk until enough sessions) |

### Problem fit (the expertise core)

```
45% × experience on the primary category
30% × fraction of required capabilities held
15% × fraction of preferred capabilities held
10% × average experience on secondary categories
```

Missing a **required** capability does **not** remove someone; it lowers problem
fit and is noted. Hard gates (e.g. crisis training on a safety case) do remove
people.

---

## 5. What the person sees on screen

Scores are computed internally. **Users never see a percentage** — not on cards,
not in legends, not in empty-state copy.

| Internal score | Label shown | Colour | Shown? |
| --- | --- | --- | --- |
| **Above 75%** | Strong fit | Green | Yes |
| **50% – 75%** | Fair fit | Orange | Yes |
| **Below 50%** | — | — | **Not shown** |

Each card shows:

- Name, credentials, strengths  
- **Strong fit** or **Fair fit** pill (no number)  
- “Closest match” on the top-ranked person  
- Languages, timezone, years of experience  
- Session fee (display only; not used in ranking)  
- Button to see that expert’s times  

If nobody clears the internal floor, we say we could not find a close enough fit
and invite them to rephrase or wait for the team.

---

## 6. Worked examples

### Example A — Workplace conflict

**Person writes:**  
`I want to talk about workplace conflicts`

**Classification**

| Field | Value |
| --- | --- |
| Primary | `manager_conflict` — Manager and workplace conflict |
| Secondary | `work_performance_pressure` |
| Required capabilities | `workplace_coaching`, `leadership_conflict` |
| Pathway | Workplace relationships and conflict |

**Ranking (real experts)**

| Rank | Expert | Label shown | Why |
| --- | --- | --- | --- |
| 1 | **Jayashree Venkataraman** | Strong fit | Highest conflict experience; both required tags |
| 2 | **Nidhi Lal** | Strong fit | Same tags; slightly lower conflict score / availability |
| 3 | Yashaswini Devanathan | Fair fit | Workplace stress yes; **missing** `leadership_conflict` |
| 4 | Venkataramen Janaki | Fair fit | Clinical workplace stress; **missing** `leadership_conflict` |

**What displays:** all four (all clear the internal floor), Jayashree first with green “Strong fit” + “Closest match”.

---

### Example B — Broad “relationship issues”

**Person writes:**  
`I want to talk about relationship issues`

**What happens first (clarify)**  
Wording is broad → screen asks:

> What kind of relationship is this about?

They choose: **My partner, spouse, or romantic relationship**

Engine appends clarifying text, e.g.  
`… Specifically with my partner or marriage.`

**After clarify — classification**

| Field | Value |
| --- | --- |
| Primary | `relationship_conflict` |
| Required capability | `couples_therapy` |

**Ranking**

| Rank | Expert | Label shown | Why |
| --- | --- | --- | --- |
| 1 | **Venkataramen Janaki** | Strong fit | Only expert with `couples_therapy` + high relationship experience |
| 2–4 | Others | Fair fit or hidden | Missing `couples_therapy` |

**What displays:** Janaki first (Strong fit). Others only if they clear the internal floor.

**If they had written clearly from the start**  
(`I am having relationship problems with my partner`) → no clarify step; same
category and Janaki still first.

---

### Example C — Vague stress (illustrative)

**Person writes:**  
`I am so stressed`

→ Clarifying options (work / home / anxiety / sleep)  
→ After “Work or studies”, classification leans toward work/academic pressure  
→ Shortlist labelled Strong fit / Fair fit (no percentages)  

---

## 7. What is *not* used

- Gender matching (not in the model)  
- Price / fee in ranking  
- Marketing “focus area” labels alone — matching uses **category experience + capabilities** on the Niyasaathi taxonomy  

---

## 8. Where to change things

| Change | Where |
| --- | --- |
| Expert strengths / tags | Admin counsellor form, or `data/experts_niya.json` + `scripts/upsert_experts.py` |
| Score weights | `niya_triage/config.py` → `MATCH_WEIGHTS` |
| Hide below 50% | `niya_triage/clarify.py` → `DISPLAY_MIN_MATCH_SCORE` |
| Clarifying questions | `niya_triage/clarify.py` |
| Category phrases / required tags | `niya_triage/taxonomy.py` |
| Colour UI | `webapp/templates/result.html`, `webapp/static/app.css` |

---

## 9. Quick demo commands

```powershell
cd D:\Niya.life\niyasourcecode\niya-triage-engine

# Workplace conflict ranking against real experts
python scripts\demo_workplace_conflict.py

# Free-text try (full roster file by default)
python scripts\try.py "I want to talk about workplace conflicts" --user professional
```
