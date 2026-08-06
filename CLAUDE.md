# CLAUDE.md

## 1. Think First
Before coding: state assumptions explicitly. If uncertain, ask.
If multiple interpretations exist, present them — don't pick silently.
If a simpler approach exists, say so.
If something is unclear, stop and ask.

## 2. Simplicity First
Minimum code that solves the problem. No speculative features, abstractions, or config.
No error handling for impossible scenarios.
If it could be shorter, rewrite it.

## 3. Surgical Changes
Touch only what you must. Don't refactor or "improve" unrelated code.
Match existing style even if you'd do it differently.
Remove imports/vars YOUR changes made unused. Don't remove pre-existing dead code — mention it instead.

### Comments
Docstrings: 1-3 lines, only when logic is genuinely non-obvious.
No restating what code already shows.

## 4. Goal-Driven Execution
Turn tasks into verifiable goals (e.g. "fix the bug" → "write a failing test, then make it pass").
For multi-step tasks, state a brief plan: step → verify, step → verify.
