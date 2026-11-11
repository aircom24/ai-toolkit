---
name: requirements-interview
description: Mandatory interview with the user before a skill produces output. Required information is asked for, never assumed or filled with placeholders.
version: 0.1.0
---

# Requirements interview

## Purpose

Make a skill ask for what it needs before it works. A result built on guessed or missing input looks
complete but is not what the user asked for.

## Rules

- Before producing any output, check every required input against the request and the source material.
- For each missing required input, ask the user a specific question. Ask all missing questions together in one
  message, numbered, so the user answers once.
- Stop and wait for the answers. Do not produce output while a required input is still missing.
- Never write placeholders such as "brak", "nie podano", "n/a", "TBD" or "unknown" in place of a required value.
  A required value is either given by the user or still being asked.
- Optional inputs: ask once, in the same message, and say they can be skipped. Leave a section out when the user
  skips it. Do not write "not provided" in its place.
- Do not infer a required value from the skill's own knowledge or from typical examples. Propose a default only as
  a question, for example "Use 180 °C? (yes / other value)", and use it only after the user confirms.
- If an answer contradicts the source material, ask which one is correct. Do not choose one silently.
- When the user says "you decide" or similar, record the choice you made in the output and name it as the user's
  delegated decision, so it can be changed later.
- Stop the interview after one round when the user refuses to answer a required question. Report which required
  input is missing and do not produce output.

## Why

A skill that accepts missing input and fills gaps turns guesses into output that is presented as the user's
data. Asking first costs one message; a wrong result costs trust and rework.

## How to apply

Place the interview step before any work step in the skill. List the required inputs and their questions in the
skill's `Inputs` section. The interview step is the first step of the skill, and no later step may run before it
is complete.
