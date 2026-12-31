---
name: check-changes
description: Reviewing code changes, one's own or somebody else's, for real mistakes before a commit or when the user asks for a review.
mode: code
---

1. Get the changes: `git status --short`, then `git diff HEAD`. New files (`??`) are not in it: read each of them. When there is nothing, the work is committed already: use `git show` or `git diff main...HEAD`. When the output is cut, go file by file with `git diff HEAD -- <file>`. Without git, read the files that were changed.
2. For every changed function read all of it, and find who calls it with search_files. Most mistakes sit there, not in the changed line.
3. Look for these, in this order:
   - It does something else than the request, or only a part of it.
   - A caller that was not changed along with it (new argument, other return value, renamed name).
   - Empty, missing, zero, very big or non-English input.
   - Errors that are swallowed, files or connections that stay open.
   - Input from outside that reaches a command, SQL, a path or HTML; passwords and keys in the code.
   - Left-over prints, dead code, tests that were weakened to pass.
4. **Prove each finding** before you name it: the input, and what then happens. What you cannot prove is a question, not a finding.
5. Answer with the findings, worst first: `file:line`, what goes wrong with which input, the fix in one sentence. Say it plainly when there is nothing wrong. No praise, no matters of taste.
