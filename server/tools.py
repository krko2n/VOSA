"""The tools a model can call. Each one becomes a guarded action; nothing here runs before the guard said yes."""
import craft
from paths import DEV


def fn(name, desc, props, required=None):
    """Every word here is read by the model before each first answer, so what a name already says is not said again."""
    return {"type": "function", "function": {"name": name, "description": desc, "parameters": {
        "type": "object", "properties": props, "required": required if required is not None else list(props)}}}


S = lambda d="": {"type": "string", **({"description": d} if d else {})}
I = lambda d: {"type": "integer", "description": d}

FILES = [
    fn("list_files", "List files in a folder of the working folder.", {"path": S("'.' is the working folder")}),
    fn("read_file", "Read a text file, PDF, Word, Excel or PowerPoint file.", {"path": S(), "start": I("first line, from 1"), "lines": I("at most 400")}, ["path"]),
    fn("search_files", "Find text in the files of the working folder.", {"text": S()}),
    fn("write_file", "Create a file or replace its whole content.", {"path": S(), "content": S()}),
    fn("edit_file", "Replace one exact piece of text in a file. The old text must occur exactly once.",
       {"path": S(), "old_text": S(), "new_text": S()}),
    fn("delete_file", "Delete a file or folder.", {"path": S()}),
]
_run = lambda words: [fn("run_command", words + " Python, Node, npm, git and rg are available. For a server that keeps running set background to true.",
                         {"command": S(), "background": {"type": "boolean"}, "seconds": I("stop it when it shows nothing for so long; 120 when not given")}, ["command"])]
COMMANDS = _run("Run a Windows cmd command in the working folder and get its output.")
# only for coding: in ordinary chats these words made models write files instead of answering (23 Dec 2026, tests dashboard and parts-model). Which shell a command needs is seen from the command itself.
BASH = _run("Run a bash command in the working folder (Git Bash on Windows) and get its output with the exit code. Several lines are fine; try code with python - <<'EOF' or node - <<'EOF', not with -c or -e."
            + (" Also installed: gcc and clang (C, C++), cmake, go, cargo, java, mvn, dotnet, php, tsc, eslint, prettier, vitest, pytest, ruff, mypy, sqlite3, jq, pandoc." if (DEV / "tools.json").exists() else ""))
MEMORY = [
    fn("remember", "Save one short fact for later. Use scope 'global' only for lasting facts about the user that matter in every chat.",
       {"text": S("one sentence"), "scope": {"type": "string", "enum": ["chat", "global"]}}),
    fn("search_chats", "Search the user's other chats. Use it when the user says they mentioned something elsewhere.",
       {"words": S()}),
]
PLAN = [fn("update_plan", "Show the plan as a checklist. Send the whole list each time a step changes.",
           {"steps": {"type": "array", "items": {"type": "object", "properties": {
               "text": S("short step"), "state": {"type": "string", "enum": ["todo", "now", "done"]}}, "required": ["text", "state"]}}})]
ASK = [fn("ask_user", "Ask the user. A decision waits for the answer; feedback asks for an opinion on a result and does not wait.",
          {"kind": {"type": "string", "enum": ["decision", "feedback"]}, "title": S("the question"), "body": S("context, one sentence"),
           "options": {"type": "array", "items": {"type": "string"}, "description": "2 to 4 short ones, the recommended one first"}})]
SUB = [fn("subagent", "Give one separate task to a helper with a fresh memory. It returns a short report.",
          {"role": {"type": "string", "enum": ["reviewer", "researcher", "tester", "coder"]}, "task": S("the full task with all it needs to know")})]


def for_chat(mode, on, depth=0):
    """The tool list for this chat: only what is switched on, so the prompt stays short."""
    t = FILES + ((BASH if mode == "code" and craft.on("bash") else COMMANDS) if on.get("commands", True) else [])
    if depth:
        return t
    t = t + (PLAN if mode == "code" else []) + ASK
    if on.get("memory", True):
        t = t + MEMORY
    if mode == "code":
        t = t + SUB
    return t
