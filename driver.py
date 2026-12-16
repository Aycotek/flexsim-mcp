"""Exécute du FlexScript dans la session FlexSim ouverte, via la fenêtre Script (messages Windows)."""
import ctypes
import ctypes.wintypes as wt
import time

import fswin

user32 = fswin.user32


def _layout():
    main = fswin.find_main_window()
    if not main:
        raise RuntimeError("FlexSim n'est pas ouvert")
    kids = fswin.children(main)
    by_parent = {}
    for k in kids:
        by_parent.setdefault(k["parent"], []).append(k)
    return main, kids, by_parent


def _descendants(h, by_parent):
    out = []
    for k in by_parent.get(h, []):
        out.append(k)
        out.extend(_descendants(k["hwnd"], by_parent))
    return out


def _script_panes(kids, by_parent):
    """Panneaux « Script » : (pane, éditeur Scintilla, bouton exécuter, champ valeur)."""
    panes = []
    for k in kids:
        if k["cls"] != "CWindowBtnBkColor" or k["text"] != "Script":
            continue
        direct = by_parent.get(k["hwnd"], [])
        edits = [c for c in direct if c["cls"] == "Edit"]
        buttons = sorted([c for c in direct if c["cls"] == "Button"], key=lambda c: c["rect"][0])
        scis = [d for d in _descendants(k["hwnd"], by_parent) if d["cls"] == "Scintilla"]
        if edits and len(buttons) >= 3 and scis:
            panes.append((k, scis[0], buttons[2], edits[0]))
    return panes


def _open_script_window(kids):
    for k in kids:
        if k["cls"] == "ToolbarWindow32":
            for _, cid, txt in fswin.toolbar_buttons(k["hwnd"]):
                if txt == "Script":
                    fswin.click_toolbar(k["hwnd"], cid)
                    return True
    return False


def find_script():
    """Renvoie le panneau Script utilisable ; l'ouvre si besoin."""
    for attempt in range(2):
        main, kids, by_parent = _layout()
        panes = _script_panes(kids, by_parent)
        # Préférence : panneau visible, sinon éditeur déjà dimensionné (pas 8x8 = jamais affiché).
        panes.sort(key=lambda p: (not p[0]["visible"], p[1]["rect"][2] <= 8))
        if panes and (panes[0][0]["visible"] or panes[0][1]["rect"][2] > 8):
            return panes[0]
        if attempt == 0 and not panes:
            _open_script_window(kids)
            time.sleep(2.0)
    # dernier recours : un panneau complet même masqué (les messages Windows passent quand même),
    # le plus récent d'abord ; on n'en ouvre pas un de plus (chaque clic empile un onglet vide)
    _, kids, by_parent = _layout()
    panes = _script_panes(kids, by_parent)
    if panes:
        return panes[-1]
    raise RuntimeError("fenêtre Script introuvable")


CONSOLES = ("Compiler Console", "System Console", "Output Console")


def _consoles(kids, by_parent):
    """Éditeurs Scintilla des onglets console : {nom: hwnd}.

    Seuls les onglets enfants d'un SysTabControl32 comptent : le cadre extérieur
    porte aussi le titre « Compiler Console » mais contient tous les onglets.
    """
    tabs = {k["hwnd"] for k in kids if k["cls"] == "SysTabControl32"}
    out = {}
    for k in kids:
        if k["cls"] == "CWindowBtnBkColor" and k["text"] in CONSOLES and k["parent"] in tabs:
            scis = [d for d in _descendants(k["hwnd"], by_parent) if d["cls"] == "Scintilla"]
            if scis:
                out[k["text"]] = scis[0]["hwnd"]
    return out


def _new_text(before, after):
    if after == before:
        return ""
    return after[len(before):].strip() if after.startswith(before) else after[-3000:].strip()


def _sci_length(hwnd):
    res = ctypes.c_size_t()
    user32.SendMessageTimeoutW(hwnd, fswin.SCI_GETLENGTH, 0, 0, 0x0002, 5000, ctypes.byref(res))
    return int(res.value)


MN_GETHMENU = 0x01E1
WM_KEYDOWN = 0x0100
VK_ESCAPE = 0x1B


def _flexsim_pid():
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(fswin.find_main_window(), ctypes.byref(pid))
    return pid.value


def close_popup_menus():
    """Ferme les menus contextuels (#32768) ouverts par FlexSim. Renvoie leur nombre."""
    pid = _flexsim_pid()
    found = []

    def cb(hwnd, _):
        p = wt.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
        if p.value == pid and user32.IsWindowVisible(hwnd) and fswin._cls(hwnd) == "#32768":
            found.append(hwnd)
        return True

    user32.EnumWindows(fswin.WNDENUMPROC(cb), 0)
    for m in found:
        user32.PostMessageW(m, WM_KEYDOWN, VK_ESCAPE, 0)
    return len(found)


def blocking_dialog():
    """Texte d'une boîte de dialogue ouverte par FlexSim (elle fige la simulation), sinon ""."""
    pid = _flexsim_pid()
    found = []

    def cb(hwnd, _):
        p = wt.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
        if p.value == pid and user32.IsWindowVisible(hwnd) and fswin._cls(hwnd) == "#32770":
            found.append(hwnd)
        return True

    user32.EnumWindows(fswin.WNDENUMPROC(cb), 0)
    if not found:
        return ""
    texts = [fswin.get_text(found[0])]

    def child(hwnd, _):
        if fswin._cls(hwnd) == "Static":
            texts.append(fswin.get_text(hwnd))
        return True

    user32.EnumChildWindows(found[0], fswin.WNDENUMPROC(child), 0)
    return " | ".join(" ".join(t.split()) for t in texts if t)


def accept_dialog():
    """Clique OK (BM_CLICK, sans souris) sur la boîte de dialogue de FlexSim ; renvoie son texte, "" s'il n'y en a pas."""
    text = blocking_dialog()
    if not text:
        return ""
    pid = _flexsim_pid()

    def on_button(btn, _):
        if fswin._cls(btn) == "Button" and fswin.get_text(btn).replace("&", "").strip().upper() in ("OK", "OUI", "YES"):
            fswin.click_button(btn)
            return False
        return True

    def cb(hwnd, _):
        p = wt.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
        if p.value == pid and user32.IsWindowVisible(hwnd) and fswin._cls(hwnd) == "#32770":
            user32.EnumChildWindows(hwnd, fswin.WNDENUMPROC(on_button), 0)
        return True

    user32.EnumWindows(fswin.WNDENUMPROC(cb), 0)
    return text


def close_dialog():
    """Ferme la boîte de dialogue d'information de FlexSim (WM_CLOSE, sans souris). Renvoie son texte, "" s'il n'y en a pas."""
    text = blocking_dialog()
    if not text:
        return ""
    pid = _flexsim_pid()

    def cb(hwnd, _):
        p = wt.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
        if p.value == pid and user32.IsWindowVisible(hwnd) and fswin._cls(hwnd) == "#32770":
            user32.PostMessageW(hwnd, 0x0010, 0, 0)
        return True

    user32.EnumWindows(fswin.WNDENUMPROC(cb), 0)
    return text


def wait_idle(timeout_s):
    """Attend que le thread d'interface de FlexSim soit libre (WM_NULL synchrone)."""
    res = ctypes.c_size_t()
    return bool(user32.SendMessageTimeoutW(fswin.find_main_window(), 0, 0, 0, 0x0002, int(timeout_s * 1000), ctypes.byref(res)))


SWP_FLAGS = 0x0001 | 0x0004 | 0x0010 | 0x4000  # NOSIZE, NOZORDER, NOACTIVATE, ASYNCWINDOWPOS
user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT]
user32.ScreenToClient.argtypes = [wt.HWND, ctypes.POINTER(wt.POINT)]
user32.GetParent.argtypes = [wt.HWND]
user32.GetParent.restype = wt.HWND


def _press(pane, button):
    """Clic logique sur un bouton FlexSim : WM_COMMAND au panneau.

    Le bouton Exécuter ouvre son menu « Debug » si le curseur n'est pas sur lui.
    Plutôt que de déplacer la souris de l'utilisateur, on glisse le bouton sous
    le curseur le temps du clic, puis on le remet à sa place.
    """
    # Coordonnées physiques : sans cela, la mise à l'échelle Windows décale le bouton d'un pixel.
    set_dpi = getattr(user32, "SetThreadDpiAwarenessContext", None)
    if set_dpi:
        set_dpi.argtypes, set_dpi.restype = [ctypes.c_void_p], ctypes.c_void_p
    previous = set_dpi(ctypes.c_void_p(-4)) if set_dpi else None
    try:
        parent = user32.GetParent(button)
        rect = wt.RECT()
        user32.GetWindowRect(button, ctypes.byref(rect))
        home = wt.POINT(rect.left, rect.top)
        user32.ScreenToClient(parent, ctypes.byref(home))
        cursor = wt.POINT()
        user32.GetCursorPos(ctypes.byref(cursor))
        target = wt.POINT(cursor.x - 8, cursor.y - (rect.bottom - rect.top) // 2)
        user32.ScreenToClient(parent, ctypes.byref(target))
        user32.SetWindowPos(button, None, target.x, target.y, 0, 0, SWP_FLAGS & ~0x4000)
        try:
            res = ctypes.c_size_t()
            user32.SendMessageTimeoutW(pane, fswin.WM_COMMAND, 0, button, 0x0002, 500, ctypes.byref(res))
        finally:
            user32.SetWindowPos(button, None, home.x, home.y, 0, 0, SWP_FLAGS)
    finally:
        if previous:
            set_dpi(previous)


def execute(code, timeout_s=120):
    """Exécute `code` (FlexScript) dans la fenêtre Script.

    Renvoie {"value": texte du champ résultat, "<console>": nouvelles lignes de chaque console}.
    """
    close_popup_menus()
    main = fswin.find_main_window()
    if main and not user32.IsWindowEnabled(main):
        dialog = blocking_dialog()
        if dialog and "recommended that you Compile First" in dialog:  # simple avis : OK, la commande continue
            accept_dialog()
            time.sleep(1.0)
            dialog = blocking_dialog()
        if dialog and "compiler detected syntax errors" in dialog:  # on refuse d'ouvrir Visual C++
            close_dialog()
            time.sleep(1.0)
            raise RuntimeError("erreur de syntaxe détectée à la compilation du modèle (boîte fermée) : voir flexsim_exec sur la Compiler Console ; ne pas appeler cmdcompile()")
        if dialog:
            if dialog.startswith(("AGV Deadlock", "Navigation Error")):  # simple information : fermée sans souris, le modèle reste à étudier
                close_dialog()
                time.sleep(1.0)
                raise RuntimeError(f"erreur AGV (boîte fermée) : {dialog}. Interblocage : ajouter un point de contrôle d'attente avant les postes ; route introuvable : vérifier que chaque poste est relié à un point de contrôle posé sur un chemin.")
            raise RuntimeError(f"FlexSim attend une réponse à une boîte de dialogue ({dialog}) : la fermer puis réessayer")
    if main and user32.IsIconic(main):  # réduit : le bouton Exécuter serait hors écran
        user32.ShowWindow(main, 9)  # SW_RESTORE
        time.sleep(1.0)
    pane, editor, run_btn, value = find_script()
    _, kids, by_parent = _layout()
    consoles = _consoles(kids, by_parent)
    before = {name: fswin.sci_get_text(h) for name, h in consoles.items()}
    fswin.set_text(value["hwnd"], "")
    fswin.sci_set_text(editor["hwnd"], code)
    # Menu Debug ouvert = le code n'a pas été exécuté (souris en mouvement) : on peut réessayer sans risque.
    for attempt in range(3):
        _press(pane["hwnd"], run_btn["hwnd"])
        if not wait_idle(timeout_s):
            return {"value": None, "error": f"délai dépassé ({timeout_s} s) : le script tourne peut-être encore"}
        if not close_popup_menus():
            break
        time.sleep(0.3)
    else:
        return {"value": None, "error": "FlexSim a ouvert le menu Debug au lieu d'exécuter ; réessayer"}
    out = fswin.get_text(value["hwnd"])
    for prefix in ("Value:\t", "String:\t"):
        if out.startswith(prefix):
            out = out[len(prefix):]
    result = {"value": out}
    for name, h in consoles.items():
        after = fswin.sci_get_text(h)
        new = _new_text(before[name], after)
        # La console du compilateur est réécrite à chaque essai : deux erreurs identiques se ressemblent.
        if not new and name == "Compiler Console" and out == "Unable to build correctly":
            new = after.strip()[-3000:]
        if new:
            result[name] = new
    return result


if __name__ == "__main__":
    import sys
    code = sys.argv[1] if len(sys.argv) > 1 else "return model().subnodes.length;"
    print(execute(code))
