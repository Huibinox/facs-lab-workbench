"""Track only the isolated Chromium window started by this Workbench session."""
import ctypes
from ctypes import wintypes as w
import os
from pathlib import Path
import subprocess
import time
import tempfile

def window_for(pid):
    user = ctypes.WinDLL('user32',use_last_error=True)
    callback = ctypes.WINFUNCTYPE(w.BOOL,w.HWND,w.LPARAM)
    user.GetWindowThreadProcessId.argtypes = [w.HWND,ctypes.POINTER(w.DWORD)]
    user.IsWindowVisible.argtypes = [w.HWND]
    user.GetClassNameW.argtypes = [w.HWND,w.LPWSTR,ctypes.c_int]
    user.EnumWindows.argtypes=[callback,w.LPARAM]
    result=[]
    @callback
    def visit(hwnd,_):
        owner=w.DWORD()
        user.GetWindowThreadProcessId(hwnd,ctypes.byref(owner))
        if owner.value==pid and user.IsWindowVisible(hwnd):
            name=ctypes.create_unicode_buffer(128)
            user.GetClassNameW(hwnd,name,len(name))
            if name.value.startswith('Chrome_WidgetWin_'):
                result.append(hwnd)
        return True
    user.EnumWindows(visit,0)
    return result[0] if result else None

def watch(proc,marker,clock=time.monotonic,sleep=time.sleep,find=window_for):
    start=clock()
    last=None
    handle=None
    try:
        while proc.poll() is None:
            hwnd=find(proc.pid)
            now=clock()
            if hwnd:
                last=now
                if handle!=hwnd:
                    marker.write_text(f'{proc.pid} {hwnd}',encoding='ascii')
                    handle=hwnd
            elif last is not None and now-last>=3:
                return 0
            elif last is None and now-start>=90:
                raise RuntimeError('90 秒内未检测到工作台窗口，请检查 Chrome 或 Edge 后重新启动。')
            sleep(.5)
        return proc.returncode
    finally:
        marker.unlink(missing_ok=True)

def run(argv):
    marker=Path(os.environ['FACS_SYSTEM_ROOT'])/'workbench-window.txt'
    profile=tempfile.TemporaryDirectory(prefix='facs-lab-window-',ignore_cleanup_errors=True)
    try:
        proc=subprocess.Popen([*argv,'--user-data-dir='+profile.name],stderr=subprocess.DEVNULL,
                              stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL)
        return watch(proc,marker)
    finally:
        if 'proc' not in locals() or proc.poll() is not None:
            profile.cleanup()
        else:
            profile._finalizer.detach()
