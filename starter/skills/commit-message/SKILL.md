---
name: commit-message
description: Writing a git commit message, a pull request text or a changelog entry from the actual changes.
mode: code
disable-model-invocation: true
---

1. Read `git diff --staged` (or `git diff` when nothing is staged) and `git log --oneline -10`. Run `git status --short` too: a new file (`??`) is in no diff, so read it. Write in the language and the style of the messages that are there.
2. First line: at most 70 characters, what the change does for the program, as an order ("Keep the cart after a reload"). No full stop, no "various fixes".
3. If the reason is not plain from the first line: an empty line, then why it was needed and what is different now, in one to four sentences. Not a list of files.
4. Two unrelated changes are two commits. Say so and propose the split.
5. For a pull request add: how it was checked, only what really ran; and what the reader should look at closely.

Commit only if the user asked for it. Never add files that hold passwords or keys.
