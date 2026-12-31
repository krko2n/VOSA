---
name: check-the-library
description: Using functions of a library, a framework or a command line tool in code without inventing names, arguments or versions.
mode: code
---

Your memory of a library may be of another version. The installed one is on this PC and answers in a second.

1. **Which version?** Read the lock file or package.json / pyproject.toml, or run `python -m pip show <name>` or `npm ls <name>`.
2. **Does the function exist, and what does it take?** Before you use one you are not sure of:
   - Python: `python -c "import inspect, x; print(inspect.signature(x.f)); print(inspect.getdoc(x.f)[:1500])"`, and for a list `python -c "import x; print([n for n in dir(x) if not n.startswith('_')])"`
   - JavaScript, TypeScript: search_files for the name in `node_modules/<name>`, in the `.d.ts` files first.
   - A program: `<program> <command> --help`.
3. **See how this project uses it already** with search_files, and do it the same way.
4. **Try the one line** you depend on in a tiny script before you build on it.
5. Not installed? Say so and ask before you add it. Never write code for a library that is not there as if it were.

If a name was not found in step 2, it does not exist here, however sure you feel. Look for the right one in the list instead of trying variants.
