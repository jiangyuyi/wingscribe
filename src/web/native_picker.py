"""Windows path picker without a dependency on embedded Python's Tk support."""
import base64
import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
import threading

_picker_lock = threading.Lock()


def is_interactive_desktop() -> bool:
    """Return True only when running on an interactive visible Default desktop."""
    if sys.platform != 'win32':
        return True
    try:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        uoi_flags = 1
        uoi_name = 2
        wsf_visible = 1

        class _UserObjectFlags(ctypes.Structure):
            _fields_ = [
                ('fInherit', ctypes.c_int),
                ('fReserved', ctypes.c_int),
                ('dwFlags', ctypes.c_uint),
            ]

        needed = ctypes.c_uint(0)
        flags = _UserObjectFlags()
        h_winsta = user32.GetProcessWindowStation()
        if not h_winsta or not user32.GetUserObjectInformationW(
            h_winsta, uoi_flags, ctypes.byref(flags), ctypes.sizeof(flags), ctypes.byref(needed)
        ):
            return False
        if not (flags.dwFlags & wsf_visible):
            return False

        h_desk = user32.GetThreadDesktop(kernel32.GetCurrentThreadId())
        buf = ctypes.create_unicode_buffer(256)
        if not h_desk or not user32.GetUserObjectInformationW(
            h_desk, uoi_name, buf, ctypes.sizeof(buf), ctypes.byref(needed)
        ):
            return False
        return buf.value.strip().lower() == 'default'
    except Exception:
        return False


SCRIPT = r'''
$ErrorActionPreference='Stop'
[Console]::InputEncoding=New-Object System.Text.UTF8Encoding($false)
[Console]::OutputEncoding=New-Object System.Text.UTF8Encoding($false)
$options=[Console]::In.ReadToEnd() | ConvertFrom-Json
Add-Type -AssemblyName System.Windows.Forms
$owner=New-Object System.Windows.Forms.Form
$owner.TopMost=$true
$owner.StartPosition='CenterScreen'
$owner.Width=1
$owner.Height=1
$owner.Opacity=0
$owner.ShowInTaskbar=$true
$owner.Show()
$owner.Activate()
if($options.kind -eq 'folder') {
 $dialog=New-Object System.Windows.Forms.FolderBrowserDialog
 $dialog.Description=$options.title
 if($options.initial -and (Test-Path -LiteralPath $options.initial -PathType Container)){
  $dialog.SelectedPath=$options.initial
 }
} else {
 if($options.kind -eq 'save') {
  $dialog=New-Object System.Windows.Forms.SaveFileDialog
  $dialog.DefaultExt='db'
  $dialog.OverwritePrompt=$false
 } else {$dialog=New-Object System.Windows.Forms.OpenFileDialog}
 $dialog.Title=$options.title
 $dialog.CheckFileExists=($options.kind -ne 'save')
 if($options.initial -and (Test-Path -LiteralPath $options.initial -PathType Container)){
  $dialog.InitialDirectory=$options.initial
 } elseif($options.initial) {
  $dialog.InitialDirectory=[IO.Path]::GetDirectoryName($options.initial)
  $dialog.FileName=[IO.Path]::GetFileName($options.initial)
 }
 $filters=@()
 foreach($extension in ($options.types -split '\|')) {
  if($extension -match '^[a-zA-Z0-9]+$'){$filters+= "$extension files (*.$extension)|*.$extension"}
 }
 $filters+='All files (*.*)|*.*'
 $dialog.Filter=$filters -join '|'
}
try {
 $selected=$null
 if($dialog.ShowDialog($owner) -eq [System.Windows.Forms.DialogResult]::OK){
  if($options.kind -eq 'folder'){$selected=$dialog.SelectedPath}else{$selected=$dialog.FileName}
 }
 @{path=$selected} | ConvertTo-Json -Compress
} finally {
 $dialog.Dispose()
 $owner.Dispose()
}
'''


def choose_path(kind: str, title: str, initial: str = '', types: str = '') -> str | None:
    """Return a selected local/UNC path, or None on explicit cancellation."""
    if kind not in ('folder', 'file', 'save'):
        raise ValueError('Unsupported picker kind')
    if not _picker_lock.acquire(blocking=False):
        raise RuntimeError('已有路径选择窗口正在打开，请先完成或关闭。')
    try:
        if initial:
            initial = str(Path(initial).absolute())
        executable = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
        result = subprocess.run(
            [str(executable), '-NoProfile', '-STA', '-EncodedCommand',
             base64.b64encode(SCRIPT.encode('utf-16le')).decode('ascii')],
            input=json.dumps(dict(kind=kind, title=title, initial=initial, types=types)).encode('utf-8'),
            capture_output=True,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        if result.returncode:
            raise RuntimeError('无法打开 Windows 路径选择窗口，请确认应用运行在已登录的桌面会话中。')
        try:
            path = json.loads(result.stdout.decode('utf-8-sig'))['path']
            if path is not None and not isinstance(path, str):
                raise ValueError('Invalid picker result')
            return path
        except (ValueError, KeyError) as exc:
            raise RuntimeError('路径选择窗口返回了无效结果，请重试。') from exc
    finally:
        _picker_lock.release()
