"""The safety guard. Every action of every agent passes decide() before it happens. It runs outside the model, so no
prompt can switch a question off. Result: allow, ask (red card, work waits) or block."""
import fnmatch
import os
import re
from pathlib import Path
from urllib.parse import unquote, urlparse

from paths import OUTPUT, SYSTEM_DRIVE

MODES = ("auto", "manual", "accept", "plan", "yolo")
# rows of the permission table in Settings; each can follow the chat's mode or have its own value, separately in Chat and Code
MODULES = ("read", "edit", "delete", "commands", "install", "browser", "desktop", "web", "memory", "google", "discord", "spotify", "github", "generate")
CONNECTORS = ("google", "discord", "spotify", "github")
VALUES = ("mode", "allow", "project", "ask", "auto", "block")

GOOGLE_LOGIN = re.compile(r"(^|\.)accounts\.google\.|(^|\.)myaccount\.google\.|google\.[a-z.]+/(accounts|signin|ServiceLogin)", re.I)
BANK_HOST = re.compile(r"(^|[.\-])(csob|kb|mojebanka|csas|george|moneta|airbank|fio|rb|raiffeisen|unicredit(bank)?|mbank|creditas|"
                       r"equabank|ing|revolut|wise|n26|paypal|partnersbanka|trinitybank|bankofamerica|chase|hsbc|barclays|santander)\.", re.I)
BANK_WORD = re.compile(r"internet.?banking|internetov\w* bankovnictv|online.?bank|bankovn[ i\u00ed]+ ?identit|\bbank ?id\b|"
                       r"p[r\u0159]ihl[a\u00e1][s\u0161]en[i\u00ed] do bank", re.I)
PAY = re.compile(r"checkout|pay(ment|gate|\.google)|/pay\b|platba|platebn|pokladna|objednat a zaplatit|zaplatit|gopay|comgate|"
                 r"stripe\.com|place (your )?order|buy now|card number|[c\u010d][i\u00ed]slo karty|\bcvv\b|\bcvc\b|\biban\b", re.I)
# words on the page itself: only what stands where money is really paid, because every shop page mentions its checkout
PAY_TEXT = re.compile(r"card number|expiry date|security code|\bcvv\b|\bcvc\b|[c\u010d][i\u00ed]slo karty|platnost karty|objednat a zaplatit|zaplatit kartou|"
                      r"place (your )?order|pay now|confirm (the )?payment|potvrdit platbu", re.I)
SECRET_FILE = re.compile(r"api ?keys?\b.*\.txt$|\.pem$|\.pfx$|id_rsa|id_ed25519|\.kdbx$|(^|\.git-)credentials(\.(json|ini|txt|xml|db|ya?ml|toml|csv))?$|login data$|cookies$|\.env$|^\.env\.(?!(example|sample|template|dist|defaults?)$)[\w.\-]+$", re.I)  # credentials.py is code, .env.example holds nothing

INSTALL = re.compile(r"\b(npm|pnpm|yarn|bun)(\.cmd)?\s+(i|install|ci|add|create|init)\b|\bnpx\b|\bpip3?(\.exe)?\s+(install|download)|"
                     r"-m\s+pip\s+(install|download)|\buv\s+(add|pip|sync|tool)|\b(winget|choco|scoop)\s+(install|upgrade)|"
                     r"\bcargo\s+(install|add)|\bdotnet\s+(add|tool|workload)|\bmsiexec\b|\bgo\s+(get|install)|\bInstall-(Module|Package)", re.I)
# changes to Windows itself: these count as the C: drive on the protected list
# these names count where a program is started (at the start of a command, or in a call like system("...")), not as words of a text: .format(), "file format"
SYSTEM = re.compile(r"(^|[&|;(\n]\s*|\b(sudo|start|call|then|do|else|xargs|exec|env|nohup|time|timeout(\.exe)?\s+\S+|cmd(\.exe)?\s+/{1,2}\w+|(ba|da|z)?sh(\.exe)?\s+-\w*c|"
                    r"(powershell|pwsh)(\.exe)?(\s+-\w+(\s+(Bypass|Unrestricted|RemoteSigned))?)*|if\s+(not\s+)?exist\s+(\"[^\"\n]*\"|\S+)|[A-Za-z_]\w*=\S*)\s+|\b(system|run|call|check_\w+|popen|exec\w*|spawn\w*)\(\s*[\[\"'f\s]*)[\"']?([\w:.%~-]*[\\/])*"
                    r"(format|diskpart|bcdedit|vssadmin|wbadmin|dism|sfc|bootrec|takeown|setx|schtasks|netsh|wevtutil|fsutil|mountvol)(\.(exe|com))?\b(?!\s*[.=(])|"
                    r"\breg(\.exe)?[\"']?\s+[\"']?(add|delete|import|copy|restore|load)|\bsc(\.exe)?\s+(create|delete|config|stop)|\bnet\s+(user|localgroup|stop|share)|"
                    r"(Set|New|Remove)-(ItemProperty|Service|ScheduledTask|LocalUser|NetFirewall\w*)|Register-ScheduledTask|HK(LM|CU|CR):|"
                    r"Set-MpPreference|Clear-Disk|Format-Volume|\bshutdown\b|Stop-Computer|Restart-Computer", re.I)
DANGER = re.compile(r"\b(del|erase)\b[^&|]*(\s/s\b|\s/q\b[^&|]*\*|\*[^&|]*\s/q\b)|\b(rd|rmdir)\b[^&|]*\s/s\b|\brm\b[^|;&\n]*\s(-\w*r\w*|--recursive)\b|\brm\s[^|;&\n]*\*[^|;&\n]*\s-\w*f|\brm\s+(-\w*f\w*|--force)\b[^|;&\n]*\*|"
                    r"Remove-Item[^;|]*-(r|recurse|force)\b|git\s+push\b[^&|]*(--force|-f\b|--delete|\s-d\b|\s\+\S|\s:\S|--mirror|--prune)|git\s+(reset\s+--hard|clean\s+-\w*[fdx]|stash\s+(drop|clear)|switch\b[^&|;\n]*\s(-f\b|--force|--discard-changes|-C\b)|branch\b[^&|;\n]*\s(-\w*D|--delete\s+--force))|"
                    r"-e(nc|ncodedcommand)?\s+[A-Za-z0-9+/=]{24,}|\b(iex|Invoke-Expression)\b|DownloadString|\bcertutil\b.*-urlcache|"
                    r"\btaskkill\b|Stop-Process|\bcipher\s+/w|\bicacls\b|\bcacls\b|\brunas\b|-Verb\s+RunAs|\bmshta\b|\bregsvr32\b|\brundll32\b|"
                    r"\bcurl\b[^|&]*\|\s*(sh|bash|cmd|powershell|python)|:\(\)\s*\{|"
                    # the same in the words of bash: deleting without rm, running what was decoded or built from text, ending programs
                    r"\bfind\b[^|;&\n]*\s-(delete|(exec|ok)(dir)?(?!\s+(grep|cat|wc|head|tail|ls|file|stat|basename|dirname)\s)|fprint(f|0)?|fls)\b|\bxargs\b[^|;&\n]*\s(rm|unlink|shred|mv)\b|\b(shred|truncate|mkfs\S*|pkill|killall)\b|"
                    r"\bdd\s+\w+=|\beval\b|\|\s*(sudo\s+)?((ba|da|z)?sh|cmd|powershell|pwsh)\b|\b(ba|da|z)?sh\s+<\(|\brg\b[^|;&\n]*\s--pre\b|\bgit\b[^|;&\n]*\s--output\b|\brg\b[^|;&\n]*\s--hostname-bin\b|\bsort\b[^|;&\n]*\s--compress", re.I)
DELETE = re.compile(r"(^|[&|;(\n`{]\s*|\b(then|do|else|xargs|sudo|command|exec)\s+)(del|erase|rd|rmdir|rm|unlink|ri|Remove-Item)\b", re.I)
READONLY = re.compile(r"^\s*(dir|ls|type|cat|more|tree|where|whoami|ver|hostname|date /t|time /t|echo|cd|pwd|findstr|find|rg|fc|sort(?![^|]*\s(-\w*o|--output))|"  # sort -o writes
                      r"head|tail|wc|e?grep|stat|du|df|uname|basename|dirname|realpath|diff|cut|nl|true|test|jq|date(?!\s+(-s|--s|\d))|xargs\s+(-[0r]\s+)*(grep|cat|wc|head|tail|ls)|"
                      r"Get-(ChildItem|Content|Item|Date|Location|Command)|Select-String|Test-Path|"
                      r"git\s+(status|log|diff|show|branch(?=\s*$|(\s+(-[avrl]+|--(all|list|remotes|show-current|merged|no-merged|contains|sort=\S+|verbose)))+(\s|$))|tag\s*$|stash\s+list|remote -v|ls-files|rev-parse|blame)|"
                      r"(python|py|node|npm|git|dotnet|tsc|gcc|cargo|go)(\.exe|\.cmd)?\s+(--version|-V|-v|version))\b[^&|;<>`$\n]*$", re.I)
HARMLESS = re.compile(r"^\s*(((python|py)(\.exe)?\s+(-[uBI]\s+)*(-m\s+(unittest|pytest|compileall|json\.tool|doctest)\b|[\w .\\/\-\"]+\.py\b))|"
                      r"node(\.exe)?\s+(--test\b|[\w.\\/\-]+\.(js|mjs|cjs|ts)\b)|pytest\b|(npm|pnpm|yarn)(\.cmd)?\s+(test|t|start|run\s+[\w:\-]+)\b|"
                      r"git\s+(add|commit|init|switch|checkout -b|stash|tag(?!\s+(-d|--delete|-f|--force)))\b|tsc\b|dotnet\s+(build|test|run)|cargo\s+(build|test|run|check)|"
                      r"go\s+(build|test|run|vet)|mkdir\b|md\b|copy\b|xcopy\b|move\b|ren\b|cp\b|mv\b|touch\b)[^&|;<>`$\n]*$", re.I)
NETWORK = re.compile(r"\b(curl|wget|Invoke-WebRequest|iwr|Invoke-RestMethod|irm|Start-BitsTransfer|bitsadmin|ftp|scp|ssh|git\s+(push|clone|fetch|pull))\b", re.I)
SYS_PATH = re.compile(r"(?<![A-Za-z])" + re.escape(SYSTEM_DRIVE[0]) + r":[\\/]|%(windir|systemroot|programfiles\S*|systemdrive|public|allusersprofile|"
                      r"programdata)%|\$env:(windir|systemroot|programfiles|systemdrive|programdata)|\\\\\?\\|\\\\\.\\|"
                      r"\$\{?(windir|systemroot|programfiles\w*|systemdrive|programdata|allusersprofile|public)\b", re.I)
ANY_PATH = re.compile(r"(?<![A-Za-z])([A-Za-z]):[\\/][^\"'<>|&;\s]*|\"([A-Za-z]:[\\/][^\"]*)\"")


# written for the Windows command line: its own words at the start of a command, and %NAME%. Everything else runs in bash, which the models know best; for_bash turns paths with backslashes round.
CMD = re.compile(r"(^|[&|(]\s*)(dir|type|del|erase|copy|xcopy|robocopy|move|ren|rename|rd|md|start|setlocal|set\s+[^-\s]|if\s+(not\s+)?(exist|errorlevel|\")|for\s+(/\w\s+)?%|"
                 r"findstr|cls|ver|where|title|chcp|call|ping\s+-n|cd\s+/d|(date|time)\s+/t|rmdir\s+/|cmd(\.exe)?\s+/)(?![\w-])", re.I)
CMD_NAME = re.compile(r"%[A-Z_][A-Z0-9_]+%|%(path|temp|tmp|cd|errorlevel|username|userprofile|windir|appdata|localappdata|date|time|random)%")
BASH_ONLY = re.compile(r"\bfor\s+\w+\s+in\b|\$\(|\$\?|;\s*(do|then|fi|done)\b|\[\[\s")
QUOTED = re.compile(r"""(?P<end>"(?:[A-Za-z]:|\.{1,2})\\[^"$`\n]*\\"(?=[\s;&|)]|$))|'[^']*'|"(?:\\.|[^"\\])*\"""", re.S)
WIN_PATH = re.compile(r"(?<![\w\\/$}])(?:[A-Za-z]:|\.{1,2}|~|[\w.-]+)(?:\\[\w.*-]+)+\\?|(?<![\w\\/])[A-Za-z]:\\(?=\s|$)")
MSYS_PATH = re.compile(r"(?<![\w/.\-:~$}\\*?\]])(?:/cygdrive|/proc/cygdrive)?/([A-Za-z])(?=/|[\s\"';|&)>]|$)")


def shell_for(cmd):
    """Which shell a command is written for: bash or cmd. What stands between quotes (a path with backslashes, code) says nothing about it."""
    if "<<" in cmd:
        return "bash"
    bare = QUOTED.sub("Q", cmd)
    return "cmd" if CMD_NAME.search(re.sub(r"'[^']*'", "Q", cmd)) or (CMD.search(bare) and not BASH_ONLY.search(bare)) else "bash"


def for_bash(cmd):
    """A command for bash with Windows habits in it: .\\src\\a.py becomes ./src/a.py, "E:\\AI\\" becomes "E:/AI/", >nul becomes >/dev/null. Texts between quotes and after <<EOF stay as they are."""
    cut = cmd.find("\n", cmd.find("<<")) if "<<" in cmd else len(cmd)
    cut = len(cmd) if cut < 0 else cut
    out, at = [], 0

    def turn(t):
        return re.sub(r">\s*nul\b(?!\.)", ">/dev/null", WIN_PATH.sub(lambda m: m[0].replace("\\", "/"), t), flags=re.I)
    for m in QUOTED.finditer(cmd, 0, cut):
        out += [turn(cmd[at:m.start()]), m[0].replace("\\", "/") if m["end"] else m[0]]
        at = m.end()
    return "".join(out) + turn(cmd[at:cut]) + cmd[cut:]


SECRET_WORD = re.compile(r"api ?keys?[^\s]*\.txt|(^|[\s/\\\"'=@:])\.env\b(?!\.(example|sample|template|dist|defaults?)\b)|id_rsa|id_ed25519|\.(pem|pfx|kdbx)\b|\.git-credentials|[/\\]\.aws[/\\]|[/\\]credentials\b(?!\.(py|js|ts|cs|go|rs|java|md)\b)|login data", re.I)
SECRET_NAMES = (".env", ".env.local", "id_rsa", "id_ed25519", ".git-credentials")
SHARE = re.compile(r"(^|[\s\"'=(,>@])(\\\\[\w.$-]+\\|//[\w.$-]+/)[^\s\"'|;&]*")  # a folder of another computer, \\\\name\\folder


def hidden_secret(cmd):
    """A pattern that is written around the name of a secret file: cat .e*, cat id_r??"""
    return any(re.search(r"[*?\[]", t) and re.match(r"[.\w]", t) and any(fnmatch.fnmatch(n, t) for n in SECRET_NAMES)
               for t in (re.split(r"[/\\]", w)[-1] for w in re.split(r"[\s\"'|;&<>=]+", cmd)) if not t.startswith("*")) and not re.match(r"\s*(ls|dir)\b[^|;&]*$", cmd)


def leaves(cmd):
    """Does a relative path of the command lead out of the folder: ../x, ~/x, a/../../x, \\x, E:x, %APPDATA%\\x"""
    if re.search(r"(^|[\s\"'=])(\.\.(?=[\"'])|(\.\.|~|\$\{?(HOME|USERPROFILE|APPDATA|LOCALAPPDATA)\}?|%(HOMEPATH|USERPROFILE|APPDATA|LOCALAPPDATA)%)([\\/]|\s|$))", cmd, re.I):
        return True
    for t in re.split(r"[\s\"'|;&<>=()]+", cmd):
        deep = 0
        for part in re.split(r"[\\/]", t) if ".." in t and "://" not in t else []:
            deep += -1 if part == ".." else part not in ("", ".")
            if deep < 0:
                return True
    return shell_for(cmd) == "cmd" and bool(re.search(r"(?<=\s)\\(?!\\)[\w.]|\bcd\s+\\|(?<=\s)[A-Za-z]:(?![\\/])", cmd))


HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1([^\n]*)\n(.*?)\n\s*\2[ \t]*(?=\n|$)", re.S)


def without_texts(cmd):
    """(what the shell runs, code for python or node, whether a text is only written to a file). A text between <<'EOF' and EOF is not a list of commands."""
    code = []

    def take(m):
        first = cmd[:m.start()].rsplit("\n", 1)[-1]
        if re.match(r"(.*[&|;]\s*)?(cat|tee)\b[^|;&]*$", first) and (m[1] or not re.search(r"\$\(|`", m[4])) and not re.search(r"\|\s*\S", m[3]):
            return "<<" + m[2] + m[3]  # the content of a file, like in write_file
        if re.search(r"\b(python|py|node)(\.exe)?\b[^|;&]*$", first):
            code.append(m[4])
            return "<<" + m[2] + m[3]
        return m[0]
    return HEREDOC.sub(take, cmd), "\n".join(code)


# programs whose quoted words are never run: what is looked for, the message of a commit
WORDS = re.compile(r"\s*(cd\s+\S+\s*$|(e|f)?grep\b|rg\b|findstr\b|Select-String\b|git\s+(commit|tag|log)\b)", re.I)
RUNS = re.compile(r"\|\s*(sudo\s+)?((ba|da|z)?sh|cmd|powershell|pwsh|python|py|node|perl|xargs|iex)\b", re.I)


def without_words(cmd):
    """The command without texts that are only looked for or only say something: "eval" in grep "eval(" src, a semicolon in git commit -m "a; b".
    Read letter by letter like the shell does it; at anything unusual the command stays as it is, and the rules see every word."""
    bash = shell_for(cmd) == "bash"
    if "<<" in cmd or "$'" in cmd or '$"' in cmd or (re.search(r"(^|\s)#", cmd) if bash else "^" in cmd) or RUNS.search(cmd):
        return cmd
    out, i, start = [], 0, 0  # start: where in out the running command of the chain begins
    while i < len(cmd):
        c = cmd[i]
        if bash and c == "\\":
            out.append(cmd[i:i + 2])
            i += 2
        elif c == '"' or bash and c == "'":
            j = i + 1
            while j < len(cmd) and cmd[j] != c:
                j += 2 if bash and c == '"' and cmd[j] == "\\" else 1
            if j >= len(cmd):
                return cmd
            t = cmd[i + 1:j]
            whole = (i == 0 or cmd[i - 1] in " \t=") and (j + 1 == len(cmd) or cmd[j + 1] in " \t\n;|&)")
            free = whole and not t.startswith(("-", "/")) and not (c == '"' and re.search(r"\$\(|`", t)) and WORDS.match("".join(out[start:]))
            out.append(c + ("text" if free and not SECRET_WORD.search(t) and not re.search(r"[A-Za-z]:|\.\.|~|\\\\\w|//", t) else t) + c)
            i = j + 1
        else:
            out.append(c)
            if c in "&|;\n(`":
                start = len(out)
            i += 1
    return "".join(out)


def plain(cmd):
    """The command as the rules read it: /c/Windows is C:/Windows, and output that is thrown away does not count as writing."""
    if shell_for(cmd) == "bash":
        cmd = MSYS_PATH.sub(lambda m: f"{m[1]}:" + ("" if cmd[m.end():m.end() + 1] == "/" else "/"), cmd)
    elif "^" in cmd:  # r^eg is reg
        cmd = re.sub(r"\^(.)", r"\1", cmd)
    cmd = re.sub(r"(?<=\w)(''|\"\")(?=\w)", "", without_words(cmd))
    cmd = re.sub(r"(^|[&|;(\n]\s*)([\"'])([\w.:~/\\-]+)\2(?=\s|$)", r"\1\3", cmd)  # "rm" -rf is rm -rf
    cmd = re.sub(r"(?<=\s)([\"'])(-[^\s\"']*)\1", r"\2", cmd)
    return re.sub(r"\s*\d?>{1,2}\s*(/dev/null|nul\b|&\d)|\s*&>\s*/dev/null", "", cmd, flags=re.I)


VARIABLE = re.compile(r"(%\w+%|\$\w+|\$\{\w+\})(?=[\\/]|$)")


def norm(p, base=None, command=False):
    p = str(p).strip().strip('"')
    if command:
        p = os.path.expandvars(p)
    elif m := VARIABLE.match(p):  # only a whole folder at the start: "$path.tsx" and "100%.txt" are names of files
        p = os.path.expandvars(m[0]) + p[m.end():]
    p = p.replace("/", "\\")
    if "\0" in p:
        raise ValueError("This is not a file name.")
    if re.match(r"\\\\[?.]\\", p):  # the long way to write a path: \\\\?\\E:\\x
        p = p[4:] if re.match(r"[A-Za-z]:\\", p[4:]) else "\\\\" + p[8:] if p[4:8].upper() == "UNC\\" else p
    p = Path(p) if os.path.isabs(p) else Path(base or OUTPUT) / p
    if not str(p).startswith("\\\\"):
        p = Path(os.path.realpath(p))  # follows links, so a link cannot lead out of the project
    elif base and str(base).lower().startswith(p.drive.lower()):  # the project itself is on that computer
        p = Path(os.path.realpath(p))
    else:  # only looking at a name on another computer already sends it this PC's sign-in, so nothing is looked up before the rules have decided
        p = Path(os.path.normpath(p))
    if re.match(r"\\\\[?.]\\", str(p)):
        raise ValueError("This is a device, not a file.")
    return p


def link(p, base):
    """The place of a folder or file that is only a link (a symlink or a junction), or None. norm() gives the place it leads to."""
    p = str(p).strip().strip('"').replace("/", "\\").rstrip("\\")
    p = Path(norm(os.path.dirname(p) or base, base)) / os.path.basename(p)
    return p if p.name not in ("", ".", "..") and (os.path.islink(p) or os.path.isjunction(p)) else None


def secret(name):
    """Does this file name stand for passwords or keys? Windows also takes ".env." and ".env::$DATA" for .env."""
    return bool(SECRET_FILE.search(name.split(":")[0].rstrip(". ")))


def far(p, project):
    """On another computer, and not in the project."""
    return str(p).startswith("\\\\") and not inside(p, project)


def inside(p, folder):
    if not folder:
        return False
    a, b = str(p).lower(), str(Path(os.path.realpath(folder))).lower().rstrip("\\")
    return a == b or a.startswith(b + "\\")


PATH_KEY = re.compile(r"(?<!pro)file|path|folder|director|(^|_)dir(_|$)", re.I)  # names of arguments that hold a place on the disk


def files_named(value, bases, key=""):
    """The files and folders that the arguments of a plugin's tool name, whatever the arguments are called: each text, or part of one, that exists on the
    disk (seen from one of the bases), is written like C:\\... or stands under a name like file or path."""
    if isinstance(value, dict):
        return list(dict.fromkeys(p for k, v in value.items() for p in files_named(str(k), bases) + files_named(v, bases, str(k))))
    if isinstance(value, (list, tuple)):
        return list(dict.fromkeys(p for v in value for p in files_named(v, bases, key)))
    if not isinstance(value, str):
        return []
    parts = re.split(r"[;,|?\n]", value) + [m[2] or m[3] for m in re.finditer(r"""(["'`])(.+?)\1|((?<![A-Za-z])[A-Za-z]:[\\/][^"'`<>|?;,\s]*)""", value)]
    out = {}
    for i, s in enumerate([value, *parts]):
        s = s.strip().strip("\"'`")
        if s.lower().startswith("file:"):
            s = unquote(re.sub(r"^file:(//(localhost)?(?=/))?(/(?=[a-z]:))?", "", s, flags=re.I))
        if not s or re.match(r"[a-z][\w+.-]+://", s, re.I):
            continue
        s = os.path.expanduser(os.path.expandvars(s))
        s = re.sub(r"(?<=[^\\/]{2}):[^\\/]*$", "", s).rstrip(" .") or s  # Windows opens "a.txt::$DATA" and "a.txt." as a.txt
        there = [p for p in (os.path.join(str(b), s) for b in bases) if os.path.exists(p)]
        if there and i == 0:  # the whole text is one place: its words are nothing else
            return list(dict.fromkeys(there))
        if not there and (ANY_PATH.match(s) or i == 0 and PATH_KEY.search(key)):
            there = [os.path.join(str(bases[0]), s)]
        out.update(dict.fromkeys(there))
    return list(out)


def url_risk(url, title="", text=""):
    """Which protected thing a web page or window is, or None."""
    host = urlparse(url if "//" in url else "//" + url).netloc.lower() if url else ""
    bare = f"{host}{urlparse(url).path if '//' in url else ''}"
    if GOOGLE_LOGIN.search(bare) or re.search(r"(sign in|p[r\u0159]ihl[a\u00e1][s\u0161]\S*)\W.*google (account|\u00fa[c\u010d]et)|google accounts", title, re.I):
        return "google"
    if BANK_HOST.search("." + host) or BANK_WORD.search(f"{bare} {title}") or BANK_WORD.search(text[:4000]):
        return "bank"
    if PAY.search(f"{bare} {title}") or PAY_TEXT.search(text[:20000]):
        return "payment"
    return None


PROTECTED_NAMES = {"c-drive": "the C: drive", "google": "your Google account", "bank": "banking", "payment": "a payment"}


def classify_command(cmd):
    cmd, code = without_texts(plain(cmd))
    if SYSTEM.search(cmd) or SYSTEM.search(code):
        return "system"
    if DANGER.search(cmd) or DANGER.search(code):
        return "danger"
    if code:  # what it does is up to the code: never counted as reading only
        return "network" if NETWORK.search(cmd) else "unknown"
    if INSTALL.search(cmd):
        return "install"
    if DELETE.search(cmd):
        return "delete"
    if READONLY.match(cmd):
        return "read"
    if NETWORK.search(cmd):
        return "network"
    if HARMLESS.match(cmd):
        return "harmless"
    parts = [x for x in re.split(r"&&|\|\||[|;\n]", cmd) if x.strip()]  # a chain is as harmless as its parts; a bar inside quotes makes a part unknown, never allowed
    if len(parts) > 1 and all(READONLY.match(x) or HARMLESS.match(x) for x in parts):
        return "read" if all(READONLY.match(x) for x in parts) else "harmless"
    return "unknown"


def describe(action, project):
    """Facts about an action that the rules need: its kind, whether it leaves the project, and what is protected."""
    kind, module = action["kind"], action["module"]
    out = {"kind": kind, "module": module, "outside": False, "protected": None, "why": ""}
    if module == "files":
        paths = [norm(p, project) for p in action["paths"]]
        out["paths"] = [str(p) for p in paths]
        out["outside"] = any(not inside(p, project) for p in paths)
        if kind != "read" and any(p.drive.upper() == SYSTEM_DRIVE for p in paths):
            out["protected"], out["why"] = "c-drive", "It would change something on the C: drive."
        out["secret"], out["share"] = any(secret(p.name) for p in paths), any(far(p, project) for p in paths)
        out["forever"] = action.get("forever", "")
        out["history"] = kind != "read" and any(".git" in (x.lower() for x in p.parts) for p in paths)
    elif module == "commands":
        out["class"] = c = classify_command(action["command"])
        cmd, code = without_texts(plain(action["command"]))
        cmd += "\n" + code
        if c == "system":
            out["protected"], out["why"] = "c-drive", "It would change Windows itself."
        elif c != "read" and SYS_PATH.search(cmd):
            out["protected"], out["why"] = "c-drive", "It names a place on the C: drive."
        found = [m[2] or m[0] for m in ANY_PATH.finditer(cmd)]
        out["share"] = any(not inside(re.sub(r"/", r"\\", m[0].strip(" \"'=(,>@")), project) for m in SHARE.finditer(cmd))
        out["outside"] = out["share"] or c != "read" and (any(not inside(norm(p, command=True), project) for p in found) or leaves(cmd))
        out["secret"] = bool(SECRET_WORD.search(cmd)) or hidden_secret(cmd)
    elif module in ("browser", "desktop"):
        out["protected"] = url_risk(action.get("url", ""), action.get("title", ""), action.get("text", "")) if kind != "look" else None
        if module == "desktop" and not out["protected"] and kind != "look" and \
                re.search(r"^" + SYSTEM_DRIVE[0] + r":\\(windows|program files|programdata)?", action.get("title", ""), re.I):
            out["protected"] = "c-drive"
        if out["protected"]:
            out["why"] = f"This touches {PROTECTED_NAMES[out['protected']]}."
    if action.get("payment"):
        out["protected"], out["why"] = "payment", "This would pay for something."
    return out


SHARED = "This is on another computer, which then gets the sign-in of this PC."


def decide(mode, d):
    """Rules for one described action. Returns (verdict, reason); verdict 'check' asks the small safety model (Auto only)."""
    kind, module = d["kind"], d["module"]
    look = kind in ("read", "look") or d.get("class") == "read"
    if mode == "plan":
        return ("allow", "") if look and not d.get("secret") and not d.get("share") else ("block", "Plan mode only reads. Approve the plan first.")
    if d["protected"]:
        return "ask", d["why"]
    if kind == "send" and module in CONNECTORS:
        return "ask", "This sends or changes something in your account."
    if mode == "yolo":
        return "allow", ""
    if d.get("history"):
        why = "It would change the version history of the project (the folder .git)."
        return ("block", why) if mode == "auto" else ("ask", why)
    if d.get("forever"):
        return "ask", d["forever"]
    if d.get("secret"):
        return ("block", "This file holds secrets.") if mode == "auto" else ("ask", "This file holds secrets.")
    if look:
        return ("ask", SHARED) if d.get("share") else ("allow", "")
    if mode == "manual":
        return "ask", ""
    c = d.get("class")
    if mode == "accept":
        if module == "files" and not d["outside"]:
            return "allow", ""
        return "ask", "This is outside the project folder." if d["outside"] else ""
    # auto: lower-risk actions run, the rest are blocked
    if module == "files":
        if d["outside"]:
            return "block", "Auto mode does not change files outside the project folder."
        return "allow", ""
    if module == "commands":
        if c == "danger":
            return "block", "Auto mode does not run commands that can destroy data or take over the PC."
        if d["outside"]:
            return "block", "Auto mode does not run commands that reach outside the project folder."
        return ("allow", "") if c == "harmless" else ("check", "")
    if kind == "send":
        return "ask", "This sends something in your name."
    return "allow", ""


def row(d):
    """Which row of the permission table an action belongs to."""
    if d["module"] == "files":
        return "read" if d["kind"] == "read" else "delete" if d["kind"] == "delete" else "edit"
    if d["module"] == "commands" and d.get("class") == "install":
        return "install"
    return d["module"]


def decide_for(mode, value, d):
    """The verdict with the module's own setting on top of the chat's mode. The protected list is never loosened."""
    if value in (None, "mode") or mode == "plan":
        return decide(mode, d)
    if value == "block":
        return "block", "This is switched off in Settings, Permissions."
    if d["protected"]:
        return "ask", d["why"]
    if d["kind"] == "send" and d["module"] in CONNECTORS:
        return decide("manual", d)
    if value == "auto":
        return decide("auto", d)
    if d["kind"] == "send":
        return "ask", "This sends something in your name."
    if d.get("share"):
        return "ask", SHARED
    if value == "ask":
        return ("allow", "") if (d["kind"] == "look" or d.get("class") == "read") and not d.get("secret") else ("ask", "")
    if d.get("forever"):
        return "ask", d["forever"]
    if d.get("secret") or d.get("history"):
        return "ask", "This file holds secrets." if d.get("secret") else "It would change the version history of the project (the folder .git)."
    return ("ask", "This is outside the project folder.") if d["outside"] and row(d) != "read" else ("allow", "")
