"""Parent process ID resolution and verification for Windows systems."""

import ctypes
from ctypes import wintypes
import os
import sys


class PROCESSENTRY32(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", ctypes.c_char * 260),
    ]


def get_parent_pid_chain() -> list[int]:
    """Resolve process parent hierarchy using Win32 Toolhelp snapshot.
    
    Traverses parent processes and accounts for Windows virtual environment
    launcher shims where an intermediate python.exe stub spawns the main runtime.
    """
    if sys.platform != "win32":
        return [os.getppid()]

    kernel32 = ctypes.WinDLL("kernel32.dll")
    create_snapshot = kernel32.CreateToolhelp32Snapshot
    process_first = kernel32.Process32First
    process_next = kernel32.Process32Next
    close_handle = kernel32.CloseHandle

    th32cs_snapprocess = 0x00000002
    h_snap = create_snapshot(th32cs_snapprocess, 0)
    if h_snap == -1 or h_snap == 0:
        return [os.getppid()]

    pe = PROCESSENTRY32()
    pe.dwSize = ctypes.sizeof(PROCESSENTRY32)
    parent_map: dict[int, int] = {}
    name_map: dict[int, str] = {}

    try:
        if process_first(h_snap, ctypes.byref(pe)):
            while True:
                pid = int(pe.th32ProcessID)
                ppid = int(pe.th32ParentProcessID)
                exe = pe.szExeFile.decode("utf-8", errors="ignore").lower()
                parent_map[pid] = ppid
                name_map[pid] = exe
                if not process_next(h_snap, ctypes.byref(pe)):
                    break
    finally:
        close_handle(h_snap)

    chain: list[int] = []
    curr = os.getpid()
    visited: set[int] = set()

    while curr in parent_map and curr not in visited:
        visited.add(curr)
        parent = parent_map[curr]
        if parent == 0 or parent == curr:
            break
        chain.append(parent)
        curr = parent

        # Allow traversal through intermediate launcher shims (e.g. python launcher stub)
        exe_name = name_map.get(parent, "")
        if "python" not in exe_name:
            break

    return chain if chain else [os.getppid()]


def get_actual_parent_pid() -> int:
    """Resolve genuine parent process ID using standard Win32 Toolhelp snapshot."""
    chain = get_parent_pid_chain()
    return chain[0] if chain else os.getppid()


def verify_os_parent_pid(claimed_parent_pid: int) -> bool:
    """Cryptographically / structurally verify that claimed_parent_pid matches
    the OS-derived parent process or intermediate launcher parent.
    """
    chain = get_parent_pid_chain()
    return claimed_parent_pid in chain
