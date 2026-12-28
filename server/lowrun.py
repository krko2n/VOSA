"""Run a command at Low integrity (Windows Mandatory Integrity Control). No admin needed.

A Low-integrity process can read almost everything, but Windows refuses its writes to every
object that is not labelled Low: nearly all of C:, the user's profile, HKCU (except
Software\\AppDataLow), other drives. The stack labels only its own SSD folders Low
(tools\\label-low.cmd), so agents started through this file can write there and nowhere else.
This is enforced by the OS, not by command patterns.

usage: python -I lowrun.py <program> [args...]
       python -I lowrun.py --check          prints this process's and a Low child's integrity level
The child inherits the environment, the working folder and stdin/stdout/stderr. lowrun waits for
it and exits with its exit code; a job object kills the child if lowrun is killed (Stop.cmd).
"""
import ctypes
import ctypes.wintypes as wt
import os
import subprocess
import sys

advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

# 64-bit handles: declare types, or ctypes truncates them to 32-bit ints
kernel32.GetCurrentProcess.restype = wt.HANDLE
kernel32.GetStdHandle.restype = wt.HANDLE
kernel32.CreateJobObjectW.restype = wt.HANDLE
kernel32.SetInformationJobObject.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p, wt.DWORD]
kernel32.AssignProcessToJobObject.argtypes = [wt.HANDLE, wt.HANDLE]
kernel32.ResumeThread.argtypes = [wt.HANDLE]
kernel32.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
kernel32.GetExitCodeProcess.argtypes = [wt.HANDLE, ctypes.POINTER(wt.DWORD)]
advapi32.OpenProcessToken.argtypes = [wt.HANDLE, wt.DWORD, ctypes.POINTER(wt.HANDLE)]
advapi32.DuplicateTokenEx.argtypes = [wt.HANDLE, wt.DWORD, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.POINTER(wt.HANDLE)]
advapi32.SetTokenInformation.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p, wt.DWORD]
advapi32.GetLengthSid.argtypes = [ctypes.c_void_p]
advapi32.ConvertStringSidToSidW.argtypes = [wt.LPCWSTR, ctypes.POINTER(ctypes.c_void_p)]
advapi32.CreateProcessAsUserW.argtypes = [wt.HANDLE, wt.LPCWSTR, ctypes.c_wchar_p, ctypes.c_void_p, ctypes.c_void_p, wt.BOOL,
                                          wt.DWORD, ctypes.c_void_p, wt.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p]

TOKEN_ASSIGN_PRIMARY, TOKEN_DUPLICATE, TOKEN_QUERY, TOKEN_ADJUST_DEFAULT = 0x1, 0x2, 0x8, 0x80
SECURITY_IMPERSONATION, TOKEN_PRIMARY, TOKEN_INTEGRITY_LEVEL = 2, 1, 25
SE_GROUP_INTEGRITY = 0x20
CREATE_UNICODE_ENVIRONMENT, CREATE_SUSPENDED = 0x400, 0x4
STARTF_USESTDHANDLES = 0x100
INFINITE = 0xFFFFFFFF
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
JobObjectExtendedLimitInformation = 9


class SID_AND_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("Sid", ctypes.c_void_p), ("Attributes", wt.DWORD)]


class TOKEN_MANDATORY_LABEL(ctypes.Structure):
    _fields_ = [("Label", SID_AND_ATTRIBUTES)]


class STARTUPINFO(ctypes.Structure):
    _fields_ = [("cb", wt.DWORD), ("lpReserved", wt.LPWSTR), ("lpDesktop", wt.LPWSTR), ("lpTitle", wt.LPWSTR),
                ("dwX", wt.DWORD), ("dwY", wt.DWORD), ("dwXSize", wt.DWORD), ("dwYSize", wt.DWORD),
                ("dwXCountChars", wt.DWORD), ("dwYCountChars", wt.DWORD), ("dwFillAttribute", wt.DWORD),
                ("dwFlags", wt.DWORD), ("wShowWindow", wt.WORD), ("cbReserved2", wt.WORD),
                ("lpReserved2", ctypes.c_void_p), ("hStdInput", wt.HANDLE), ("hStdOutput", wt.HANDLE), ("hStdError", wt.HANDLE)]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [("hProcess", wt.HANDLE), ("hThread", wt.HANDLE), ("dwProcessId", wt.DWORD), ("dwThreadId", wt.DWORD)]


class IO_COUNTERS(ctypes.Structure):
    _fields_ = [(n, ctypes.c_ulonglong) for n in ("r", "w", "o", "rb", "wb", "ob")]


class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
                ("LimitFlags", wt.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t), ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wt.DWORD), ("Affinity", ctypes.c_size_t), ("PriorityClass", wt.DWORD), ("SchedulingClass", wt.DWORD)]


class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION), ("IoInfo", IO_COUNTERS),
                ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]


def fail(what):
    raise OSError(ctypes.get_last_error(), f"{what} failed: {ctypes.FormatError(ctypes.get_last_error())}")


def low_token():
    tok = wt.HANDLE()
    if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(),
                                     TOKEN_DUPLICATE | TOKEN_QUERY | TOKEN_ADJUST_DEFAULT | TOKEN_ASSIGN_PRIMARY, ctypes.byref(tok)):
        fail("OpenProcessToken")
    new = wt.HANDLE()
    if not advapi32.DuplicateTokenEx(tok, 0, None, SECURITY_IMPERSONATION, TOKEN_PRIMARY, ctypes.byref(new)):
        fail("DuplicateTokenEx")
    sid = ctypes.c_void_p()
    if not advapi32.ConvertStringSidToSidW("S-1-16-4096", ctypes.byref(sid)):  # Low Mandatory Level
        fail("ConvertStringSidToSidW")
    tml = TOKEN_MANDATORY_LABEL()
    tml.Label.Sid = sid
    tml.Label.Attributes = SE_GROUP_INTEGRITY
    size = ctypes.sizeof(tml) + advapi32.GetLengthSid(sid)
    if not advapi32.SetTokenInformation(new, TOKEN_INTEGRITY_LEVEL, ctypes.byref(tml), size):
        fail("SetTokenInformation")
    return new


def run_low(argv):
    cmdline = subprocess.list2cmdline(argv)
    si = STARTUPINFO()
    si.cb = ctypes.sizeof(si)
    si.dwFlags = STARTF_USESTDHANDLES
    si.hStdInput = kernel32.GetStdHandle(-10)
    si.hStdOutput = kernel32.GetStdHandle(-11)
    si.hStdError = kernel32.GetStdHandle(-12)
    pi = PROCESS_INFORMATION()
    env = "".join(f"{k}={v}\0" for k, v in os.environ.items()) + "\0"
    envbuf = ctypes.create_unicode_buffer(env, len(env))
    if not advapi32.CreateProcessAsUserW(low_token(), None, ctypes.create_unicode_buffer(cmdline), None, None, True,
                                         CREATE_UNICODE_ENVIRONMENT | CREATE_SUSPENDED, envbuf, os.getcwd(),
                                         ctypes.byref(si), ctypes.byref(pi)):
        fail("CreateProcessAsUserW")
    job = kernel32.CreateJobObjectW(None, None)
    info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
    info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    kernel32.SetInformationJobObject(job, JobObjectExtendedLimitInformation, ctypes.byref(info), ctypes.sizeof(info))
    kernel32.AssignProcessToJobObject(job, pi.hProcess)
    kernel32.ResumeThread(pi.hThread)
    kernel32.WaitForSingleObject(pi.hProcess, INFINITE)
    code = wt.DWORD()
    kernel32.GetExitCodeProcess(pi.hProcess, ctypes.byref(code))
    return code.value


if __name__ == "__main__":
    if not sys.argv[1:]:
        sys.exit(__doc__)
    if sys.argv[1] == "--check":
        sys.exit(run_low(["whoami", "/groups", "/fo", "csv", "/nh"]))
    sys.exit(run_low(sys.argv[1:]))
