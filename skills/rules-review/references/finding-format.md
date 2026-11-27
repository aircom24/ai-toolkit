# Finding format

Read this before step 8 (the evidence chain is collected there) and again before writing "Znaleziska".

A finding is a card that proves itself: every sentence of "Problem" points at a numbered line of quoted code,
and the quoted code runs from the changed line to the line that produces the effect. A reader checks the
finding without opening the files.

## The card

```markdown
### 🔴 1. <skutek prostym językiem, jedno zdanie>
**Reguła:** <ID> <nazwa> · <CONFIRMED|PLAUSIBLE: co sprawdzić> · <wprowadzone tą zmianą|istniało wcześniej>
**Problem:**
- <zdanie o pierwszym kroku ścieżki> ①
- <zdanie o kolejnym kroku> ②
- <zdanie o linii, która daje skutek> ③

Skutek: <kogo lub co to dotyka i kiedy, jedno zdanie>.

**Ścieżka, przed:**
<one fenced code block, every fragment headed by a `// File.java:line` comment, claim lines marked>

**Po:**
<fenced code block with only the changed places, the same markers saying what happened to each line>
**Dlaczego to naprawia:** <one sentence that refers to the markers>
**Test:** `<test name>`: <what it checks, one sentence>
```

## Evidence chain

- The chain is the ordered list of code locations from the changed (or entry) line to the effect line: the log
  call, the throw, the send, the query, the write. 1 to 4 fragments, each at most about 8 lines; skip
  unrelated lines with `…`.
- Open every file of the chain and copy its lines verbatim. Head each fragment with the file and the line
  number of its first line, as a comment in the language: `// Billing.java:120`, `# sync.py:40`, `-- V12__x.sql:3`.
- Mark each line that carries a claim by appending a circled number comment at the end: `// ①`. Change
  nothing else in the quoted line; never retype code from memory.
- For a missing guard, mark the line that runs without it and say so: `send(event);  // ② no switch checked`.
- The effect line must be in the chain. If you could not open its file, the finding is `PLAUSIBLE` and the
  "Reguła" line names the file to open.

## Problem sentences

- Every bullet of "Problem" ends with the marker of the line it is about. A sentence with no marker is either
  removed or moved to "Niesprawdzone"; it is a claim the code in the card does not show.
- Use the markers in order, ① first. One marker can serve several sentences; every marker is used at least once.
- "Skutek" is the only sentence without a marker: it states the consequence of the chain.

## Before and after

- **Po** shows only the changed places, in the same file-and-line comment format, and keeps the markers of the
  lines it changes or makes unreachable: `// ② flag first`, `// ③ unreachable from this path`.
- Write "Po" only when the fix is concrete and fits the reviewed change. Otherwise write
  `**Po:** brak gotowego kodu: <powód>` (a design decision, another module or repository, a known limitation)
  and drop "Dlaczego to naprawia" and "Test".
- "Dlaczego to naprawia" refers to the markers ("③ is no longer called from this path").
- "Test" names one test and what it asserts; give it only together with "Po".

## Severity and origin

The mark comes from the state, the origin and the rule's `severity` field:

| Mark | When |
|---|---|
| 🔴 | `CONFIRMED`, introduced by the change, rule `blocker` or `major` |
| 🟡 | `CONFIRMED` and present before the change, or introduced but the rule is `minor` |
| ⚪ | `PLAUSIBLE` |

- Origin is "wprowadzone tą zmianą" when the defect itself (the marked effect or missing guard) is on an added
  line of the diff. When the change only adds one more caller of a defect in unchanged code, the origin is
  "istniało wcześniej, zmiana dodaje ścieżkę".
- Order the cards 🔴, 🟡, ⚪; within a mark, by impact.

## Cards per rule

- One FAIL rule may give several cards when its parts differ in origin (the new path and the old paths); the
  checklist keeps one row per rule.
- When parts of one card differ in confidence, the "Reguła" line gives the state per marker:
  `CONFIRMED (①②④) · PLAUSIBLE (③): <co sprawdzić>`; the mark follows the confirmed part.
- "Po" may change code outside the diff only when it reuses the fix of a card for the new code (the same
  decision method); otherwise use "brak gotowego kodu".
- With no PASS or N/A rule, "Bez uwag" says so in one sentence.

## A finding from the architecture pass

The chain shows the entry points that break the rule, one short fragment each, with the missing or different
guard marked. The full matrix stays under "Szczegóły"; the card quotes only the rows that fail.
