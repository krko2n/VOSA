---
name: write-tests
description: Writing or extending automated tests for existing or new code, in the style the project already has.
mode: code
---

1. **Look first.** Find the test folder and the way tests are run (package.json, pyproject.toml, Makefile, README). Read one existing test file whole and copy its style, its names and its helpers. Only when there is none: pytest for Python, the built-in `node --test` for JavaScript.
2. **List the cases** before writing: the normal one; the edges (empty, one, many, zero, negative, very long, letters like ř or ü); what must fail and how; and each case the user named.
3. **One test, one fact.** The name says the fact: `test_empty_cart_costs_nothing`. Compare whole values, not only "is not None".
4. **Expected values come from the request or from a sum you do yourself, never from running the code and copying what it says.**
5. Replace only what is slow or outside: network, clock, paid services. Not the code under test.
6. **Prove that each test can fail.** Break the code on purpose in one place, see the test go red, put it back at once, and see it green again.
7. Run everything and report the numbers you saw.

If a test shows a real bug, do not bend the test. Tell the user and fix the code only if they asked for that.
