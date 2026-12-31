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
SECRET_FILE = re.compile(r"api ?keys?\b.*\.txt$|\.pem$|\.pfx$|id_rsa|id_ed25519|\.kdbx$|(^|\.git-)credentials(\.(json|ini|txt|xml|db|ya?ml|toml|csv))?$|^[._]netrc$|^\.pypirc$|login data$|cookies$|\.env$|^\.env\.(?!(example|sample|template|dist|defaults?)$)[\w.\-]+$", re.I)  # credentials.py is code, .env.example holds nothing

INSTALL = re.compile(r"\b(npm|pnpm|yarn|bun)(\.cmd)?\s+(i|install|ci|add|create|init)\b|\bnpx\b|\bpip3?(\.exe)?\s+(install|download)|"
                     r"-m\s+pip\s+(install|download)|\buv\s+(add|pip|sync|tool)|\b(winget|choco|scoop)\s+(install|upgrade)|"
                     r"\bcargo\s+(install|add)|\bdotnet\s+(add|tool|workload)|\bmsiexec\b|\bgo\s+(get|install)|\bInstall-(Module|Package)", re.I)
# changes to Windows itself: these count as the C: drive on the protected list
# these names count where a program is started (at the start of a command, or in a call like system("...")), not as words of a text: .format(), "file format"
SYS_NAMES = r"(format|diskpart|bcdedit|vssadmin|wbadmin|dism|sfc|bootrec|takeown|setx|schtasks(?!(\.exe)?\s+/{1,2}query\b)|netsh|wevtutil|fsutil|mountvol|shutdown|logoff|regedit|pnputil)(\.(exe|com))?\b"
SYSTEM = re.compile(r"(^|[&|;(\n]\s*|\b(start(\s+(\"[^\"\n]*\"|/{1,2}\w+))*|call|then|do|else|(sudo|xargs|exec|env|nice|nohup|time)(\s+-\S+(\s+\d+)?)*|timeout(\.exe)?\s+\S+|cmd(\.exe)?\s+/{1,2}\w+|(ba|da|z)?sh(\.exe)?\s+-\w*c|"
                    r"(powershell|pwsh)(\.exe)?(\s+-\w+(\s+(Bypass|Unrestricted|RemoteSigned))?)*|Start-Process|if\s+(not\s+)?exist\s+(\"[^\"\n]*\"|\S+)|[A-Za-z_]\w*=\S*)\s+|\b(system|run|call|check_\w+|popen|exec\w*|spawn\w*)\(\s*[\[\"'f\s]*)((?<!\()[\"'])?([\w:.%~-]*[\\/])*"  # no quote after a bracket: require("./src/format")
                    + SYS_NAMES + r"(?!\s*[.=(]|-[a-z])|[{`!]\s*([\w:.%~-]*[\\/])*" + SYS_NAMES + r"\s+[/\w\"-]|"  # -[a-z]: Format-Table only shows
                    r"\breg(\.exe)?[\"']?[\s,]+[\"']?(add|delete|import|copy|restore|load)|\bsc(\.exe)?\s+(create|delete|config|start|stop)|\bnet\s+(user|localgroup|start|stop|share)|\bwmic\b[^|&;\n]*\s(call|create|delete|set)\b|"
                    r"(Set|New|Remove)-(ItemProperty|Service|ScheduledTask|LocalUser|NetFirewall\w*)|(Start|Stop|Restart)-Service|Set-ExecutionPolicy(?![^|&;\n]*\bProcess\b)|SetEnvironmentVariable\([^)\n]*(User|Machine)|Register-ScheduledTask|HK(LM|CU|CR):|\bwinreg\.(Set|Create|Delete)|Registry\w*\]::SetValue|"
                    r"Set-MpPreference|Clear-Disk|Format-Volume|Stop-Computer|Restart-Computer", re.I)
DANGER = re.compile(r"\b(del|erase)\b[^&|]*(\s//?s\b|\s//?q\b[^&|]*\*|\*[^&|]*\s//?q\b)|\b(rd|rmdir)\b[^&|]*\s//?s\b|(?<![-\w])rm\b(?![^|;&\n]*\s--cached\b)[^|;&\n]*\s(-\w*r\w*|--recursive)\b|\brm\s[^|;&\n]*\*[^|;&\n]*\s-\w*f|\brm\s+(-\w*f\w*|--force)\b[^|;&\n]*\*|"
                    r"\b(Remove-Item|ri)\s[^;|]*-(r|recurse|force)\b|\brimraf\s|\brobocopy\b[^|;&\n]*\s/{1,2}(mir|purge)\b|git\s+push\b[^&|]*(--force|-f\b|--delete|\s-d\b|\s\+\S|\s:\S|--mirror|--prune)|git\s+(reset\s+--hard|clean\b(?![^&|;\n]*\s(-[dfqxX]*n|--dry-run))[^&|;\n]*\s(-\w*[fdx]|--force)|stash\s+(drop|clear)|switch\b[^&|;\n]*\s(-f\b|--force|--discard-changes|(?-i:-C)\b)|branch\b[^&|;\n]*\s((?-i:-\w*D)|--delete\s+--force)|filter-branch|filter-repo|reflog\s+(expire|delete)|gc\b[^&|;\n]*--prune=now)|"
                    r"\b(powershell|pwsh)(\.exe)?\b[^|&;\n]*\s-e\w*\s+[A-Za-z0-9+/=]{24,}|\b(iex|Invoke-Expression)\b|DownloadString|\bcertutil\b.*-urlcache|"
                    r"\btaskkill\b|Stop-Process|\bcipher\s+/w|\bicacls\b|\bcacls\b|\brunas\b|-Verb\s+RunAs|\bmshta\b|\bregsvr32\b|\brundll32\b|"
                    r"\bcurl\b[^|&]*\|\s*(sh|bash|cmd|powershell|python)|\b(ba|da|z)?sh\s+-\w*c\s+[\"']?\$\(\s*(curl|wget)\b|:\(\)\s*\{|"
                    # the same in the words of bash: deleting without rm, running what was decoded or built from text, ending programs
                    r"\bfind\b[^|;&\n]*\s-(delete|(exec|ok)(dir)?(?!\s+(grep|cat|wc|head|tail|ls|file|stat|basename|dirname)\s)|fprint(f|0)?|fls)\b|\bxargs\b[^|;&\n]*\s(rm|unlink|shred|mv)\b|\b(shred|truncate|mkfs\S*|pkill|killall)\b(?!\.\w|[\\/(=])|"
                    r"\bdd\s+\w+=|(^|[&|;(\n\"'`{]\s*|\b(then|do|else)\s+)eval\s|\beval\(|\|\s*(sudo\s+)?((ba|da|z)?sh|cmd|powershell|pwsh)\b|\b(ba|da|z)?sh\s+<\(|\brg\b[^|;&\n]*\s--pre\b|\bgit\b[^|;&\n]*\s--output\b|\brg\b[^|;&\n]*\s--hostname-bin\b|\bsort\b[^|;&\n]*\s--co|"
                    # data that no undo of VOSA brings back
                    r"\bdocker(-compose)?\b[^|;&\n]*\s(down\b[^|;&\n]*\s(-v|--volumes)\b|volume\s+(rm|remove|prune)\b|prune\b[^|;&\n]*\s--volumes)|\bdatabase\s+drop\b|\bprisma\b[^|;&\n]*\s(migrate\s+reset|--force-reset)\b|"
                    r"\bgh\s+repo\s+delete\b|\bterraform\b[^|;&\n]*\sdestroy\b|\bkubectl\b[^|;&\n]*\sdelete\b", re.I)
DELETE = re.compile(r"(^|[&|;(\n`{]\s*|\b(then|do|else|xargs|sudo|command|exec)\s+)(del|erase|rd|rmdir|rm|unlink|ri|Remove-Item)\b", re.I)
READONLY = re.compile(r"^\s*(((dir|ls|type|cat|more|tree|where|which|whoami|ver|hostname|date /t|time /t|echo|cd|pwd|findstr|find|rg|fc|sort(?![^|]*\s(-\w*o|--o))|"  # sort -o writes
                      r"head|tail|wc|e?grep|stat|du|df|uname|basename|dirname|realpath|readlink|diff|cmp|comm|cut|tr|nl|od|column|seq|(md5|sha\d+)sum|file(?![^|]*\s(-\w*C|--compile))|printenv|ps|tasklist|netstat|true|test|command\s+-v|jq|date(?!\s+(-s|--s|\d))|"
                      r"xargs\s+(-[0r]\s+)*(grep|cat|wc|head|tail|ls)|"
                      r"Get-(ChildItem|Content|Item|Date|Location|Command)|Select-String|Test-Path|npm(\.cmd)?\s+(ls|list|outdated|explain|root|audit(?=\s*$))|env(?=\s*$)|sleep|docker\s+(ps|images|logs|inspect|version|compose\s+(ps|logs))|dotnet\s+--(info|list-sdks|list-runtimes)|cargo\s+tree|((python|py)(\.exe)?\s+-m\s+)?pip3?(\.exe)?\s+(list|show|freeze|check)|"
                      r"git\s+(status|log|diff|show|branch(?![^|]*\s(-\w*[dmcfut]|--(del|mov|cop|forc|edi|set|uns|tra|cre)))(?=\s*$|(\s+(-[avrl]+|--(all|list|remotes|show-current|merged|no-merged|contains|sort=\S+|format=\S+|verbose)))+(\s|$))|tag(?![^|]*\s(-\w*[dfasmu]|--(del|forc|ann|sig|mes|fil|loc|cre)))(?=\s*$|\s+(-l|-n\d*|--(list|sort|contains|points-at|merged|no-merged))\b)|stash\s+list|remote(?=\s*$|\s+(-v\s*$|get-url\b))|worktree\s+list|"
                      r"ls-files|ls-tree|rev-parse|rev-list|merge-base|describe|shortlog|check-ignore|cat-file\s+-[pts]|reflog(?!\s+(expire|delete))|config\s+(--(global|local|system)\s+)?(--get|--list|-l)|grep(?![^|]*\s((?-i:-\w*O)|--open))|blame)|"
                      r"(python|py|node|npm|git|dotnet|tsc|gcc|cargo|go)(\.exe|\.cmd)?\s+(--version|-V|-v|version)(?=\s*$)|(java|javac|php|ruby|perl|mvn|gradle|cmake|make|pnpm|yarn|bun|deno|docker|rustc|rustup|pytest|code|gh|ffmpeg|tar|curl)(\.exe|\.cmd)?\s+(--version|-version|-V|-v)(?=\s*$)|nvidia-smi(?=\s*$))\b)|\[\s|awk(\s+-F\s*\S+)*\s+'text'(?=\s|$)|"
                      r"sed\s+-n\s+[\"']?(\d+(,(\d+|\$))?p;?)+[\"']?(?=\s|$)(?![^|]*\s-)|uniq(\s+-\S+)*(\s+[^-\s]\S*)?\s*$)([^&|;<>`$\n]|\$(\w+|\{\w+\}|\?))*$", re.I)  # uniq a b writes b, npm version patch makes a commit, python -v a.py runs a.py
HARMLESS = re.compile(r"^\s*(((\.?venv[\\/]Scripts[\\/])?(python3?|py)(\.exe)?\s+(-[uBI]\s+)*(-m\s+(unittest|pytest|compileall|json\.tool|doctest)\b|[\w .\\/:\-\"]+\.py\b))|"
                      r"node(\.exe)?\s+(--test\b|[\w.\\/\-]+\.(js|mjs|cjs|ts)\b)|pytest\b|(npm|pnpm|yarn)(\.cmd)?\s+(test|t|start|run\s+[\w:\-]+)\b|(pnpm|yarn)(\.cmd)?\s+(build|dev|lint)\b|"
                      r"git\s+(add|commit|init|switch|checkout -b|stash|tag(?!\s+(-d|--delete|-f|--force)))\b|tsc\b|dotnet\s+(build|test|run)|cargo\s+(build|test|run|check)|"
                      r"go\s+(build|test|run|vet)|mkdir\b|md\b|copy\b|xcopy\b|move\b|ren\b|cp\b|mv\b|touch\b)[^&|;<>`$\n]*$", re.I)
NETWORK = re.compile(r"\b(curl|wget|Invoke-WebRequest|iwr|Invoke-RestMethod|irm|Start-BitsTransfer|bitsadmin|ftp|scp|ssh|git\s+(push|clone|fetch|pull))\b", re.I)
SYS_PATH = re.compile(r"(?<![A-Za-z])" + re.escape(SYSTEM_DRIVE[0]) + r":[\\/]|%(windir|systemroot|programfiles\S*|systemdrive|public|allusersprofile|"
                      r"programdata)%|\$env:(windir|systemroot|programfiles|systemdrive|programdata)|\\\\\?\\|\\\\\.\\|"
                      r"\$\{?(windir|systemroot|programfiles\w*|systemdrive|programdata|allusersprofile|public)\b", re.I)
ANY_PATH = re.compile(r"(?<![A-Za-z])([A-Za-z]):[\\/][^\"'<>|&;\s]*|\"([A-Za-z]:[\\/][^\"]*)\"")


# written for the Windows command line: its own words at the start of a command, and %NAME%. Everything else runs in bash, which the models know best; for_bash turns paths with backslashes round.
CMD = re.compile(r"(^|[&|(]\s*)(dir|type|del|erase|copy|xcopy|robocopy|move|ren|rename|rd|md|start|setlocal|set(?=\s+(Q\b|\w+=))|if\s+(not\s+)?(exist|errorlevel)|if(?=\s+(/i\s+)?(not\s+)?Q==)|for(?=\s+(/\w\s+(Q\s+)?)?%)|"
                 r"findstr|cls|ver|where|title|chcp|call|ping\s+-n|cd\s+/d|(date|time)\s+/t|rmdir(?=\s+/\w)|mklink|echo\.(?=\s*(>|$|&)))(?![\w-])", re.I)
CMD_NAME = re.compile(r"%[A-Z_][A-Z0-9_]+%|%(path|temp|tmp|cd|errorlevel|username|userprofile|windir|appdata|localappdata|date|time|random)%")
BASH_ONLY = re.compile(r"\bfor\s+\w+\s+in\b|\$\(|\$\?|;\s*(do|then|fi|done)\b|\[\[\s")
QUOTED = re.compile(r"""(?P<end>"(?:[A-Za-z]:|\.{1,2})\\[^"$`\n]*(?<!\\)(?:\\\\)*\\"(?=[\s;&|)]|$))|(?<!\\)(?:\\\\)*\\['"]|'[^']*'|"(?:\\.|[^"\\])*\"""", re.S)  # outside quotes \' begins no text: 'it'\''s a\nb'
WIN_PATH = re.compile(r"(?<![\w\\/$}])(?:[A-Za-z]:|\.{1,2}|~|[\w.-]+)(?:\\[\w.*-]+)+\\?|(?<![\w\\/])[A-Za-z]:\\(?=\s|$)")
PYTHON3 = re.compile(r"((?:^|[&|;(\n])\s*(?:(?:\w+=\S*|time|then|do|else|exec|xargs|nohup|env|timeout\s+\d\w*)\s+)*)python3(?:\.\d+)?(?=\s|$)")  # Python for Windows has no program of this name, and most models write it
MSYS_PATH = re.compile(r"(?<![\w/.\-:~$}\\*?\]])(?:/cygdrive|/proc/cygdrive)?/([A-Za-z])(?=/|[\s\"';|&)>]|$)")

# programs of Windows that take switches with a slash. bash would hand over /F as the drive F: and "cmd /c dir" would only open an empty cmd; //F arrives as /F
SLASHED = re.compile(r"""(^|[&|;(\n]\s*|\b(?:then|do|else)\s+)((?:cmd|taskkill|tasklist|ipconfig|icacls|cacls|attrib|schtasks|shutdown|reg|net|sc|xcopy|robocopy|findstr|where|systeminfo|tree|msiexec|cscript|wscript|cl|link|msbuild|nmake|regsvr32|forfiles)(?:\.exe)?)((?:\s+(?:'[^']*'|"(?:\\.|[^"\\])*"|[^\s&|;<>()'"])+)+)""", re.I)
SWITCH = re.compile(r"""'[^']*'|"(?:\\.|[^"\\])*"|(?<=\s)/(?=[A-Za-z?][\w?-]*(?::|\s|$))""")


def shell_for(cmd):
    """Which shell a command is written for: bash or cmd. What stands between quotes (a path with backslashes, code) says nothing about it: CMD sees Q in its place."""
    if "<<" in cmd or any(m[0][0] == '"' and "\n" in m[0] for m in QUOTED.finditer(cmd)):  # a text over several lines; cmd would run the first line and drop the rest without a word
        return "bash"
    bare = QUOTED.sub("Q", cmd)
    return "cmd" if CMD_NAME.search(re.sub(r"'[^']*'", "Q", cmd)) or (CMD.search(bare) and not BASH_ONLY.search(bare)) else "bash"


def for_bash(cmd):
    """A command for bash with Windows habits in it: .\\src\\a.py becomes ./src/a.py, "E:\\AI\\" becomes "E:/AI/", >nul becomes >/dev/null. Texts between quotes and after <<EOF stay as they are."""
    out, at = [], 0
    while (m := HEREDOC.search(cmd, at)) and "<<" not in m[3]:  # after the last line of the text more commands may follow: cat > a.py <<EOF ... EOF, then python3 a.py
        head = cmd[at:m.start(4)]
        if re.search("[\"']", QUOTED.sub("", head)):  # -m "$(cat <<EOF: the rest begins inside quotes
            break
        out += [_for_bash(head), cmd[m.start(4):m.end()]]
        at = m.end()
    return "".join(out) + _for_bash(cmd[at:])


def _for_bash(cmd):
    cut = cmd.find("\n", cmd.find("<<")) if "<<" in cmd else len(cmd)
    cut = len(cmd) if cut < 0 else cut
    cmd = re.sub(r"(?<![\w\"'-])timeout(\.exe)?\s+/t\s+(\d+)(\s+/nobreak)?(?=[\s;&|)]|$)", r"sleep \2", cmd[:cut], flags=re.I) + cmd[cut:]  # bash has another timeout, and the one of Windows does not work without a keyboard
    cut = cmd.find("\n", cmd.find("<<")) if "<<" in cmd else len(cmd)
    cut = len(cmd) if cut < 0 else cut
    head = SLASHED.sub(lambda m: m[1] + m[2] + SWITCH.sub(lambda x: "//" if x[0] == "/" else x[0], m[3]), cmd[:cut])
    cmd, cut, out, at = head + cmd[cut:], len(head), [], 0

    def path(m):
        if "\\." in m[0] and re.search(r"(^|[\s|;&(])(e?grep|rg)(\s+-\S+)*\s+$", m.string[:m.start()]):  # grep foo\.bar src: a pattern, and foo/.bar would find nothing
            return m[0]
        return m[0].replace("\\", "\\\\" if re.match(r"HK(LM|CU|CR|U|CC|EY_\w+)\\", m[0], re.I) else "/")  # a place in the registry keeps its backslashes

    def turn(t):
        t = PYTHON3.sub(r"\1python", t)
        return re.sub(r">\s*nul(?=[\s;&|)]|$)", ">/dev/null", WIN_PATH.sub(path, t), flags=re.I)
    for m in QUOTED.finditer(cmd, 0, cut):
        out += [turn(cmd[at:m.start()]), m[0].replace("\\", "/") if m["end"] else m[0]]
        at = m.end()
    return "".join(out) + turn(cmd[at:cut]) + cmd[cut:]


SECRET_WORD = re.compile(r"api ?keys?[^\s]*\.txt|(?<=[\w$}-])(?<!process)(?<!meta)\.env(?=[\"']?(\s|$|[;&|)]))|(^|[\s/\\\"'=@:<(,])\.env\b(?!\.(example|sample|template|dist|defaults?)\b)|id_rsa|id_ed25519|\.(pem|pfx|kdbx)\b|\.git-credentials|\.netrc\b|\.pypirc\b|(^|[\s/\\\"'=@:<(,])credentials\.(json|ini|txt|xml|db|ya?ml|toml|csv)\b|[/\\]\.aws[/\\]|[/\\]credentials\b(?!\.(py|js|ts|cs|go|rs|java|md)\b)|login data", re.I)
SECRET_NAMES = (".env", ".env.local", "id_rsa", "id_ed25519", ".git-credentials")
SHARE = re.compile(r"(^|[\s\"'=(,>@])(\\\\[\w.$-]+\\|//[\w.$-]+/)[^\s\"'|;&]*")  # a folder of another computer, \\\\name\\folder


def hidden_secret(cmd):
    """A pattern that is written around the name of a secret file: cat .e*, cat id_r??, cat .{env,x}"""
    if any(fnmatch.fnmatch(n, m[1] + x + m[3]) for m in re.finditer(r"((?<![\w.*?-])[\w.*?-]*|(?<=\}))\{([^{}\s]*,[^{}\s]*)\}([\w.*?-]*)", cmd) for x in m[2].split(",") for n in SECRET_NAMES if (m[1] + x)[:1] not in ("*", "")):
        return True
    return any(re.search(r"[*?\[]", t) and re.match(r"[.\w]", t) and any(fnmatch.fnmatch(n, t) for n in SECRET_NAMES)
               for t in (re.split(r"[/\\]", w)[-1] for w in re.split(r"[\s\"'|;&<>=]+", cmd)) if not t.startswith("*"))


# only the name counts here, not what is in the file: ls -la .env*, echo ".env" >> .gitignore
NAMES_ONLY = re.compile(r"\s*((ls|dir|test|\[|find(?!.*\s-(exec|ok|fprint|delete))|git\s+(status|check-ignore|ls-files))\s[^<>`()]*$|(echo|printf)\s[^<>`()]*(>>?\s*[\"']?\.(git|docker)ignore[\"']?\s*)?$)", re.I)


def opens_secret(cmd):
    """Does the command name a file with secrets, in another way than to say or to look whether it is there?"""
    if not re.search(r"[$`]|\b(xargs|for|while|read)\b", cmd):
        cmd = "\n".join(x for x in re.split(r"&&|\|\||[|;&\n]", cmd) if not NAMES_ONLY.match(x))
    return bool(SECRET_WORD.search(cmd)) or hidden_secret(cmd)


def leaves(cmd):
    """Does a relative path of the command lead out of the folder: ../x, ~/x, a/../../x, \\x, E:x, %APPDATA%\\x"""
    cmd = re.sub(r"(^\s*cd\s+(?!\.\.|[\\/~$%])[^\s;&|]+\s*(&&|;).*?)(&&|;)\s*cd\s+(\.\.[\\/]?)\s*$", r"\1", cmd, flags=re.S)  # cd web && npm run build && cd ..: nothing comes after it
    if re.search(r"(^|[\s\"'=])(\.\.(?=[\"'])|(\.\.|~|\$\{?(HOME|USERPROFILE|APPDATA|LOCALAPPDATA)\}?|%(HOMEPATH|USERPROFILE|APPDATA|LOCALAPPDATA)%)([\\/]|\s|$))", cmd, re.I):
        return True
    if shell_for(cmd) == "bash" and re.search(r"(^|[&|;(\n]\s*)(cp|mv|ln|touch|mkdir|tee|cd)\s([^|;&\n]*\s)?[\"']?/((?!(dev/(null|stdout|stderr)|tmp)\b)\w{2,}|(?=[\"'\s]|$))|>\s*[\"']?/(?!(dev/(null|stdout|stderr)|tmp)\b)\w{2,}", cmd):  # /usr/bin and / are folders of the Git that belongs to VOSA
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
        if (re.match(r"(.*[&|;]\s*)?(cat|tee)\b[^|;&]*$", first) or re.search(r"\bgit\s+commit\b[^|;&]*\s-\w*m\s*\"\$\(\s*cat\s*$", first)) and (m[1] or not re.search(r"\$\(|`", m[4])) and not re.search(r"\|\s*\S", m[3]):
            return "<<" + m[2] + m[3]  # the content of a file, like in write_file
        if re.search(r"\b(python|py|node)(\.exe)?\b[^|;&]*$", first):
            code.append(m[4])
            return "<<" + m[2] + m[3]
        return m[0]
    return HEREDOC.sub(take, cmd), "\n".join(code)


# programs whose quoted words are never run: what is looked for, the message of a commit
WORDS = re.compile(r"\s*(cd\s+\S+\s*$|(e|f)?grep\b|rg\b|findstr\b|Select-String\b|jq\b|git\s+(commit|tag|log|grep)\b)", re.I)
SAYS = re.compile(r"\s*(echo|printf)\b", re.I)  # but not inside $(...), where the text may be run
MESSAGE = re.compile(r"\s*git\s[^|;&]*\s(-\w*m|--message)[\s=]*$")  # what follows is a message, whatever it looks like
RUNS = re.compile(r"\|\s*(sudo\s+)?((ba|da|z)?sh|cmd|powershell|pwsh|python|py|node|perl|xargs|iex)\b", re.I)


def without_words(cmd):
    """The command without texts that are only looked for or only say something: "eval" in grep "eval(" src, a semicolon in git commit -m "a; b".
    Read letter by letter like the shell does it; at anything unusual the command stays as it is, and the rules see every word."""
    bash = shell_for(cmd) == "bash"
    if "<<" in cmd or (re.search(r"(^|\s)#", cmd) if bash else "^" in cmd) or RUNS.search(cmd):
        return cmd
    out, i, start = [], 0, 0  # start: where in out the running command of the chain begins
    while i < len(cmd):
        c = cmd[i]
        if bash and c == "\\":
            out.append(cmd[i:i + 2])
            i += 2
        elif bash and c == "$" and cmd[i + 1:i + 2] in ("'", '"'):  # $'...' has rules of its own; "x$" ends in a quote and does not come here
            return cmd
        elif c == '"' or bash and c == "'":
            j = i + 1
            while j < len(cmd) and cmd[j] != c:
                j += 2 if bash and c == '"' and cmd[j] == "\\" else 1
            if j >= len(cmd):
                return cmd
            t = cmd[i + 1:j]
            whole = (i == 0 or cmd[i - 1] in " \t=" or re.search(r"\s-[SG]$", cmd[:i])) and not re.search(r">\s*$", cmd[:i]) and (j + 1 == len(cmd) or cmd[j + 1] in " \t\n;|&)")
            before = "".join(out[start:])
            says = MESSAGE.match(before) or WORDS.match(before) and not t.startswith(("-", "/")) and not SECRET_WORD.search(t) and not re.search(r"(?<![A-Za-z])[A-Za-z]:[\\/]|\.\.|~|\\\\\w|//", t)
            says = says or bash and c == "'" and re.match(r"\s*awk(\s+-F\s*\S+)*\s+$", before) and not re.search(r"[|>@]|system|getline|ENVIRON", t)  # a program of awk that only prints
            says = says or SAYS.match(before) and not SECRET_WORD.search(t) and (start == 0 or out[start - 1] not in "(`")
            runs = c == '"' and re.search(r"\$\(|`", re.sub(r"\\.", "", t, flags=re.S) if bash else t)  # `date` in a text is run, \`date\` is not
            out.append(c + ("text" if whole and says and not runs else t) + c)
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
        old = [m.span() for m in re.finditer(r"""\bcmd(\.exe)?\s+//?\w+\s+("(\\.|[^"\\])*"|[^&|;\n]*)""", cmd, re.I)]  # in the words for cmd /s is a switch, not the drive S:
        cmd = MSYS_PATH.sub(lambda m: m[0] if cmd[m.end():m.end() + 1] != "/" and any(a <= m.start() < b for a, b in old) else f"{m[1]}:" + ("" if cmd[m.end():m.end() + 1] == "/" else "/"), cmd)
    elif "^" in cmd:  # r^eg is reg
        cmd = re.sub(r"\^(.)", r"\1", cmd)
    cmd = re.sub(r"(?<=\w)(''|\"\")(?=\w)", "", without_words(cmd))
    cmd = re.sub(r"(?<=[\w.])([\"'])([\w.-]*)\1|(?<![\w\"'])([\"'])([\w.-]+)\3(?=[\w.])", lambda m: m[2] or m[4] or "", cmd)  # .e"nv" is .env
    cmd = re.sub(r"(^|[&|;(\n]\s*)([\"'])([\w.:~/\\-]+)\2(?=\s|$)", r"\1\3", cmd)  # "rm" -rf is rm -rf
    cmd = re.sub(r"(?<=\s)([\"'])(-[^\s\"']*)\1", r"\2", cmd)
    return re.sub(r"\s*(\d?>{1,2}\s*(/dev/null|nul|&\d)|&>\s*/dev/null)(?=[\s;&|)]|$)", "", cmd, flags=re.I)


VARIABLE = re.compile(r"(%\w+%|\$\w+|\$\{\w+\})(?=[\\/]|$)")


def norm(p, base=None, command=False):
    p = str(p).strip().strip('"')
    if command:
        p = os.path.expandvars(p)
    elif m := VARIABLE.match(p):  # only a whole folder at the start: "$path.tsx" and "100%.txt" are names of files
        p = os.path.expandvars(m[0]) + p[m.end():]
    p = re.sub(r"^/([A-Za-z])(?=/|$)", r"\1:", p)  # /e/project/a.py, as bash says it with pwd
    p = p.replace("/", "\\") + ("\\" if re.fullmatch("[A-Za-z]:", p) else "")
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


GIT_FIRST = r"\bgit((\s+(--no-pager|-P|-C\s+(\"[^\"]*\"|'[^']*'|[^\s\"']+)%s))+)(?=\s)"  # what may stand between git and its command


def classify_command(cmd):
    cmd, code = without_texts(plain(cmd))
    cmd = re.sub(GIT_FIRST % "", "git", cmd.replace("\\;", " "))  # the end of find -exec is not the end of the command
    if SYSTEM.search(cmd) or SYSTEM.search(code):
        return "system"
    if DANGER.search(re.sub(GIT_FIRST % r"|-c\s+[^\s]+", "git", cmd)) or DANGER.search(code):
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
        out["history"] = kind != "read" and any(".git" in (x.lower().split(":")[0].rstrip(". ") for x in p.parts) for p in paths)
    elif module == "commands":
        c = classify_command(action["command"])
        out["class"] = c = c if c in ("danger", "system") or not action.get("who") else "unknown"  # a tool of a plugin: words in its arguments make it no download and no install
        cmd, code = without_texts(plain(action["command"]))
        cmd += "\n" + code
        if c == "system":
            out["protected"], out["why"] = "c-drive", "It would change Windows itself."
        elif c != "read" and SYS_PATH.search(cmd):
            out["protected"], out["why"] = "c-drive", "It names a place on the C: drive."
        found = [m[2] or m[0] for m in ANY_PATH.finditer(cmd)]
        out["share"] = any(not inside(re.sub(r"/", r"\\", m[0].strip(" \"'=(,>@")), project) for m in SHARE.finditer(cmd))
        out["outside"] = out["share"] or c != "read" and (any(not inside(norm(p, command=True), project) for p in found) or leaves(cmd))
        out["secret"] = opens_secret(cmd)
        out["history"] = bool(re.search(r"(^|[&|;(\n]\s*)(cp|mv|copy|xcopy|move|ren|touch)\b[^|;&\n]*[\s\"'\\/]\.git([\s\"'\\/]|$)", cmd, re.I))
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
