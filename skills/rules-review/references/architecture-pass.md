# Architecture pass

Read this before step 7 of `SKILL.md`, when the selection has rules in `architecture`. It is the brief for the
sub-agent that checks one architecture rule, and the contract of what it returns.

## When to use a sub-agent

One sub-agent per architecture rule, started in parallel. These rules need a search across the module (all entry
points, all implementations), and their file dumps should not fill the main review. Without a sub-agent tool, run
the same brief yourself, one rule after another, and say in the report that the pass was not independent.

## Brief to send

Fill the angle brackets; send the rule file's full text, not a summary of it.

```text
You check one architecture rule against a code change. Do not change any file.

Repository root: <repo>
Changed files (the diff anchors the review): <files from the selection>
Diff: <path to the diff file, or the git command that produces it>
Rule (follow its "How to check" steps exactly):
<full text of the .rule file>

Line numbers refer to the files as they are in the working tree (the state after the change).
Start from the changed files, then search the repository for every other place the rule's steps name
(entry points, implementations, producers, consumers). Read the code; do not infer from names.

Return only:
1. STATE: PASS, FAIL or N/A, with one sentence of evidence.
2. MATRIX: the table the rule's steps ask for, one row per entry point or implementation, with file:line.
3. FINDINGS: each problem as "file:line - what is wrong - why it breaks the rule", most severe first.
4. OUTSIDE THE DIFF: problems you saw in code the change did not touch, one line each, no judgement of rules
   that were not given to you.
5. NOT CHECKED: what you could not reach (missing module, generated code, another repository).
```

## What to do with the answer

- Check two rows of the matrix yourself (open the file at the line). If a row is wrong, rerun the sub-agent with
  the correction before using any of its findings.
- Every FAIL from the pass goes through the verification step (step 8 of `SKILL.md`) like a checklist FAIL.
- "Outside the diff" items go to the report's observations section, never into the checklist.
