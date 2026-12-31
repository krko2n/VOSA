"""Line-by-line diffs with hunks that can be kept or rejected one by one."""
import bisect
import difflib
import hashlib
from collections import Counter, OrderedDict

HEAVY = 60_000  # pairs of equal lines a comparison may have to look at; a file with many equal lines (braces, empty lines, data) has millions, and that took seconds to minutes
_seen = OrderedDict()  # the last comparisons: the review asks for all changed files again after each single change


def _blocks(a, b, i, j, out):
    """Equal pieces of a and b as (place in a, place in b, lines), added to out in their order. i, j: where these two pieces begin in their files."""
    n, most = 0, min(len(a), len(b))
    while n < most and a[n] == b[n]:
        n += 1
    if n:
        out.append((i, j, n))
        a, b, i, j, most = a[n:], b[n:], i + n, j + n, most - n
    n = 0
    while n < most and a[-1 - n] == b[-1 - n]:
        n += 1
    end = (i + len(a) - n, j + len(b) - n, n)
    if n:
        a, b = a[:-n], b[:-n]
    if a and b:
        ca, cb = Counter(a), Counter(b)
        if sum(k * cb[x] for x, k in ca.items()) <= HEAVY:
            out += [(i + x, j + y, k) for x, y, k in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks() if k]
        elif at := _anchors(a, b, ca, cb):  # lines that both have exactly once divide the work into small pieces
            x = y = 0
            for p, q in at:
                _blocks(a[x:p], b[y:q], i + x, j + y, out)
                out.append((i + p, j + q, 1))
                x, y = p + 1, q + 1
            _blocks(a[x:], b[y:], i + x, j + y, out)
        elif len(b) >= 200 and sum(k * cb[x] for x, k in ca.items() if cb[x] <= len(b) // 100 + 1) <= HEAVY and (found := [
                (i + x, j + y, k) for x, y, k in difflib.SequenceMatcher(None, a, b).get_matching_blocks() if k]):  # difflib leaves out what fills more than 1% of the lines
            out += found
        else:  # thousands of nearly equal lines: only lines in the same place are compared, which is at once
            at = -1
            for x in range(min(len(a), len(b)) + 1):
                if x < len(a) and x < len(b) and a[x] == b[x]:
                    at = x if at < 0 else at
                elif at >= 0:
                    out.append((i + at, j + at, x - at))
                    at = -1
    if n:
        out.append(end)


def _anchors(a, b, ca, cb):
    """The longest row of lines that stand exactly once in both, in the same order in both."""
    at = {x: q for q, x in enumerate(b) if cb[x] == 1 and ca[x] == 1}
    tops, ends, before, pairs = [], [], [], [(p, at[x]) for p, x in enumerate(a) if x in at]
    for n, (_, q) in enumerate(pairs):
        k = bisect.bisect_left(tops, q)
        before.append(ends[k - 1] if k else -1)
        tops[k:k + 1], ends[k:k + 1] = [q], [n]
    out, n = [], ends[-1] if ends else -1
    while n >= 0:
        out.append(pairs[n])
        n = before[n]
    return out[::-1]


def _groups(a, b, context):
    """What difflib calls grouped opcodes, also for big files in milliseconds."""
    h = hashlib.blake2b(digest_size=16)
    for x in a, b:
        h.update(f"{len(x)}\n".encode() + "\n".join(x).encode("utf8", "surrogatepass"))
    key = h.digest()
    ops = _seen.pop(key, None)  # taken out and put in again: the oldest is always at the front. None at the end would mean that another thread took it, then it is made twice
    if ops is None:
        found, ops, i, j = [], [], 0, 0
        _blocks(a, b, 0, 0, found)
        for x, y, n in [*found, (len(a), len(b), 0)]:
            if i < x or j < y:
                ops.append(("replace" if i < x and j < y else "delete" if i < x else "insert", i, x, j, y))
            if n and ops and ops[-1][0] == "equal":
                ops[-1] = ("equal", ops[-1][1], x + n, ops[-1][3], y + n)
            elif n:
                ops.append(("equal", x, x + n, y, y + n))
            i, j = x + n, y + n
    _seen[key] = ops
    if len(_seen) > 200:
        try:
            _seen.popitem(last=False)
        except KeyError:
            pass
    m = difflib.SequenceMatcher(None, "", "")
    m.opcodes = list(ops)  # difflib shortens the first and the last entry of its list to the context asked for: ours has to stay whole for the next question
    return m.get_grouped_opcodes(context)


def hunks(before, after, context=3):
    a, b = (before or "").splitlines(), (after or "").splitlines()
    out = []
    for n, group in enumerate(_groups(a, b, context)):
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
    ops = [o for g in _groups((before or "").splitlines(), (after or "").splitlines(), 0) for o in g if o[0] != "equal"]
    return sum(o[4] - o[3] for o in ops), sum(o[2] - o[1] for o in ops)


def reject(before, after, hunk_id, context=3):
    """The file text with one hunk put back to how it was."""
    a, b = (before or "").splitlines(True), (after or "").splitlines(True)
    ka, kb = [x.rstrip("\r\n") for x in a], [x.rstrip("\r\n") for x in b]
    groups = list(_groups(ka, kb, context))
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
