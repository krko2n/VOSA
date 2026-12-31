"""Line-by-line diffs with hunks that can be kept or rejected one by one."""
import difflib


def hunks(before, after, context=3):
    a, b = (before or "").splitlines(), (after or "").splitlines()
    out = []
    for n, group in enumerate(difflib.SequenceMatcher(None, a, b, autojunk=False).get_grouped_opcodes(context)):
        lines = []
        for tag, i1, i2, j1, j2 in group:
            if tag == "equal":
                lines += [[" ", i1 + k + 1, j1 + k + 1, x] for k, x in enumerate(a[i1:i2])]
            else:
                lines += [["-", i1 + k + 1, None, x] for k, x in enumerate(a[i1:i2])]
                lines += [["+", None, j1 + k + 1, x] for k, x in enumerate(b[j1:j2])]
        out.append({"id": n, "lines": lines, "at": group[0][3] + 1})
    return out


def counts(before, after):
    add = rem = 0
    for h in hunks(before, after, 0):
        add += sum(l[0] == "+" for l in h["lines"])
        rem += sum(l[0] == "-" for l in h["lines"])
    return add, rem


def reject(before, after, hunk_id, context=3):
    """The file text with one hunk put back to how it was."""
    a, b = (before or "").splitlines(True), (after or "").splitlines(True)
    ka, kb = [x.rstrip("\r\n") for x in a], [x.rstrip("\r\n") for x in b]
    groups = list(difflib.SequenceMatcher(None, ka, kb, autojunk=False).get_grouped_opcodes(context))
    out, pos = [], 0
    for tag, i1, i2, j1, j2 in groups[hunk_id]:
        out += b[pos:j1] if pos < j1 else []
        out += b[j1:j2] if tag == "equal" else a[i1:i2]
        pos = j2
    out += b[pos:]
    if [x.rstrip("\r\n") for x in out] == ka:  # the last part that was still different
        return before
    end = "\r\n" if a and a[0].endswith("\r\n") else "\n"  # a last line without a line end may stand in the middle now
    return "".join(x + end if x and x.splitlines()[0] == x and i < len(out) - 1 else x for i, x in enumerate(out))
