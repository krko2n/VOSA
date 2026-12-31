---
name: find-the-bug
description: Finding the reason for an error, a crash, a failing test or wrong behaviour in code before changing anything. Use it whenever something does not work.
mode: code
---

Never change code before you can say what the reason is.

1. **See it fail.** Run the failing test or command and read the whole message, the last lines first. If there is no way to make it fail yet, write the smallest script that does.
2. **Find the place.** Read the file at the line the message names, then the function that called it. Use search_files for the exact words of the message.
3. **Say the reason in one sentence:** "X happens, because Y is Z at line N." If you cannot, print the values around that line and run it again. Do not guess twice.
4. **Check the reason.** What else would be true if it were right? Look at one such thing.
5. **Fix the reason, not the sign of it.** The smallest change. No try/except that hides the error, no special case for the one input of the test.
6. **Look for the same mistake** in other places with search_files.
7. **Run the failing thing again, then the other tests.** Report only what you saw run.

When two fixes did not help, the reason in step 3 is wrong: undo both and begin again at step 1 with more printing.

Take the prints out at the end. Tell the user the reason, the change, and what you ran.
