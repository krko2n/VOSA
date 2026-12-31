"""Look over the global prompt without starting VOSA: what the models get now, what they would get with every waiting idea, and how long each is.
python tools/prompt-check.py            the texts and their sizes; ends with 1 when something is wrong
A token is counted as 4 characters, which is close enough for English text."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))
import prompt

LIMIT = {"always": 300, "code": 150, "helper": 60}  # tokens with every idea in; Chat gets "always", Code gets "always" and "code"


def main():
    head, parts = prompt.load()
    bad = []
    if not parts:
        bad.append("global-prompt.md is missing or has no header")
    ideas = {i for lines in parts.values() for i, _ in lines if i}
    for p in sorted(head["pending"] - ideas):
        bad.append(f"'{p}' waits for a yes, but no line carries that name")
    for s in parts:
        if s not in LIMIT:
            bad.append(f"the section '{s}' is sent nowhere")
    print(f"Global prompt, version {head.get('version', '?')} of {head.get('date', '?')}. Waiting for a yes: {', '.join(sorted(head['pending'])) or 'nothing'}.")
    for s, most in LIMIT.items():
        now, full = prompt.part(s), prompt.part(s, everything=True)
        print(f"\n== {s}: {len(now) // 4} tokens now, {len(full) // 4} with every idea (limit {most}) ==")
        for idea, text in parts.get(s, []):
            print(f"  {'WAITS ' if idea in head['pending'] else 'sent  '} {('[' + idea + '] ') if idea else ''}{text}")
        if len(full) // 4 > most:
            bad.append(f"'{s}' is {len(full) // 4} tokens with every idea, more than {most}")
    for b in bad:
        print("WRONG:", b)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
