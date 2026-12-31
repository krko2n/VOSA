---
name: read-a-project
description: Getting to know an unfamiliar code project and explaining how it is built, where something happens, or how to run it.
mode: code
---

1. list_files first, so that you do not guess names. Then read README and the file that names the parts (package.json, pyproject.toml, *.csproj, go.mod, Cargo.toml).
2. Find where it starts: `main`, `index`, `app`, the scripts in package.json, the routes of a server.
3. Follow **one** real path from there to the end, for example one request or one button, and read each file on the way. This tells more than reading folder by folder.
4. Use search_files for names instead of reading big files whole.

Answer in this order, short:
- What it does, in one sentence.
- How to run it and its tests. Say whether you tried it.
- The 3 to 8 parts that matter: file, and what it is for.
- The path you followed, step by step, with `file:line`.
- What surprised you or looks risky.

Every statement about the code needs a file you have read. What you conclude only from a name, call a guess. To let a later session know it, offer to write the useful part into AGENTS.md.
