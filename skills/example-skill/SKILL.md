---
name: example-skill
description: Reference skill that demonstrates the ai-toolkit skill pattern. Use it as a template when creating new skills; it performs no real domain task.
version: 0.4.0
dependencies:
  - rules/accuracy.md
  - rules/environment-preflight.md
  - rules/requirements-interview.md
  - rules/input-validation.md
  - rules/output-quality.md
  - rules/uncertainty-handling.md
  - rules/naming-conventions.md
  - templates/document-template.md
---

# Example Skill

This skill shows the structure every toolkit skill should follow. It takes a short request and
produces a Markdown document from a shared template. It contains no domain knowledge.

## Purpose and scope

- **Purpose:** turn a request plus optional source material into one structured document.
- **In scope:** validating inputs, asking for missing information, writing a document from the
  shared template, checking the result.
- **Out of scope:** fetching external data, editing files outside the output location, making
  decisions that belong to the user.

## Inputs

| Input | Required | Description |
|-------|----------|-------------|
| `request` | yes | The task in one or two sentences. |
| `source_material` | no | Text the user supplied. Facts may only come from here. |
| `title` | no | Document title. Defaults to `Untitled result`. |

## Requirements

None. The skill writes a Markdown file and needs no extra tools. Its first step still reports this.

## Steps

1. **Check requirements.** Follow the [environment preflight](_shared/rules/environment-preflight.md).
   This skill lists no capabilities, so report "no extra tools needed" and continue.
2. **Interview the user.** Follow the [requirements interview](_shared/rules/requirements-interview.md).
   Check `request` and `title`. If `request` is missing or too short to act on, ask for it, number the
   questions, and stop. Do not continue until every required input is given.
3. **Validate the request.** Apply [input validation](_shared/rules/input-validation.md).
   Stop at the first blocking problem and report it.
4. **Collect facts.** Use only `source_material` and the request. Apply
   [accuracy](_shared/rules/accuracy.md): every fact needs a traceable origin.
5. **Fill the template.** Use the [document template](_shared/templates/document-template.md).
   Replace every placeholder, keep all `[required]` sections, and remove `[optional]` sections
   that have no content.
6. **Name the output file.** Follow [naming conventions](_shared/rules/naming-conventions.md):
   kebab-case, derived from the title, with a `.md` extension.
7. **Check quality.** Run the checklist below before reporting.

## Error handling and missing data

- **Missing required input:** ask for it in the interview step and wait. Never write "brak" or "nie podano"
  in place of a value, and never produce a partial document.
- **Conflicting source material:** record each conflict in the `Open questions` section. Do not
  choose one version silently.
- **Template not found:** stop and report the path. Never invent a replacement structure.
- **Unsupported request:** say which part is out of scope and what the skill can do instead.

## Expected output

- One Markdown file, `<kebab-case-title>.md`, written to the current working directory unless the user gives a path.
- If the given path does not exist, ask before creating it. Never write into a directory the user did not name.
- The file contains the title, a summary, the details, and open questions when there are any.
- The final chat message gives the file path and a summary of at most three lines.

## Quality checklist

All items must pass before the result is reported:

- [ ] Every `[required]` section is filled with content.
- [ ] No `{{placeholder}}` remains in the document.
- [ ] Every fact can be traced to the request or the source material.
- [ ] Uncertain statements are marked as uncertain.
- [ ] The document follows [output quality](_shared/rules/output-quality.md).
