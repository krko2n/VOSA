"""The tests that need Windows but neither a graphics card nor a big model, for .github/workflows/windows.yml.
cloud-tests.py <part>; NAMES in the environment replaces the list. Failures become notes on the pull request."""
import os
import re
import subprocess
import sys
from pathlib import Path

R = Path(__file__).resolve().parent.parent
# Left out, because this PC lacks what they need: generate-image, model-info, auto, auto-learns (Auto takes the quick model on a weak PC), dev-tools (compilers), scene (Blender), uninvited, studio (ComfyUI),
# desktop-guard (Explorer there does not say which folder it shows), endless-loop, self-check (Git Bash does not start with low rights in a service of GitHub), edges (WebView2 shows nothing on a hidden desktop there).
# jarvis-orb, call (they measure speed), dictation (passes, but takes nine minutes without a card); every other test with a model needs a cleverer one than the tiny one here.
PARTS = {
    "basics": "window panes sandbox edge-window first-start modes-auto modes-manual modes-accept modes-plan modes-yolo protected permissions history preview review parts-ui",
    "features": "chess-page chess-variants-1 browser-guard search-down canvas skills-ui tables import import-odd plugins-odd exact-tables library worktree connectors unlock updates getmodel zz-offline",
    "long": "smooth cues queue rewind comments rules palette board silent-command thinking-room thinks-aloud bash writes-in-circles quick-settings craft "
            "grow question-waits design",
    "jarvis": "jarvis-soul jarvis-orders jarvis-talk jarvis-goodbye jarvis-hands jarvis-game jarvis-words jarvis-wake jarvis-hears jarvis-ears voices hints drawn-in-pieces command-memory thoughts-stay found-again thoughts-go-first same-words-again night-stuck make-room",
    "handling": "attach-kinds attach-odd back-while-compacting by-keyboard chess-edges dialogs guard-words library-page markdown mind-changed mode-midway night-plugins night-sends no-browser notes-and-names odd-files pages-by-keyboard plan-midway plugin-leaves projects-by-hand quick-hands settings-list stopped switched-off unload-while-working",
    "keeping": "as-written back-again build-folder call-cut-off closed-in-the-middle copy-of-chats copy-switched-off damaged-chats damaged-journal damaged-settings files-stay film-cut-off folder-back killed-in-a-command left-running links-and-names many-files model-files other-letter second-thoughts unsaved-text vault-mishaps",
    # with VOSA's own models (.github/workflows/real-model.yml): the tests that the tiny one cannot pass. Left out: compare-small, dashboard, preload (they look at the graphics memory, or at its speed)
    "real-talk": "chat questions output projects read-aloud search-model memory",
    "real-work": "plan-model subagents code agent",
    "real-steer": "progress steer recovery stuck circles",
    "real-skills": "import skills-ui skills-model checker parts-model context browser-model understand",
    "model": "subagents search-model",  # with VOSA's own small model: the tiny one called the reviewer on some PCs of GitHub and not on others
    "engine": "questions "
              "read-state facts-leave pieces-go start-stays thoughts-go-once only-what-is-new jump opened-as-it-begins start-memory start-waits stays-open diff-pieces search-sees stop-command other-file-same-time case-rename case-undo quiet-engine too-long-grows stop-pressed-twice start-trial-stays answer-again-moves",
}


def main():
    part = sys.argv[1]
    names = (os.environ.get("NAMES") or "").split()
    if names and part != "basics":
        print("The named tests run in the part basics.")
        return 0
    log = R / "temp" / "cloud-tests.txt"
    log.parent.mkdir(exist_ok=True)
    rows = []
    with open(log, "w", encoding="utf8") as f:
        p = subprocess.Popen([sys.executable, "-X", "utf8", "-I", "-u", str(R / "tests/run.py"), "=", *(names or PARTS[part].split())], cwd=R, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf8", errors="replace")
        for line in p.stdout:
            f.write(line)
            print(line, end="", flush=True)
            if m := re.match(r"(PASS|FAIL)  (\S.*)", line):
                rows.append(m.groups())
        code = p.wait()
    bad = [t for ok, t in rows if ok == "FAIL"]
    for t in bad:  # at most ten notes per step are shown, so they are collected below too
        print(f"::error title={t.split()[0]}::{t}")
    print(f"::notice title={part}: {len(rows) - len(bad)} of {len(rows)} passed::" + "%0A".join(f"{ok} {t[:260]}" for ok, t in rows))
    if s := os.environ.get("GITHUB_STEP_SUMMARY"):
        Path(s).write_text(f"### {part}: {len(rows) - len(bad)} of {len(rows)} passed\n\n```\n" + "\n".join(f"{ok}  {t}" for ok, t in rows) + "\n```\n", "utf8")
    return code


if __name__ == "__main__":
    sys.exit(main())
