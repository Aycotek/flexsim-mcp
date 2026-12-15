"""Pilotage de la fenêtre FlexSim par messages Windows (sans souris ni capture).

Utilisé par le serveur MCP (server.py). Peut aussi s'exécuter seul pour explorer :
    python fswin.py windows      -> liste les contrôles de la fenêtre FlexSim
    python fswin.py toolbars     -> liste les boutons des barres d'outils
"""
import ctypes
import ctypes.wintypes as wt
import sys

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WM_SETTEXT = 0x000C
WM_GETTEXT = 0x000D
WM_GETTEXTLENGTH = 0x000E
WM_COMMAND = 0x0111
BM_CLICK = 0x00F5
TB_GETBUTTON = 0x0417
TB_BUTTONCOUNT = 0x0418
TB_GETBUTTONTEXTW = 0x044B

PROCESS_VM_OPERATION = 0x0008
PROCESS_VM_READ = 0x0010
PROCESS_VM_WRITE = 0x0020
PROCESS_QUERY_INFORMATION = 0x0400
MEM_COMMIT = 0x1000
MEM_RELEASE = 0x8000
PAGE_READWRITE = 0x04

WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

user32.EnumWindows.argtypes = [WNDENUMPROC, wt.LPARAM]
user32.EnumChildWindows.argtypes = [wt.HWND, WNDENUMPROC, wt.LPARAM]
user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.GetParent.argtypes = [wt.HWND]
user32.GetParent.restype = wt.HWND
user32.IsWindowVisible.argtypes = [wt.HWND]
user32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
user32.SendMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.SendMessageW.restype = ctypes.c_ssize_t
user32.SendMessageTimeoutW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM, wt.UINT, wt.UINT, ctypes.POINTER(ctypes.c_size_t)]
user32.SendMessageTimeoutW.restype = ctypes.c_ssize_t
user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
kernel32.OpenProcess.restype = wt.HANDLE
kernel32.VirtualAllocEx.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_size_t, wt.DWORD, wt.DWORD]
kernel32.VirtualAllocEx.restype = ctypes.c_void_p
kernel32.VirtualFreeEx.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_size_t, wt.DWORD]
kernel32.ReadProcessMemory.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
kernel32.WriteProcessMemory.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
kernel32.CloseHandle.argtypes = [wt.HANDLE]

SCI_GETLENGTH = 2006
SCI_SETTEXT = 2181
SCI_GETTEXT = 2182


def _text(hwnd):
    buf = ctypes.create_unicode_buffer(256)
    user32.GetWindowTextW(hwnd, buf, 256)
    return buf.value


def _cls(hwnd):
    buf = ctypes.create_unicode_buffer(128)
    user32.GetClassNameW(hwnd, buf, 128)
    return buf.value


def _rect(hwnd):
    r = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return (r.left, r.top, r.right - r.left, r.bottom - r.top)


def _classname(hwnd):
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def find_main_window():
    """Fenêtre principale de FlexSim (titre « Autodesk FlexSim ... »)."""
    found = []

    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd) and _text(hwnd).startswith("Autodesk FlexSim") \
                and _classname(hwnd) == "CWindowMainAppWnd":
            found.append(hwnd)
        return True

    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return found[0] if found else None


def children(root):
    """Tous les descendants : liste de dicts (hwnd, parent, cls, text, visible, rect)."""
    out = []

    def cb(hwnd, _):
        out.append({
            "hwnd": hwnd,
            "parent": user32.GetParent(hwnd),
            "cls": _cls(hwnd),
            "text": _text(hwnd),
            "visible": bool(user32.IsWindowVisible(hwnd)),
            "rect": _rect(hwnd),
        })
        return True

    user32.EnumChildWindows(root, WNDENUMPROC(cb), 0)
    return out


class TBBUTTON(ctypes.Structure):
    _fields_ = [("iBitmap", ctypes.c_int), ("idCommand", ctypes.c_int),
                ("fsState", ctypes.c_ubyte), ("fsStyle", ctypes.c_ubyte),
                ("bReserved", ctypes.c_ubyte * 6), ("dwData", ctypes.c_size_t),
                ("iString", ctypes.c_ssize_t)]


def toolbar_buttons(tb_hwnd):
    """Boutons d'une barre ToolbarWindow32 d'un autre processus : [(index, idCommand, texte)]."""
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(tb_hwnd, ctypes.byref(pid))
    hproc = kernel32.OpenProcess(PROCESS_VM_OPERATION | PROCESS_VM_READ | PROCESS_VM_WRITE | PROCESS_QUERY_INFORMATION, False, pid.value)
    if not hproc:
        return []
    remote = kernel32.VirtualAllocEx(hproc, None, 4096, MEM_COMMIT, PAGE_READWRITE)
    res = []
    try:
        n = user32.SendMessageW(tb_hwnd, TB_BUTTONCOUNT, 0, 0)
        for i in range(n):
            user32.SendMessageW(tb_hwnd, TB_GETBUTTON, i, remote)
            b = TBBUTTON()
            got = ctypes.c_size_t()
            kernel32.ReadProcessMemory(hproc, remote, ctypes.byref(b), ctypes.sizeof(b), ctypes.byref(got))
            ln = user32.SendMessageW(tb_hwnd, TB_GETBUTTONTEXTW, b.idCommand, remote)
            txt = ""
            if 0 < ln < 1000:
                buf = ctypes.create_unicode_buffer(ln + 1)
                kernel32.ReadProcessMemory(hproc, remote, buf, (ln + 1) * 2, ctypes.byref(got))
                txt = buf.value
            res.append((i, b.idCommand, txt))
    finally:
        kernel32.VirtualFreeEx(hproc, remote, 0, MEM_RELEASE)
        kernel32.CloseHandle(hproc)
    return res


def click_toolbar(tb_hwnd, id_command):
    """Clic sur un bouton de barre d'outils : WM_COMMAND envoyé au parent, sans souris."""
    parent = user32.GetParent(tb_hwnd)
    return user32.PostMessageW(parent, WM_COMMAND, id_command & 0xFFFF, tb_hwnd)


def set_text(hwnd, text):
    """Remplace le texte d'un contrôle (éditeur Scintilla, zone de saisie)."""
    buf = ctypes.create_unicode_buffer(text)
    res = ctypes.c_size_t()
    user32.SendMessageTimeoutW(hwnd, WM_SETTEXT, 0, ctypes.cast(buf, ctypes.c_void_p).value, 0x0002, 5000, ctypes.byref(res))
    return res.value


def get_text(hwnd, maxlen=200000):
    res = ctypes.c_size_t()
    user32.SendMessageTimeoutW(hwnd, WM_GETTEXTLENGTH, 0, 0, 0x0002, 3000, ctypes.byref(res))
    n = min(int(res.value), maxlen)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.SendMessageTimeoutW(hwnd, WM_GETTEXT, n + 1, ctypes.cast(buf, ctypes.c_void_p).value, 0x0002, 3000, ctypes.byref(res))
    return buf.value


def click_button(hwnd):
    return user32.PostMessageW(hwnd, BM_CLICK, 0, 0)


def _open_process_of(hwnd):
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return kernel32.OpenProcess(PROCESS_VM_OPERATION | PROCESS_VM_READ | PROCESS_VM_WRITE | PROCESS_QUERY_INFORMATION, False, pid.value)


def sci_set_text(hwnd, text):
    """Remplace le texte d'un éditeur Scintilla d'un autre processus (UTF-8 copié en mémoire distante)."""
    data = text.encode("utf-8") + b"\x00"
    hproc = _open_process_of(hwnd)
    if not hproc:
        raise OSError("impossible d'ouvrir le processus FlexSim")
    remote = kernel32.VirtualAllocEx(hproc, None, len(data), MEM_COMMIT, PAGE_READWRITE)
    try:
        written = ctypes.c_size_t()
        kernel32.WriteProcessMemory(hproc, remote, data, len(data), ctypes.byref(written))
        res = ctypes.c_size_t()
        user32.SendMessageTimeoutW(hwnd, SCI_SETTEXT, 0, remote, 0x0002, 10000, ctypes.byref(res))
    finally:
        kernel32.VirtualFreeEx(hproc, remote, 0, MEM_RELEASE)
        kernel32.CloseHandle(hproc)


def sci_get_text(hwnd):
    """Lit le texte d'un éditeur Scintilla d'un autre processus."""
    res = ctypes.c_size_t()
    user32.SendMessageTimeoutW(hwnd, SCI_GETLENGTH, 0, 0, 0x0002, 5000, ctypes.byref(res))
    n = int(res.value)
    hproc = _open_process_of(hwnd)
    remote = kernel32.VirtualAllocEx(hproc, None, n + 1, MEM_COMMIT, PAGE_READWRITE)
    try:
        user32.SendMessageTimeoutW(hwnd, SCI_GETTEXT, n + 1, remote, 0x0002, 5000, ctypes.byref(res))
        buf = ctypes.create_string_buffer(n + 1)
        got = ctypes.c_size_t()
        kernel32.ReadProcessMemory(hproc, remote, buf, n + 1, ctypes.byref(got))
        return buf.value.decode("utf-8", errors="replace")
    finally:
        kernel32.VirtualFreeEx(hproc, remote, 0, MEM_RELEASE)
        kernel32.CloseHandle(hproc)


if __name__ == "__main__":
    main = find_main_window()
    if not main:
        print("FlexSim n'est pas ouvert")
        sys.exit(1)
    print("fenetre principale:", main, _text(main))
    mode = sys.argv[1] if len(sys.argv) > 1 else "windows"
    kids = children(main)
    if mode == "toolbars":
        for k in kids:
            if k["cls"] == "ToolbarWindow32":
                print(f"--- toolbar {k['hwnd']} parent={k['parent']} visible={k['visible']} rect={k['rect']}")
                for i, cid, txt in toolbar_buttons(k["hwnd"]):
                    print(f"     [{i}] id={cid} '{txt}'")
    else:
        flt = sys.argv[2] if len(sys.argv) > 2 else ""
        for k in kids:
            line = f"{k['hwnd']}|{k['parent']}|{k['cls']}|{k['text']}|{'V' if k['visible'] else '-'}|{k['rect']}"
            if not flt or flt.lower() in line.lower():
                print(line)
