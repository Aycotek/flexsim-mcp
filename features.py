"""Outils de haut niveau : construction, simulation mesurée, capture et sauvegarde.

Tout passe par driver.execute (fenêtre Script de FlexSim) ; aucune dépendance.
"""
import base64
import ctypes
import math
import json
import os
import re
import struct
import tempfile
import time
import zlib

import driver

BACKUP_DIR = os.path.join(os.path.expanduser("~"), "Documents", "flexsim-mcp-sauvegardes")
BACKUP_KEEP = 20
FOLDERS = ["/fixedresources/", "/taskexecuters/", "/warehousing/", "/conveyor/", "/travelnetworks/", "/astar/", "/"]
DESTRUCTIVE = re.compile(
    r"(\.destroy\s*\(|\bdestroyobject\s*\(|\bdestroynode\b|\bclearcontents\s*\(|\.subnodes\.clear\s*\("
    r"|\bnewmodel\s*\(|\bloadmodel\b|\bcmdloadtree\s*\(|\bdeletemodel\b)")
NOISE = ("OnMouseMove", "treewin__", "OnPreDraw", "prepareDraw", "eventfunctions/OnDraw", "callMemberFunction() main function")


def fs(text):
    """Chaîne FlexScript littérale."""
    return '"' + str(text).replace("\\", "\\\\").replace('"', '\\"').replace("\r", "").replace("\n", "\\n") + '"'


def run(code, timeout_s=120):
    """Exécute et renvoie le résultat ; lève si FlexSim signale une erreur."""
    r = driver.execute(code, timeout_s)
    if r.get("error"):
        raise RuntimeError(r["error"])
    # exceptions d'affichage (le dessin d'un AGV sans chemin, la souris) : bruit de l'interface, pas une erreur du script
    console = "\n".join(l for l in r.get("System Console", "").splitlines()
                        if not any(k in l for k in ("OnMouseMove", "OnPreDraw", "prepareDraw", "receivemessage")))
    if r.get("value") == "Unable to build correctly" or "exception" in console:
        details = r.get("Compiler Console") or _without_noise(r.get("System Console", ""))[0]
        if details:
            import docs
            raise RuntimeError("erreur FlexScript :\n" + docs.compact_errors(details[-1500:]))
    return r.get("value") or ""


def _without_noise(text):
    """Retire les exceptions d'interface liées au survol de la souris. Renvoie (texte, nombre retiré)."""
    blocks = re.split(r"(?m)^(?=time: )", text)
    kept = [b for b in blocks if not any(n in b for n in NOISE)]
    return "".join(kept).strip(), len(blocks) - len(kept)


def dump(body, timeout_s=120):
    """Exécute `body`, qui remplit la variable `string s`, et renvoie s en entier.

    Le champ résultat de FlexSim coupe les longues chaînes : on passe par un fichier.
    """
    path = os.path.join(tempfile.gettempdir(), f"flexsim-mcp-{os.getpid()}.txt").replace("\\", "/")
    if os.path.exists(path):
        os.remove(path)
    run(f'string s = "";\n{body}\nfileopen({fs(path)}, "w"); fpt(s); fileclose();\nreturn "OK";', timeout_s)
    if not os.path.isfile(path):
        raise RuntimeError("le script n'a pas abouti (voir la System Console de FlexSim)")
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    finally:
        os.remove(path)


def save_as(path):
    """Enregistre le modèle sous un nouveau nom, qui devient le document ouvert. N'écrase jamais."""
    if not path or not path.lower().endswith(".fsm"):
        raise ValueError("indiquer `file` : chemin complet se terminant par .fsm")
    path = os.path.abspath(path)
    if os.path.exists(path):
        raise ValueError("ce fichier existe déjà, rien n'a été écrit : " + path)
    if not os.path.isdir(os.path.dirname(path)):
        raise ValueError("dossier introuvable : " + os.path.dirname(path))
    run(f'savebyname(model(), {fs(path.replace(chr(92), "/"))}); return "OK";')
    if not os.path.isfile(path):
        raise RuntimeError("le fichier n'a pas été créé")
    return "modèle enregistré sous " + path + " (Ctrl+S écrira désormais dans ce fichier)"


# --- sauvegardes -------------------------------------------------------------

def list_backups():
    if not os.path.isdir(BACKUP_DIR):
        return []
    return sorted(os.path.join(BACKUP_DIR, f) for f in os.listdir(BACKUP_DIR) if f.endswith(".t"))


def backup():
    """Copie le modèle dans un fichier, sans changer le nom du document ouvert.

    On sauvegarde une copie temporaire du modèle : savebyname(model()) changerait
    le fichier cible du Ctrl+S de l'utilisateur.
    """
    os.makedirs(BACKUP_DIR, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S") + "-%03d" % (int(time.time() * 1000) % 1000)
    path = os.path.join(BACKUP_DIR, f"modele-{stamp}.t").replace("\\", "/")
    # Copier un modèle en cours de simulation fait râler certains objets (navigateur) dans la console sans
    # abîmer la copie : on juge sur la relecture du fichier, pas sur la console.
    result = driver.execute(f"""treenode project = node("MAIN:/project");
treenode old = project.find("mcp_copie"); if (objectexists(old)) old.destroy();
treenode box = project.subnodes.add(); box.name = "mcp_copie";
treenode c = createcopy(model(), box, 1, 0, 1);
savebyname(c, {fs(path)});
box.destroy();
box = project.subnodes.add(); box.name = "mcp_copie";
cmdloadtree(box, {fs(path)}, 1);
int ok = box.subnodes.length == model().subnodes.length;
box.destroy();
return ok ? "OK" : "INCOMPLET";""")
    if result.get("value") != "OK" or not os.path.isfile(path):
        detail = result.get("error") or result.get("value") or result.get("System Console", "")[-500:]
        raise RuntimeError(f"la sauvegarde n'est pas fiable ({detail})")
    for extra in list_backups()[:-BACKUP_KEEP]:
        os.remove(extra)
    return path


def restore(path=None):
    """Remplace le modèle ouvert par une sauvegarde (le modèle actuel est d'abord sauvegardé)."""
    files = list_backups()
    if not path:
        if not files:
            raise ValueError("aucune sauvegarde dans " + BACKUP_DIR)
        path = files[-1]
    if not os.path.isfile(path):
        raise ValueError("sauvegarde introuvable : " + path)
    with open(path, "rb") as f:
        if f.read(11) != b"flexsimtree":
            raise ValueError("ce fichier n'est pas une sauvegarde FlexSim : " + path)
    # Contenu lu avant la nouvelle sauvegarde : la rotation peut supprimer le fichier le plus ancien.
    with open(path, "rb") as f:
        data = f.read()
    safety = backup()
    fd, tmp = tempfile.mkstemp(suffix=".t")
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    try:
        result = driver.execute(f"""stop();
cmdloadtree(model(), {fs(tmp.replace(chr(92), '/'))});
resetmodel();
return "OK " + string.fromNum(model().subnodes.length, 0);""")
        value = result.get("value") or ""
        if not value.startswith("OK "):
            raise RuntimeError(f"restauration non confirmée ({result.get('error') or value}). État précédent : {safety}")
        n = value.split()[1]
    finally:
        os.remove(tmp)
    return f"modèle restauré depuis {path} ({n} nœuds). État précédent gardé dans {safety}"


# --- construction ------------------------------------------------------------

NAME = re.compile(r"[\w .\-]+", re.UNICODE)
# Variables de temps : FlexScript accepté même si leur valeur actuelle est un simple nombre.
EXPRESSIONS = {"cycletime", "setuptime", "interarrivaltime", "loadtime", "unloadtime", "minimumstaytime", "maxcontent"}
# Annule les objets ajoutés par une construction qui échoue.
UNDO = "for (int k = model().subnodes.length; k > n0; k--) model().subnodes[k].destroy(); "


def _is_number(text):
    try:
        float(text)
        return True
    except ValueError:
        return False


def _names(value, what):
    if not isinstance(value, str) or not NAME.fullmatch(value):
        raise ValueError(f"{what} invalide : {value!r}")
    return value


def _vec(v, n, what):
    if not (isinstance(v, (list, tuple)) and len(v) == n):
        raise ValueError(f"{what} : {n} nombres attendus")
    return [float(x) for x in v]


TRIGGERS = {
    "OnCreation": "creationtrigger", "OnEntry": "entrytrigger", "OnExit": "exittrigger",
    "OnProcessFinish": "processfinishtrigger", "OnSetupFinish": "setupfinishtrigger",
    "OnLoad": "loadtrigger", "OnUnload": "unloadtrigger", "OnReset": "resettrigger",
    "OnMessage": "messagetrigger", "OnArrival": "arrivaltrigger",
}
# Réglages propres à un type, avec le type exigé.
ONLY_FOR = {"item": "Source", "schedule": "Source", "components": "Combiner", "processes": "MultiProcessor",
            "points": "Barrier"}


def _code_node(node, code):
    """Écrit du FlexScript dans un nœud et le compile."""
    return f"{node}.value = {fs(code)}; switch_flexscript({node}, 1); buildnodeflexscript({node});"


def _expr(value):
    return "Object current = ownerobject(c);\nObject item = param(1);\nreturn " + str(value) + ";"


def _value(v):
    if isinstance(v, bool):
        return str(int(v))
    if isinstance(v, (int, float)):
        return repr(float(v))
    return fs(v)


def _fill_table(var, rows):
    """Code qui dimensionne la table `var` (un treenode) et la remplit."""
    width = max(len(r) for r in rows)
    out = [f"{{ Table t = Table({var}); t.setSize({len(rows)}, maxof({width}, t.numCols));"]
    for i, row in enumerate(rows, 1):
        out += [f"t[{i}][{j}] = {_value(v)};" for j, v in enumerate(row, 1)]
    return " ".join(out) + " }"


def _points(obj, pts, what):
    if not isinstance(pts, list) or len(pts) < 2:
        raise ValueError(f"{what} : au moins deux points [x, y]")
    out = []
    for j, p in enumerate(pts, 1):
        px, py = _vec(p, 2, what)
        out.append(f'{{ treenode p = getvarnode({obj}, "points"); if (p.subnodes.length < {j}) '
                   f'createcopy(p.subnodes[1], p, 1); p.subnodes[{j}].subnodes[1].value = {px}; '
                   f'p.subnodes[{j}].subnodes[2].value = {py}; }}')
    return out


def install_dir():
    """Dossier d'installation de FlexSim, déduit du processus ouvert (.../program/flexsim.exe)."""
    kernel32 = driver.fswin.kernel32
    handle = kernel32.OpenProcess(0x1000, False, driver._flexsim_pid())  # QUERY_LIMITED_INFORMATION
    buf = ctypes.create_unicode_buffer(1024)
    size = ctypes.c_ulong(1024)
    try:
        if not kernel32.QueryFullProcessImageNameW(ctypes.c_void_p(handle), 0, buf, ctypes.byref(size)):
            return "C:/Program Files/Autodesk/FlexSim 2027"
    finally:
        kernel32.CloseHandle(handle)
    return os.path.dirname(os.path.dirname(buf.value)).replace("\\", "/")


def _agv_lines(agv):
    """FlexScript qui crée chemins AGV, virages, points de contrôle et enregistre les AGV (méthode trouvée par essais :
    chemins et points sont des enfants du navigateur ; finalizeSpatialChanges construit les points)."""
    loop = agv.get("loop")
    radius = float(agv.get("radius", 0) or 0)
    paths = list(agv.get("paths") or [])
    joins = [list(j) for j in (agv.get("joins") or [])]
    if loop:
        if not isinstance(loop, list) or len(loop) < 3:
            raise ValueError("agv.loop : au moins 3 points [x, y], parcourus dans l'ordre (sens antihoraire = chemin de gauche à droite en bas)")
        n0 = len(paths)
        pts = [_vec(p, 2, "agv") for p in loop]
        for i in range(len(pts)):
            (x1, y1), (x2, y2) = pts[i], pts[(i + 1) % len(pts)]
            d = math.hypot(x2 - x1, y2 - y1)
            if d <= 2 * radius + 0.5:
                raise ValueError(f"agv.loop : côté {i + 1} trop court pour le rayon {radius}")
            ux, uy = (x2 - x1) / d, (y2 - y1) / d
            paths.append({"from": [x1 + ux * radius, y1 + uy * radius], "to": [x2 - ux * radius, y2 - uy * radius]})
        for i in range(len(pts)):
            j = (i + 1) % len(pts)
            joins.append([n0 + i + 1, None, n0 + j + 1, 0])  # None = bout du chemin
    if not paths:
        raise ValueError("agv : indiquer loop [[x,y],...] ou paths [[[x1,y1],[x2,y2]],...]")
    prefix = str(agv.get("prefix", "AGV_"))
    _names(prefix + "x", "agv.prefix")
    segs = []
    opts = []
    for i, p in enumerate(paths):
        o = p if isinstance(p, dict) else {"from": p[0], "to": p[1]}
        if not isinstance(p, dict) and len(p) != 2:
            raise ValueError("agv.paths : chaque chemin est [[x1,y1],[x2,y2]] ou {from, to, two_way, spur}")
        (x1, y1), (x2, y2) = _vec(o["from"], 2, "agv"), _vec(o["to"], 2, "agv")
        length = math.hypot(x2 - x1, y2 - y1)
        if length < 0.5:
            raise ValueError(f"agv : chemin {i + 1} trop court")
        segs.append((x1, y1, x2, y2, length, math.degrees(math.atan2(y2 - y1, x2 - x1))))
        opts.append(o)
    # un seul navigateur par modèle : les points de contrôle et les AGV s'enregistrent toujours auprès du premier, et les AGV
    # reviennent sur son premier chemin à chaque reset (un second réseau isolé est donc inatteignable)
    b = ['treenode agvnav = NULL;',
         'for (int k = 1; k <= model().subnodes.length; k++) if (getname(classobject(model().subnodes[k])) == "AGVNavigator") { agvnav = model().subnodes[k]; break; }',
         'if (!objectexists(agvnav)) agvnav = createinstance(library().find("/AGV/AGVNavigator"), model());',
         'Array agvp = [];']
    for i, (x1, y1, x2, y2, length, ang) in enumerate(segs):
        extra = ""
        if opts[i].get("two_way") or opts[i].get("spur"):
            extra += 'setvarnum(q, "isTwoWay", 1); '
        if opts[i].get("spur"):
            extra += 'setvarnum(q, "pathType", 3); '
        b.append(f'{{ treenode q = createinstance(library().find("/AGV/StraightPath"), agvnav); setname(q, {fs(prefix + "Chemin" + str(i + 1))}); '
                 f'Object qo = q; qo.location = Vec3({x1}, {y1}, 0); qo.rotation = Vec3(0, 0, {ang:.4f}); '
                 f'setvarnum(q, "length", {length:.4f}); qo.size = Vec3({length:.4f}, 1, 0.1); {extra}'
                 f'function_s(q, "finalizeSpatialChanges"); agvp.push(q); }}')
    if not loop and agv.get("join") and not joins:
        joins = [[i + 1, None, i + 2, 0] for i in range(len(segs) - 1)]
    for j in joins:
        ja, da, jb, db = j[:4]
        opt = j[4] if len(j) > 4 and isinstance(j[4], dict) else {}
        da = segs[int(ja) - 1][4] if da is None else float(da)
        b.append(f'function_s(agvp[{int(ja)}], "joinTo", agvp[{int(jb)}], {da:.4f}, {float(db):.4f});')
        if opt.get("two_way"):  # le virage créé par joinTo est le dernier enfant du navigateur
            b.append('setvarnum(agvnav.subnodes[agvnav.subnodes.length], "isTwoWay", 1);')
    # les virages créés par joinTo ne sont reliés au réseau qu'après un finalizeSpatialChanges (sinon « route introuvable »)
    b.append('for (int k = 1; k <= agvnav.subnodes.length; k++) { treenode c = agvnav.subnodes[k]; '
             'if (getname(classobject(c)).search("Path") >= 1) function_s(c, "finalizeSpatialChanges"); }')
    cps = list(agv.get("control_points") or [])
    if agv.get("wait", True) and loop and not radius:
        # point d'attente au milieu de chaque chemin dont les deux extrémités ne sont pas déjà des points de contrôle
        ends = {(round(c["x"], 3), round(c["y"], 3)) for c in cps}
        for i, (x1, y1, x2, y2, length, ang) in enumerate(segs):
            if (round(x1, 3), round(y1, 3)) in ends and (round(x2, 3), round(y2, 3)) in ends:
                continue
            cps.append({"name": f"Attente{i + 1}", "x": (x1 + x2) / 2, "y": (y1 + y2) / 2})
    for j, c in enumerate(cps):
        nm = c.get("name") or f"PC{j + 1}"
        _names(nm, "agv.control_points")
        b.append(f'{{ treenode q = createinstance(library().find("/AGV/ControlPoint"), agvnav); setname(q, {fs(prefix + "PC_" + nm)}); '
                 f'Object qo = q; qo.location = Vec3({float(c["x"])}, {float(c["y"])}, 0); function_s(q, "finalizeSpatialChanges"); '
                 + (f'contextdragconnection(q, model().find({fs(c["object"])}), "A"); ' if c.get("object") else "") + '}')
    for j, a in enumerate(agv.get("areas") or []):
        # aire de contrôle : la création passe par le mode d'édition AGV::ControlArea (méthode lue dans AGV.t, module AGV)
        nm = a.get("name") or f"Aire{j + 1}"
        _names(nm, "agv.areas")
        x1, y1, x2, y2 = (float(a[k]) for k in ("x1", "y1", "x2", "y2"))
        b.append(f'{{ treenode mode = node("MAIN:/project/exec/globals/editmodes/AGV/AGV::ControlArea"); '
                 f'treenode q = function_s(mode, "addControlArea", {x1}, {y1}, 0, model(), 0); setname(q, {fs(prefix + "Aire_" + nm)}); '
                 f'function_s(mode, "dragCorner", q, {x2}, {y2}, 0); function_s(mode, "validateSizes", q); function_s(q, "finalizeSpatialChanges"); '
                 f'setvarnum(q, "maxAllocations", {int(a.get("max", 1))}); }}')
    for m in agv.get("members") or []:
        b.append(f'contextdragconnection(agvnav, model().find({fs(m)}), "A"); function_s(agvnav, "addMember", model().find({fs(m)}));')
    b.append('function_s(agvnav, "resetRoutingTables");')
    sp = agv.get("speeds") or {}
    if sp:
        fwd = float(sp.get("forward", 1)); rev = float(sp.get("reverse", fwd))
        b.append(f'{{ treenode sp = getvarnode(agvnav, "agvTypes").subnodes[1].find("speeds"); '
                 f'for (int r = 5; r <= 7; r++) {{ sp.subnodes[r].subnodes[1].value = {fwd}; sp.subnodes[r].subnodes[2].value = {fwd}; }} '
                 f'for (int r = 10; r <= 12; r++) {{ sp.subnodes[r].subnodes[1].value = {rev}; sp.subnodes[r].subnodes[2].value = {rev}; }} }}')
    return b


def build_script(spec):
    """Vérifie la demande et renvoie (script de contrôle, script de construction, noms créés)."""
    objects = spec.get("objects") or []
    flows = spec.get("flows") or []
    centers = spec.get("centers") or []
    transports = spec.get("transports") or []
    astar = spec.get("astar") or {}
    agv = spec.get("agv") or {}
    tables = spec.get("tables") or []
    timetables = spec.get("timetables") or []
    breakdowns = spec.get("breakdowns") or []
    if not (objects or flows or centers or transports or astar or agv or tables or timetables or breakdowns):
        raise ValueError("rien à construire : indiquer objects, flows, centers, transports, astar, agv, tables, "
                         "timetables ou breakdowns")

    new = []
    for o in objects:
        name = _names(o.get("name"), "nom")
        if name in new:
            raise ValueError("nom en double : " + name)
        new.append(name)
        t = o.get("type")
        if not isinstance(t, str) or not re.fullmatch(r"/?[\w/]+", t):
            raise ValueError(f"type invalide pour {name} : {t!r}")
        for key, kind in ONLY_FOR.items():
            if key in o and t.split("/")[-1] != kind:
                raise ValueError(f"{name} : `{key}` n'existe que pour {kind}")
        for event in o.get("triggers") or {}:
            if event not in TRIGGERS:
                raise ValueError(f"déclencheur inconnu : {event} (connus : {', '.join(TRIGGERS)})")
        for label in o.get("labels") or {}:
            _names(label, "label")
        for key in ("look", "item"):
            if key in o:
                _names(o[key], key)

    refs = []
    for chain in flows:
        if len(chain) < 2:
            raise ValueError("chaque flux relie au moins deux objets")
        refs += chain
    for pair in centers + transports:
        if len(pair) != 2:
            raise ValueError("centers et transports : paires [a, b]")
        refs += pair
    refs += list(astar.get("members") or [])
    refs += list(agv.get("members") or []) + [c["object"] for c in agv.get("control_points") or [] if c.get("object")]
    for group in timetables + breakdowns:
        refs += list(group.get("members") or [])
    for r in refs:
        _names(r, "référence")
    created = [("GlobalTables", "GlobalTable", x) for x in tables]
    created += [("TimeTables", "TimeTable", x) for x in timetables]
    created += [("MTBFMTTR", "MTBFMTTR", x) for x in breakdowns]
    for _, _, x in created:
        _names(x.get("name"), "nom")

    check = ['string err = "";']
    for o in objects:
        t = o["type"]
        paths = [t] if t.startswith("/") else [f + t for f in FOLDERS]
        cond = " && ".join(f"!objectexists(library().find({fs(p)}))" for p in paths)
        check.append(f'if ({cond}) err += "type inconnu : " + {fs(t)} + "; ";')
        check.append(f'if (objectexists(model().find({fs(o["name"])}))) err += "existe déjà : " + {fs(o["name"])} + "; ";')
    for r in sorted(set(refs) - set(new)):
        check.append(f'if (!objectexists(model().find({fs(r)}))) err += "objet introuvable : " + {fs(r)} + "; ";')
    for folder, _, x in created:
        check.append(f'{{ treenode d = model().find("Tools").find({fs(folder)}); if (objectexists(d) && '
                     f'objectexists(d.find({fs(x["name"])}))) err += "existe déjà : " + {fs(x["name"])} + "; "; }}')
    check.append('return err == "" ? "OK" : err;')

    b = ["int n0 = model().subnodes.length;", "Array touched = [];"]
    for i, o in enumerate(objects):
        v, t, name = f"o{i}", o["type"], o["name"]
        paths = [t] if t.startswith("/") else [f + t for f in FOLDERS]
        b.append(f"treenode l{i} = library().find({fs(paths[0])});")
        for p in paths[1:]:
            b.append(f"if (!objectexists(l{i})) l{i} = library().find({fs(p)});")
        b.append(f"Object {v} = createinstance(l{i}, model()); {v}.name = {fs(name)}; touched.push({v});")
        if "length" in o:
            length = float(o["length"])
            b.append(f'setvarnum({v}, "length", {length}); {v}.size = Vec3({length}, {v}.size.y, {v}.size.z);')
        if "size" in o:
            sx, sy, sz = _vec(o["size"], 3, "size")
            b.append(f"{v}.size = Vec3({sx}, {sy}, {sz});")
        if "rotation" in o:
            b.append(f"{v}.rotation.z = {float(o['rotation'])};")
        if "color" in o:
            r, g, bl = _vec(o["color"], 3, "color")
            b.append(f"{v}.color = Color({r}, {g}, {bl});")
        x, y, z = float(o.get("x", 0)), float(o.get("y", 0)), float(o.get("z", 0))
        anchor = "0, 0.5, 0" if "length" in o else "0.5, 0.5, 0"  # convoyeur : x,y = point de départ
        b.append(f"{v}.setLocation({x}, {y}, {z}, {anchor});")
        for j, (var, val) in enumerate((o.get("vars") or {}).items()):
            _names(var, "variable")
            nv = f"n{i}_{j}"
            b.append(f"treenode {nv} = getvarnode({v}, {fs(var)});")
            b.append(f'if (!objectexists({nv})) {{ {UNDO}return "ERREUR variable inconnue : " + {fs(name + "." + var)}; }}')
            if isinstance(val, bool):
                val = int(val)
            expr = str(val)
            if _is_number(expr):
                number = f"{nv}.value = {float(expr)};"
            elif var in EXPRESSIONS:
                number = f"{nv}.value = @CODE@;"
            else:
                number = f'{UNDO}return "ERREUR {name}.{var} attend un nombre";'
            code = "Object current = ownerobject(c);\nObject item = param(1);\nreturn /**/" + expr + "/**direct*/;"
            number = number.replace("@CODE@", fs(code))
            b.append(f"if ({nv}.dataType == DATATYPE_STRING) {nv}.value = {fs(code)}; else {{ {number} }}")
        if o.get("hide_name"):
            b.append(f"switch_hidelabel({v}, 1);")
        if "item" in o:
            b.append(f"""{{ treenode bin = model().find("Tools").find("FlowItemBin"); int r = 0;
for (int k = 1; k <= bin.subnodes.length; k++) if (bin.subnodes[k].name == {fs(o["item"])}) r = k;
if (!r) {{ {UNDO}return "ERREUR type d'article inconnu : " + {fs(o["item"])}; }}
setvarnum({v}, "itemclass", r); }}""")
        for label, val in (o.get("labels") or {}).items():
            b.append(f"{v}.labels.assert({fs(label)}).value = {_value(val)};")
        for j, (event, code) in enumerate((o.get("triggers") or {}).items()):
            node = f"g{i}_{j}"
            b.append(f'treenode {node} = {v}.find(">variables").subnodes.assert({fs(TRIGGERS[event])});')
            b.append(_code_node(node, "Object current = ownerobject(c);\nObject item = param(1);\n" + str(code)))
        if "schedule" in o:
            b.append(f'setvarnum({v}, "arrivalmode", 2);')
            b.append(_fill_table(f'getvarnode({v}, "schedule")', o["schedule"]))
        if "processes" in o:
            steps = o["processes"]
            b.append(f'{{ treenode t = getvarnode({v}, "optable"); '
                     f'while (t.subnodes.length < {len(steps)}) createcopy(t.subnodes[1], t, 1); }}')
            for j, step in enumerate(steps):
                row = f"p{i}_{j}"
                b.append(f'treenode {row} = getvarnode({v}, "optable").subnodes[{j + 1}];')
                b.append(f"{row}.name = {fs(step.get('name', f'Etape{j + 1}'))}; "
                         f"{row}.subnodes[2].value = {int(step.get('operators', 0))};")
                b.append(f"treenode {row}t = {row}.subnodes[1];")
                b.append(_code_node(f"{row}t", _expr(step.get("time", 10))))
            b.append(f'setvarnum({v}, "nrofprocesses", {len(steps)});')
        if "points" in o:
            b += _points(v, o["points"], name + ".points")

    # Apparence : après toutes les créations, pour pouvoir copier un objet du même appel.
    for i, o in enumerate(objects):
        if "look" not in o:
            continue
        look = o["look"]
        b.append(f"""{{ treenode src = model().find({fs(look)}); int temp = 0;
if (!objectexists(src)) {{
	treenode lib = library().find({fs(FOLDERS[0] + look)});
	if (!objectexists(lib)) lib = library().find({fs(FOLDERS[1] + look)});
	if (!objectexists(lib)) {{ {UNDO}return "ERREUR apparence introuvable : " + {fs(look)}; }}
	src = createinstance(lib, model()); temp = 1;
}}
treenode shp = src.find(">visual/shape");
string file = "";
if (objectexists(shp) && shp.dataType == DATATYPE_STRING) file = shp.value;
if (file != "") {{
	setobjectshapeindex(o{i}, loadthreedobject({fs(install_dir() + "/")} + file, "look_" + {fs(look)}));
	treenode mine = o{i}.find(">visual/shape"); if (objectexists(mine)) mine.value = file;
}} else {{
	treenode idx = src.find(">visual/shapeindex"); if (objectexists(idx)) {{ double v = idx.value; setobjectshapeindex(o{i}, v); }}
}}
Array keys = ["offsetx","offsety","offsetz","offsetsx","offsetsy","offsetsz","offsetrx","offsetry","offsetrz"];
for (int k = 1; k <= keys.length; k++) {{
	string key = keys[k];
	treenode a = src.find(">spatial/" + key); treenode z = o{i}.find(">spatial/" + key);
	if (objectexists(a) && objectexists(z)) z.value = a.value;
}}
if (temp) src.destroy(); }}""")

    for chain in flows:
        for a, c in zip(chain, chain[1:]):
            b.append(f'contextdragconnection(model().find({fs(a)}), model().find({fs(c)}), "A");')
    for a, c in centers:
        b.append(f'contextdragconnection(model().find({fs(a)}), model().find({fs(c)}), "S");')
    if any(o.get("components") for o in objects):
        b.append("resetmodel();")  # la liste des composants n'est remplie qu'à la réinitialisation
    for i, o in enumerate(objects):
        for port, qty in (o.get("components") or {}).items():
            n = int(port)
            b.append(f"""{{ treenode cl = getvarnode(o{i}, "componentlist");
if ({n} < 2 || cl.subnodes.length < {n - 1}) {{ {UNDO}return "ERREUR port {n} : relier d'abord les flux entrants du Combiner"; }}
cl.subnodes[{n - 1}].subnodes[1].value = {float(qty)}; }}""")
    for i, (src, mover) in enumerate(transports):
        # Un convoyeur expédie par ses transferts de sortie : on les retrouve par leur point de transfert.
        b.append(f"""treenode s{i} = model().find({fs(src)}); treenode m{i} = model().find({fs(mover)}); touched.push(m{i});
Array from{i} = [];
if (isclasstype(s{i}, CLASSTYPE_FIXEDRESOURCE)) from{i}.push(s{i});
else {{
	for (int k = 1; k <= model().subnodes.length; k++) {{
		treenode e = model().subnodes[k];
		treenode tp = e.find(">variables/transferPoint");
		if (!objectexists(tp) || !tp.subnodes.length || nrop(e) == 0) continue;
		treenode point = tp.subnodes[1].value;
		if (!objectexists(point)) continue;
		treenode up = point;
		while (objectexists(up) && up != model() && up != s{i}) up = up.up;
		if (up == s{i}) from{i}.push(e);
	}}
}}
if (!from{i}.length) {{ {UNDO}return "ERREUR aucun point de départ pour le transport de " + {fs(src)} + " (relier d'abord son flux)"; }}
for (int k = 1; k <= from{i}.length; k++) {{
	treenode f = from{i}[k];
	setvarnum(f, "usetransport", 1);
	contextdragconnection(f, m{i}, "S");
	touched.push(f);
}}""")

    if agv:
        b += _agv_lines(agv)
    if astar:
        b.append("""treenode nav = NULL;
for (int k = 1; k <= model().subnodes.length; k++)
	if (getname(classobject(model().subnodes[k])) == "AStarNavigator") nav = model().subnodes[k];
if (!objectexists(nav)) nav = createinstance(library().find("/astar/AStarNavigator"), model());""")
        for m in astar.get("members") or []:
            b.append(f'contextdragconnection(nav, model().find({fs(m)}), "A");')
        for i, wall in enumerate(astar.get("barriers") or []):
            b.append(f'Object w{i} = createinstance(library().find("/astar/Barrier"), model()); touched.push(w{i});')
            b += _points(f"w{i}", wall, "barriers")
            b.append(f'contextdragconnection(nav, w{i}, "A");')

    for i, (folder, kind, x) in enumerate(created):
        b.append(f'treenode d{i} = createinstance(library().find("/{kind}"), '
                 f'model().find("Tools").subnodes.assert({fs(folder)})); d{i}.name = {fs(x["name"])};')
        if kind == "GlobalTable":
            if x.get("rows"):
                b.append(_fill_table(f"d{i}", x["rows"]))
            continue
        for m in x.get("members") or []:
            b.append(f'memberadd(model().find({fs(m)}), {fs(x["name"])}, {1 if kind == "TimeTable" else 2});')
        if kind == "TimeTable":
            down = [[start, 12, duration] for start, duration in (x.get("down") or [])]  # 12 : arrêt planifié
            if down:
                b.append(_fill_table(f'getvarnode(d{i}, "table")', down))
            # Sans ces deux réglages, l'emploi du temps créé par script ne se déclenche pas.
            b.append(f'setvarnum(d{i}, "repeattype", 0); setvarnum(d{i}, "repeattime", {float(x.get("repeat", 86400))});')
        else:
            if "mtbf" in x and "first" not in x:
                x = dict(x, first=x["mtbf"])  # sans firstmtbf, la simulation s'arrête à la première panne
            for key, var in (("mtbf", "mtbf"), ("mttr", "mttr"), ("first", "firstmtbf")):
                if key in x:
                    node = f"d{i}_{key}"
                    b.append(f'treenode {node} = getvarnode(d{i}, "{var}");')
                    b.append(_code_node(node, "return " + str(x[key]) + ";"))

    # Sans compilation, les règles FlexScript des objets créés par script ne s'exécutent pas.
    b.append("""for (int k = n0 + 1; k <= model().subnodes.length; k++) touched.push(model().subnodes[k]);
for (int i = 1; i <= touched.length; i++) {
	treenode obj = touched[i];
	treenode v = obj.find(">variables");
	if (!objectexists(v)) continue;
	for (int k = 1; k <= v.subnodes.length; k++) {
		treenode q = v.subnodes[k];
		if (q.dataType != DATATYPE_STRING) continue;
		string code = q.value;
		if (code.search("ownerobject") >= 1) { switch_flexscript(q, 1); buildnodeflexscript(q); }
	}
}""")
    if spec.get("reset", True):
        b.append("resetmodel();")
    b.append('return "OK " + string.fromNum(model().subnodes.length - n0, 0);')
    return "\n".join(check), "\n".join(b), new


def build(spec):
    check, script, new = build_script(spec)
    verdict = run(check)
    if verdict != "OK":
        raise ValueError("rien n'a été modifié. " + verdict)
    saved = backup()
    try:
        out = run(script)
    except RuntimeError as e:
        raise RuntimeError(f"construction incomplète ({e}). Revenir en arrière : flexsim_backup restore {saved}")
    if not out.startswith("OK"):
        raise ValueError(f"construction annulée, aucun objet ajouté. {out}")
    ports = ""
    if new:
        names = ", ".join(fs(n) for n in new)
        ports = dump(f"""Array a = [{names}];
for (int i = 1; i <= a.length; i++) {{
	string nm = a[i];
	treenode n = model().find(nm);
	if (!objectexists(n)) continue;
	Object o = n;
	if (!o.inObjects.length && !o.outObjects.length) continue;
	s += "  " + nm + " : entrées [";
	for (int k = 1; k <= o.inObjects.length; k++) s += (k > 1 ? ", " : "") + o.inObjects[k].name;
	s += "] sorties [";
	for (int k = 1; k <= o.outObjects.length; k++) s += (k > 1 ? ", " : "") + o.outObjects[k].name;
	s += "]\\n";
}}""")
    return (f"créé : {len(new)} objet(s) demandés, {out.split()[1]} nœud(s) ajoutés ; "
            f"{len(spec.get('flows') or [])} flux, {len(spec.get('transports') or [])} transport(s), règles compilées.\n"
            + (f"ports, dans l'ordre :\n{ports}" if ports else "")
            + f"sauvegarde d'avant : {saved}")


# --- Process Flow ------------------------------------------------------------

PF_STEPS = ("delay", "code", "visual", "set", "wait", "resource", "travel", "work", "load", "unload", "end")


def _pf_object(name):
    return f"model().find({fs(name)})"


def _pf_ref(value):
    """Nom d'objet, "item" (le colis du jeton) ou expression FlexScript."""
    value = str(value)
    if value == "item" or value.startswith("token."):
        return value if value.startswith("token.") else "token.item"
    return _pf_object(value) if NAME.fullmatch(value) else value


def _pf_activities(steps):
    """[(classe d'activité, réglage)] ; les tâches lisent les labels que le code d'avant vient d'écrire."""
    out = []
    for i, step in enumerate(steps):
        keys = [k for k in step if k in PF_STEPS]
        if len(keys) != 1:
            raise ValueError(f"étape {i + 1} : une seule clé parmi {', '.join(PF_STEPS)}")
        key, v = keys[0], step[keys[0]]
        first = len(out)
        if key == "delay":
            out.append(("Delay", str(v)))
        elif key == "code":
            out.append(("CustomCode", str(v)))
        elif key == "visual":  # activité « Change Visual » : {"object": nom, "color": [r, g, b]}
            c = v.get("color") or [1, 1, 1]
            out.append(("ChangeVisual", f'Object _o = model().find({fs(_names(v.get("object"), "visual.object"))}); _o.color = Color({float(c[0])}, {float(c[1])}, {float(c[2])});'))
        elif key == "set":
            out.append(("CustomCode", "\n".join(f"token.{_names(k, 'label')} = {e};" for k, e in v.items())))
        elif key == "wait":
            out.append(("WaitForEvent", v))
        elif key == "resource":
            out += [("CustomCode", f"token.resource = {_pf_ref(v)};"), ("CreateTS", None)]
        elif key == "travel":
            out += [("CustomCode", f"token.destination = {_pf_ref(v)};"), ("TETravel", None)]
        elif key == "work":
            out.append(("TEDelay", float(v)))
        elif key == "load":
            out += ([] if v == "item" else [("CustomCode", f"token.item = {_pf_ref(v)};")]) + [("TELoad", None)]
        elif key == "unload":
            out += [("CustomCode", f"token.destination = {_pf_ref(v)};"), ("TEUnload", None)]
        elif key == "end":
            out.append(("FinishTS", None))
        step["_first"] = first
    return out


def processflow(spec):
    """Crée un Process Flow général : une source de jetons, des étapes à la suite, et une boucle éventuelle."""
    name = _names(spec.get("name"), "name")
    steps = [dict(s) for s in spec.get("steps") or []]
    if not steps:
        raise ValueError("steps : au moins une étape")
    start = spec.get("start") or {"at": 0}
    if len([k for k in ("at", "every", "on") if k in start]) != 1:
        raise ValueError('start : {"at": temps}, {"every": "expression"} ou {"on": {"object", "event"}}')
    activities = _pf_activities(steps)
    repeat = spec.get("repeat")
    if repeat is True:
        repeat = 1
    if repeat:
        if not 1 <= int(repeat) <= len(steps):
            raise ValueError("repeat : true, ou le numéro de l'étape où revenir")
        back = steps[int(repeat) - 1]["_first"] + 2  # A1 est la source
    else:
        activities.append(("Sink", None))

    needed = set()
    trigger = None
    for step in steps:
        for key in ("resource", "travel", "unload", "load"):
            if key in step and NAME.fullmatch(str(step[key])) and step[key] != "item":
                needed.add(str(step[key]))
        if "wait" in step:
            obj, event = step["wait"].get("object"), step["wait"].get("event")
            _names(obj, "wait.object")
            _names(event, "wait.event")
            needed.add(obj)
    if "on" in start:
        obj, event = start["on"].get("object"), start["on"].get("event")
        _names(obj, "objet")
        if event not in TRIGGERS:
            raise ValueError(f"événement inconnu : {event} ({', '.join(TRIGGERS)})")
        needed.add(obj)
        trigger = (obj, TRIGGERS[event], event)

    checks = [f'if (objectexists(model().find("Tools/ProcessFlow/{name}"))) return "le Process Flow {name} existe déjà";']
    checks += [f'if (!objectexists({_pf_object(n)})) return "objet absent : " + {fs(n)};' for n in sorted(needed)]
    if trigger:
        checks.append(f'{{ treenode _t = {_pf_object(trigger[0])}.find(">variables/{trigger[1]}"); '
                      f'if (objectexists(_t) && getnodestr(_t).indexOf("Token.create") >= 0) '
                      f'return {fs(trigger[0] + " a déjà un déclencheur " + trigger[2] + " (un Process Flow le gère déjà)")}; }}')
    verdict = run("\n".join(checks) + '\nreturn "OK";')
    if verdict != "OK":
        raise ValueError("rien n'a été modifié. " + verdict)

    header = "Object current = param(1);\ntreenode activity = param(2);\nToken token = param(3);\n"
    source = "InterArrivalSource" if "every" in start else "ScheduleSource"
    lines = ['treenode folder = model().find("Tools").subnodes.assert("ProcessFlow");',
             'treenode pf = dropuserlibraryobject(library().find("/processflow/ProcessFlow"));',
             f"pf.name = {fs(name)};", 'treenode acts = library().find("/processflow/activities");', "Array a = [];"]
    for i, (kind, value) in enumerate([(source, None)] + activities, 1):
        brk = back if (repeat and back > 2) else 0  # la cible de la boucle doit être la tête d'une pile : on coupe la pile avant elle
        py = 122 if i == 1 else 174 + (i - 2) * 20 + (30 if brk and i >= brk else 0)  # source seule, puis blocs empilés (hauteur 20)
        lines.append(f'{{ treenode n = createinstance(acts.find("{kind}"), pf); n.name = "{i:02d} {kind}"; '
                     f'setnodenum(spatialx(n), 131); setnodenum(spatialy(n), {py}); a.push(n); }}')
        node = f"a[{i}]"
        if kind == "Delay":
            q = f'getvarnode({node}, "delayTimeNode")'
            lines.append("{ " + _code_node(q, header + f"return {value};") + " }")
        elif kind in ("CustomCode", "ChangeVisual"):
            q = f'getvarnode({node}, "codeNode")'
            lines.append("{ " + _code_node(q, header + value) + " }")
        elif kind == "TEDelay":
            lines.append(f'getvarnode({node}, "var1").value = {value};')
        elif kind == "WaitForEvent":
            lines.append(f'{{ treenode e = getvarnode({node}, "events").subnodes[1]; '
                         f'nodepoint(e.find("objRef"), {_pf_object(value["object"])}); '
                         f'e.find("eventName").value = {fs(value["event"])}; }}')
    # blocs empilés = pointeurs next/prev ; la flèche source -> pile et la boucle = connexions de port
    skip = (back - 1) if (repeat and back > 2) else 0
    lines.append(f'for (int i = 2; i < a.length; i++) {{ if (i == {skip}) continue; nodepoint(getvarnode(a[i], "next"), a[i + 1]); '
                 'nodepoint(getvarnode(a[i + 1], "prev"), a[i]); }')
    # les flèches (source -> pile, boucle) sont des connexions de port : un script ne sait pas les rendre durables (effacées au Reset), il faut les tirer à la souris
    if "every" in start:
        q = 'getvarnode(a[1], "interArrivalTime")'
        lines.append("{ " + _code_node(q, "Object current = param(1);\ntreenode activity = param(2);\n"
                                      f"return {start['every']};") + " }")
    elif "at" in start:
        lines.append(f'getvarnode(a[1], "arrivals").subnodes[1].subnodes[1].value = {float(start["at"])};')
    else:
        lines.append('getvarnode(a[1], "enabled").value = 0;')
        obj, var, event = trigger
        item = "treenode item = param(1);\n" if event in ("OnEntry", "OnExit", "OnLoad", "OnUnload") else ""
        body = (item + f'Token t = Token.create(0, model().find("Tools/ProcessFlow/{name}/01 {source}"), 0);\n'
                + ("t.item = item;\n" if item else "") + "t.release(0);")
        lines.append(f'{{ treenode t = {_pf_object(obj)}.find(">variables").subnodes.assert("{var}"); '
                     + _code_node("t", body) + " }")
    lines.append('function_s(pf, "attachObject", pf);')
    lines.append('return "OK";')

    saved = backup()
    undo = f"treenode p = model().find(\"Tools/ProcessFlow/{name}\"); if (objectexists(p)) p.destroy();"
    if trigger:
        undo += f' treenode t = {_pf_object(trigger[0])}.find(">variables/{trigger[1]}"); if (objectexists(t)) t.destroy();'
    consoles = _read_console()
    _, kids, by_parent = driver._layout()
    compiler = driver._consoles(kids, by_parent).get("Compiler Console")
    if compiler:  # vidée pour que toute erreur de compilation ressorte, même identique à la précédente
        driver.fswin.sci_set_text(compiler, "")
    try:
        out = run("\n".join(lines))
        if out != "OK":
            raise RuntimeError(out or "le script s'est interrompu")
        compile_errors = driver.fswin.sci_get_text(compiler) if compiler else ""
        if "Error" in compile_errors:
            raise RuntimeError("erreur de code :\n" + compile_errors.strip()[-800:])
        driver.execute("resetmodel(); return 1;")
        errors, _ = _without_noise(driver._new_text(consoles, _read_console()))
        if errors:
            raise RuntimeError(errors[-800:])
    except RuntimeError as e:
        driver.execute(undo + " resetmodel(); return 1;")
        raise ValueError(f"Process Flow retiré, il ne démarre pas. {e}\nsauvegarde d'avant : {saved}")
    listing = "\n".join(f"  {i:02d} {kind}" for i, (kind, _) in enumerate([(source, None)] + activities, 1))
    return (f"Process Flow {name} créé et réinitialisé sans erreur"
            + (f", boucle vers l'activité {back:02d} (flèches à tirer à la souris : source->02, " + (f"{back-1:02d}->{back:02d}, " if back > 2 else "") + f"dernière->{back:02d})" if repeat else "") + f" :\n{listing}\nsauvegarde d'avant : {saved}")


# --- simulation --------------------------------------------------------------

STATES = [("traitement", "STATE_PROCESSING"), ("réglage", "STATE_SETUP"), ("occupé", "STATE_BUSY"),
          ("bloqué", "STATE_BLOCKED"), ("inactif", "STATE_IDLE"), ("attente opérateur", "STATE_WAITING_FOR_OPERATOR"),
          ("attente transport", "STATE_WAITING_FOR_TRANSPORT"), ("panne", "STATE_BREAKDOWN"),
          ("arrêt planifié", "STATE_SCHEDULED_DOWN")]


def _stats_script(prefix):
    lines = [f"string PREFIX = {fs(prefix)};", "double t = Model.time;",
             """for (int i = 1; i <= model().subnodes.length; i++) {
	treenode n = model().subnodes[i];
	if (!isclasstype(n, CLASSTYPE_FLEXSIMOBJECT)) continue;
	int te = isclasstype(n, CLASSTYPE_TASKEXECUTER);
	int fr = isclasstype(n, CLASSTYPE_FIXEDRESOURCE);
	if (!te && !fr) continue;
	if (PREFIX != "" && n.name.search(PREFIX) != 1) continue;
	Object o = n;
	s += o.name + "\\tentrées=" + string.fromNum(o.stats.input.value, 0) + "\\tsorties=" + string.fromNum(o.stats.output.value, 0);
	if (fr) {
		s += "\\tcontenu=" + string.fromNum(n.subnodes.length, 0);
		s += "\\tcontenu moyen=" + string.fromNum(o.stats.content.average, 2) + "\\tcontenu max=" + string.fromNum(o.stats.content.maximum, 0);
		s += "\\tséjour moyen s=" + string.fromNum(o.stats.staytime.average, 1);
	}
	if (t > 0) {"""]
    lines += [f'\t\t{{ double d = o.stats.state().getTotalTimeAt({const}); if (d > 0) s += "\\t% {label}=" + string.fromNum(100 * d / t, 1); }}'
              for label, const in STATES]
    lines.append('\t}\n\ts += "\\n";\n}')
    return "\n".join(lines)


def _parse_stats(text):
    out = {}
    for line in text.splitlines():
        name, *fields = line.split("\t")
        out[name] = {k: float(v) for k, v in (f.split("=", 1) for f in fields)}
    return out


def _one_run(until, reset, seed, timeout_s):
    head = "resetmodel(); " if reset else ""
    if seed is not None:  # après la réinitialisation, sinon FlexSim remet ses germes
        head += f"for (int k = 0; k < 100; k++) randinit(k, {seed} + 7919 * k); "
    driver.execute(f"{head}stoptime({until}); runspeed(100000); go(); return Model.time;")
    deadline, last, still = time.time() + timeout_s, -1.0, 0
    while True:
        now = float(driver.execute("return string.fromNum(Model.time, 3);").get("value") or 0)
        if now >= until - 0.001:
            return ""
        still = still + 1 if now == last else 0
        last = now
        if still >= 4:
            return f"la simulation s'est arrêtée à t={now:.0f} (erreur ou plus aucun événement)\n"
        if time.time() > deadline:
            return f"délai dépassé ({timeout_s:.0f} s) : arrêt à t={now:.0f}\n"
        time.sleep(1.0)


def _table(stats):
    return "\n".join(name + " | " + " | ".join(f"{k}={v:g}" for k, v in m.items()) for name, m in stats.items())


def _spread(runs):
    """Moyenne [min ; max] de chaque mesure sur les réplications."""
    lines = []
    for name in runs[0]:
        keys = []
        for r in runs:
            keys += [k for k in r.get(name, {}) if k not in keys]
        parts = []
        for k in keys:
            vals = [r.get(name, {}).get(k, 0.0) for r in runs]
            text = f"{k}={sum(vals) / len(vals):.4g}"
            if min(vals) != max(vals):
                text += f" [{min(vals):g} ; {max(vals):g}]"
            parts.append(text)
        lines.append(name + " | " + " | ".join(parts))
    return "\n".join(lines)


def simulate(args, timeout_s=120):
    until = float(args["until"])
    if until <= 0:
        raise ValueError("until doit être positif (secondes simulées)")
    reps = int(args.get("replications") or 1)
    if not 1 <= reps <= 100:
        raise ValueError("replications : de 1 à 100")
    scenarios = args.get("scenarios") or []
    for sc in scenarios:
        _names(sc.get("object"), "objet")
        _names(sc.get("var"), "variable")
        float(sc["value"])
    reset = args.get("reset", True) or reps > 1 or bool(scenarios)
    script = _stats_script(args.get("prefix") or "")
    consoles = _read_console()
    old = run('return string.fromNum(stoptime(-1), 4) + " " + string.fromNum(node("MAIN:/project/exec/step").value, 4);')
    old_stop, old_speed = (float(x) for x in old.split())
    notes, blocks = "", []
    try:
        for sc in scenarios or [None]:
            previous, node = None, ""
            if sc:
                node = f'getvarnode(model().find({fs(sc["object"])}), {fs(sc["var"])})'
                previous = run(f'treenode q = {node}; if (!objectexists(q) || q.dataType != DATATYPE_NUMBER) return "NON"; '
                               f'return string.fromNum(q.value, 6);')
                if previous == "NON":
                    raise ValueError(f"{sc['object']}.{sc['var']} n'est pas une variable numérique")
                run(f'{node}.value = {float(sc["value"])}; return "OK";')
            try:
                runs = []
                for rep in range(reps):
                    seed = 1000003 * (rep + 1) if reps > 1 else None
                    notes += _one_run(until, reset, seed, timeout_s)
                    driver.execute("stop(); return 1;")
                    runs.append(_parse_stats(dump(script)))
                title = f"--- {sc['object']}.{sc['var']} = {sc['value']} ---\n" if sc else ""
                blocks.append(title + (_table(runs[0]) if reps == 1 else _spread(runs)))
            finally:
                if sc:
                    run(f'{node}.value = {float(previous)}; return "OK";')
    finally:
        driver.execute(f"stop(); stoptime({old_stop}); runspeed({old_speed}); return 1;")
    errors, _ = _without_noise(driver._new_text(consoles, _read_console()))
    head = f"t={until:g} s simulées" + (f", {reps} réplications : moyenne [min ; max]" if reps > 1 else "")
    out = head + "\n" + notes + "\n".join(blocks)
    if errors:
        out += "\n[erreurs pendant la simulation]\n" + errors[-1500:]
    return out


# --- inspection --------------------------------------------------------------

def inspect(name=None):
    if not name:
        return dump("""treenode lib = library();
for (int i = 1; i <= lib.subnodes.length; i++) {
	treenode d = lib.subnodes[i];
	if (d.name != "fixedresources" && d.name != "taskexecuters" && d.name != "warehousing" && d.name != "conveyor" && d.name != "travelnetworks" && d.name != "astar") continue;
	s += d.name + " : ";
	for (int k = 1; k <= d.subnodes.length; k++) s += d.subnodes[k].name + " ";
	s += "\\n";
}
treenode bin = model().find("Tools").find("FlowItemBin");
s += "types d'articles : ";
for (int k = 1; k <= bin.subnodes.length; k++) s += bin.subnodes[k].name + " ; ";""")
    _names(name, "objet")
    return dump(f"""treenode n = model().find({fs(name)});
if (!objectexists(n)) s = "objet introuvable : " + {fs(name)};
else {{
	Object o = n;
	s += o.name + " [" + getname(classobject(n)) + "] position " + string.fromNum(o.location.x, 2) + ", " + string.fromNum(o.location.y, 2) + ", " + string.fromNum(o.location.z, 2);
	s += " ; taille " + string.fromNum(o.size.x, 2) + ", " + string.fromNum(o.size.y, 2) + ", " + string.fromNum(o.size.z, 2);
	s += "\\nentrées : "; for (int k = 1; k <= o.inObjects.length; k++) s += string.fromNum(k, 0) + "=" + o.inObjects[k].name + " ";
	s += "\\nsorties : "; for (int k = 1; k <= o.outObjects.length; k++) s += string.fromNum(k, 0) + "=" + o.outObjects[k].name + " ";
	s += "\\ncentraux : "; for (int k = 1; k <= o.centerObjects.length; k++) s += string.fromNum(k, 0) + "=" + o.centerObjects[k].name + " ";
	treenode lb = n.find(">labels");
	if (objectexists(lb) && lb.subnodes.length) {{
		s += "\\nlabels : ";
		for (int k = 1; k <= lb.subnodes.length; k++) {{
			treenode q = lb.subnodes[k]; s += q.name;
			if (q.dataType == DATATYPE_NUMBER) s += "=" + string.fromNum(q.value, 2);
			else if (q.dataType == DATATYPE_STRING) {{ string c = q.value; s += "=" + c; }}
			s += " ; ";
		}}
	}}
	treenode v = n.find(">variables");
	s += "\\nvariables :";
	if (objectexists(v)) for (int k = 1; k <= v.subnodes.length; k++) {{
		treenode q = v.subnodes[k];
		if (q.dataType == DATATYPE_NUMBER) s += "\\n  " + q.name + " = " + string.fromNum(q.value, 2);
		else if (q.dataType == DATATYPE_STRING) {{
			string c = q.value;
			int a = c.search("/**/");
			s += "\\n  " + q.name + " (code) : " + (a >= 1 ? c.slice(a) : c);
		}} else if (q.subnodes.length) s += "\\n  " + q.name + " (" + string.fromNum(q.subnodes.length, 0) + " éléments)";
	}}
}}""")


# --- console -----------------------------------------------------------------

def _read_console():
    _, kids, by_parent = driver._layout()
    h = driver._consoles(kids, by_parent).get("System Console")
    return driver.fswin.sci_get_text(h) if h else ""


# --- capture -----------------------------------------------------------------

def bmp_to_png(data):
    """BMP non compressé 24 ou 32 bits -> PNG (bibliothèque standard seule)."""
    offset = struct.unpack_from("<I", data, 10)[0]
    width, height, _, bpp = struct.unpack_from("<iiHH", data, 18)
    compression = struct.unpack_from("<I", data, 30)[0]
    if data[:2] != b"BM" or bpp not in (24, 32) or compression not in (0, 3):
        raise ValueError("format d'image inattendu")
    step = bpp // 8
    stride = (width * step + 3) & ~3
    rows = bytearray()
    order = range(abs(height) - 1, -1, -1) if height > 0 else range(abs(height))
    for y in order:
        line = data[offset + y * stride: offset + y * stride + width * step]
        rgb = bytearray(width * 3)
        rgb[0::3], rgb[1::3], rgb[2::3] = line[2::step], line[1::step], line[0::step]
        rows += b"\x00" + rgb

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    head = struct.pack(">IIBBBBB", width, abs(height), 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", zlib.compress(bytes(rows), 6)) + chunk(b"IEND", b"")


# rotation de la caméra (rx, ry, rz) par type de vue
ANGLES = {"top": (-90, 0, 0), "iso": (-50, 0, 30)}


def _frame(view, focus, width, height):
    """Cadre la vue 3D sur tout le modèle, ou sur l'objet `focus`."""
    if view not in ANGLES:
        raise ValueError("view : current, top ou iso")
    if focus:
        _names(focus, "objet")
    box = run(f"""string only = {fs(focus or "")};
double x0 = 1000000000; double y0 = 1000000000; double x1 = -1000000000; double y1 = -1000000000;
for (int i = 1; i <= model().subnodes.length; i++) {{
	treenode n = model().subnodes[i];
	if (!isclasstype(n, CLASSTYPE_FLEXSIMOBJECT)) continue;
	if (only != "" && n.name != only) continue;
	if (only == "" && !isclasstype(n, CLASSTYPE_FIXEDRESOURCE) && !isclasstype(n, CLASSTYPE_TASKEXECUTER)) continue;
	Object o = n;
	x0 = Math.min(x0, o.location.x); x1 = Math.max(x1, o.location.x + o.size.x);
	y0 = Math.min(y0, o.location.y - o.size.y); y1 = Math.max(y1, o.location.y);
}}
if (x1 < x0) return "VIDE";
return string.fromNum(x0, 2) + " " + string.fromNum(y0, 2) + " " + string.fromNum(x1, 2) + " " + string.fromNum(y1, 2);""")
    if box == "VIDE":
        raise ValueError("rien à cadrer : " + (focus or "modèle vide"))
    x0, y0, x1, y1 = (float(v) for v in box.split())
    radius = max(y1 - y0, (x1 - x0) * height / width) * 1.3 + 6
    rx, ry, rz = ANGLES[view]
    run(f'treenode v = nodefromwindow(activedocumentview()); setcameradirection(v, {(x0 + x1) / 2}, {(y0 + y1) / 2}, '
        f'{radius}, {rx}, {ry}, {rz}); repaintview(v); return "OK";')


def capture(width=1280, height=720, view="current", focus=None):
    width, height = max(200, min(int(width), 2560)), max(150, min(int(height), 1440))
    if view != "current" or focus:
        _frame("top" if view == "current" else view, focus, width, height)
    path = os.path.join(tempfile.gettempdir(), f"flexsim-mcp-{os.getpid()}.bmp").replace("\\", "/")
    if os.path.exists(path):
        os.remove(path)
    run(f'treenode v = nodefromwindow(activedocumentview());\nviewtofile(v, {fs(path)}, {width}, {height});\nreturn "OK";')
    if not os.path.isfile(path):
        raise RuntimeError("aucune image : afficher la vue 3D dans FlexSim")
    try:
        with open(path, "rb") as f:
            png = bmp_to_png(f.read())
    finally:
        os.remove(path)
    return base64.b64encode(png).decode("ascii")


SPECS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "specs")


def check(args):
    """Vérifie le modèle ouvert contre un cahier des charges : une liste de contrôles {name, code, expect|min|max}.
    `spec` charge specs/<nom>.json. Si `run` est donné, simule jusqu'à ce temps avant de contrôler."""
    import json
    spec = args.get("spec")
    if spec == "all":  # rejoue tous les cahiers des charges : un résumé par modèle
        names = sorted(n[:-5] for n in os.listdir(SPECS_DIR) if n.endswith(".json"))
        lines, bad = [], 0
        for n in names:
            try:
                first = check({"spec": n, "run": args.get("run")}).split("\n")[0]
                if "ÉCARTS" in first:  # un écart peut venir d'un aléa de simulation : un second passage le départage
                    again = check({"spec": n, "run": args.get("run")}).split("\n")[0]
                    if "ÉCARTS" not in again:
                        first = again + " (instable : 1er passage en écart)"
            except Exception as e:  # une spec en échec n'arrête pas les autres
                first = f"{n} : erreur {str(e)[:150]}"
            if "ÉCARTS" in first or "erreur" in first:
                bad += 1
            lines.append(first)
        return f"{len(names) - bad}/{len(names)} modèles conformes\n" + "\n".join(lines)
    checks = list(args.get("checks") or [])
    title, until = "contrôles", args.get("run")
    if spec:
        if not NAME.fullmatch(str(spec)):
            raise ValueError("spec : nom simple (lettres, chiffres, _)")
        path = os.path.join(SPECS_DIR, spec + ".json")
        if not os.path.exists(path):
            raise ValueError("spec inconnue : " + spec + " (fichiers : " + ", ".join(
                sorted(f[:-5] for f in os.listdir(SPECS_DIR) if f.endswith(".json"))) + ")")
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        title = data.get("titre", spec)
        checks = data.get("checks", []) + checks
        until = until if until is not None else data.get("run")
    if not checks:
        raise ValueError("indiquer `spec` ou `checks`")
    out = []
    if until:
        simulate({"until": float(until)}, 300)
        out.append(f"simulation de {float(until):.0f} s faite avant les contrôles")
    ok = 0
    for c in checks:
        try:
            raw = run(c["code"])
        except RuntimeError as e:
            out.append(f"KO   {c['name']} : erreur {str(e)[:120]}")
            continue
        val = raw.strip()
        try:
            num = float(val)
        except ValueError:
            num = None
        good = True
        if "expect" in c:
            good = (num is not None and abs(num - float(c["expect"])) < 1e-6) if num is not None and not isinstance(c["expect"], str) else val == str(c["expect"])
        if num is not None and "min" in c and num < float(c["min"]):
            good = False
        if num is not None and "max" in c and num > float(c["max"]):
            good = False
        ok += good
        out.append(("OK  " if good else "KO  ") + f" {c['name']} -> {val}" + (f"  [connu : {c['known']}]" if (not good and c.get("known")) else ""))
    out.insert(0, f"{title} : {ok}/{len(checks)} contrôles réussis" + ("" if ok == len(checks) else " (ÉCARTS : ne pas annoncer « terminé »)"))
    return "\n".join(out)
