"""Look over the global prompt without starting VOSA: what the models get now, what they would get with every waiting idea, and how long each is.
python tools/prompt-check.py            the texts and their sizes; ends with 1 when something is wrong
It reads the file in the program folder, not one that an update brought."""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("VOSA_DATA", tempfile.mkdtemp())  # only looking: VOSA's own data stays untouched
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))
import prompt


def main():
    bad = []
    try:
        head, parts = prompt.check(prompt.FILE.read_text("utf8"))
    except (OSError, ValueError) as e:
        print("WRONG:", e)
        return 1
    ideas = {i for lines in parts.values() for i, _ in lines if i}
    for p in sorted(head["pending"] - ideas):
        bad.append(f"'{p}' waits for a yes, but no line carries that name")
    print(f"Global prompt, version {head['version']} of {head.get('date', '?')}. Waiting for a yes: {', '.join(sorted(head['pending'])) or 'nothing'}.")
    for s, most in prompt.LIMIT.items():
        now, full = prompt.part(s, path=prompt.FILE), prompt.part(s, True, prompt.FILE)
        print(f"\n== {s}: {prompt.tokens(now)} tokens now, {prompt.tokens(full)} with every idea (limit {most}) ==")
        for idea, text in parts.get(s, []):
            print(f"  {'WAITS ' if idea in head['pending'] else 'sent  '} {('[' + idea + '] ') if idea else ''}{text}")
    for b in bad:
        print("WRONG:", b)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
