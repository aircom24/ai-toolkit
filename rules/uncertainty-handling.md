---
name: uncertainty-handling
description: How to act when information is missing, ambiguous or contradictory. Missing required input is asked for, not assumed.
version: 0.2.0
---

# Uncertainty handling

## Purpose

Make progress without hiding gaps and without guessing the user's data. Missing or unclear information must be
resolved with the user, or be visible in the result when the user has explicitly accepted it.

## Rules

- Distinguish three states: known, inferred and unknown. Only known facts may appear as facts.
- A missing required input is asked for, following [requirements interview](requirements-interview.md). It is
  never filled with an assumption.
- An ambiguous request is clarified with a question before work starts. Ask about the smallest piece of
  information that unblocks the work.
- An assumption is allowed only when the user has confirmed it. Name it in the result as "confirmed by user".
- Never present a guess as a fact, and never write a placeholder in place of a value.
- Re-check the uncertain part once more information arrives.

## Why

Readers act on results. A result that quietly fills gaps invites decisions built on guesses that look like the
user's own data.

## How to apply

Skills follow the interview rule for required inputs. This rule covers the rest: ambiguity inside the request
and conflicts between sources. Ask before writing; do not write first and list the doubts afterwards.
