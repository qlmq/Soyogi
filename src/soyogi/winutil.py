"""Processes, administrator rights and autostart (Task Scheduler)."""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
from ctypes import wintypes
from pathlib import Path
from xml.sax.saxutils import escape

from soyogi import APP_NAME
from soyogi.config import data_dir

TASK_NAME = APP_NAME
SW_SHOWNORMAL = 1
SYNCHRONIZE = 0x00100000
ERROR_ALREADY_EXISTS = 183

_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel32.OpenProcess.restype = wintypes.HANDLE
_kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
_kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
_kernel32.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
_kernel32.CreateMutexW.restype = wintypes.HANDLE


def is_admin() -> bool:
    return bool(ctypes.windll.shell32.IsUserAnAdmin())


def _pythonw() -> str:
    return str(Path(sys.prefix) / "Scripts" / "pythonw.exe")


def launch_app(args: list[str] | None = None) -> None:
    """Open the window. It keeps running after the terminal it was started from is closed."""
    subprocess.Popen(
        [_pythonw(), "-m", "soyogi", *(args or [])],
        creationflags=subprocess.DETACHED_PROCESS,
        close_fds=True,
    )


def wait_for_exit(pid: int, timeout_ms: int = 30_000) -> bool:
    """Wait for a process to exit. Returns at once if it already has."""
    handle = _kernel32.OpenProcess(SYNCHRONIZE, False, pid)
    if not handle:
        return True
    try:
        return _kernel32.WaitForSingleObject(handle, timeout_ms) == 0
    finally:
        _kernel32.CloseHandle(handle)


def claim(name: str) -> bool:
    """Whether this is the only process that has claimed the name. Held until the process ends."""
    handle = _kernel32.CreateMutexW(None, False, f"Local\\{name}")
    # There is no handle if the other process runs with more rights than this one
    return bool(handle) and ctypes.get_last_error() != ERROR_ALREADY_EXISTS


def set_app_id() -> None:
    """Keeps Python's icon off the taskbar. The same value as in tools/make_shortcut.ps1."""
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_NAME)


def relaunch_as_admin(args: list[str]) -> bool:
    """Start again as administrator after a UAC prompt. False if it was declined."""
    params = subprocess.list2cmdline(["-m", "soyogi", *args])
    result = ctypes.windll.shell32.ShellExecuteW(
        None, "runas", _pythonw(), params, None, SW_SHOWNORMAL
    )
    return result > 32


def _schtasks(*args: str) -> bool:
    result = subprocess.run(
        ["schtasks", *args], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW
    )
    return result.returncode == 0


def task_exists() -> bool:
    return _schtasks("/query", "/tn", TASK_NAME)


def run_task() -> bool:
    return _schtasks("/run", "/tn", TASK_NAME)


def delete_task() -> bool:
    return _schtasks("/delete", "/tn", TASK_NAME, "/f")


def create_task() -> bool:
    """Register a task that starts the app elevated at logon (needs administrator rights)."""
    user = escape(f"{os.environ['USERDOMAIN']}\\{os.environ['USERNAME']}")
    # With just schtasks arguments, the task would be killed after 72 hours; XML can lift that
    xml = f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <Triggers><LogonTrigger><UserId>{user}</UserId></LogonTrigger></Triggers>
  <Principals><Principal id="Author">
    <UserId>{user}</UserId>
    <LogonType>InteractiveToken</LogonType>
    <RunLevel>HighestAvailable</RunLevel>
  </Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>5</Priority>
  </Settings>
  <Actions Context="Author"><Exec>
    <Command>{escape(_pythonw())}</Command>
    <Arguments>-m soyogi --tray</Arguments>
  </Exec></Actions>
</Task>"""
    path = data_dir() / "task.xml"
    path.write_text(xml, encoding="utf-16")
    try:
        return _schtasks("/create", "/tn", TASK_NAME, "/xml", str(path), "/f")
    finally:
        path.unlink()
