"""Outils de haut niveau : construction, simulation mesurée, capture et sauvegarde.

Tout passe par driver.execute (fenêtre Script de FlexSim) ; aucune dépendance.
"""
import base64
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
FOLDERS = ["/fixedresources/", "/taskexecuters/", "/warehousing/", "/conveyor/", "/travelnetworks/", "/"]
DESTRUCTIVE = re.compile(
    r"(\.destroy\s*\(|\bdestroyobject\s*\(|\bdestroynode\b|\bclearcontents\s*\(|\.subnodes\.clear\s*\("
    r"|\bnewmodel\s*\(|\bloadmodel\b|\bcmdloadtree\s*\(|\bdeletemodel\b)")
NOISE = ("OnMouseMove", "treewin__")


def fs(text):
    """Chaîne FlexScript littérale."""
    return '"' + str(text).replace("\\", "\\\\").replace('"', '\\"').replace("\r", "").replace("\n", "\\n") + '"'


def run(code, timeout_s=120):
    """Exécute et renvoie le résultat ; lève si FlexSim signale une erreur."""
    r = driver.execute(code, timeout_s)
    if r.get("error"):
        raise RuntimeError(r["error"])
    if r.get("value") == "Unable to build correctly" or "exception" in r.get("System Console", "").replace("OnMouseMove", ""):
        details = r.get("Compiler Console") or _without_noise(r.get("System Console", ""))[0]
        if details:
            raise RuntimeError("erreur FlexScript :\n" + details[-1500:])
    return r.get("value") or ""


def _without_noise(text):
    """Retire les exceptions d'interface liées au survol de la souris. Renvoie (texte, nombre retiré)."""
    blocks = re.split(r"(?m)^(?=time: )", text)
    kept = [b for b in blocks if not any(n in b for n in NOISE)]
    return "".join(kept).strip(), len(blocks) - len(kept)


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


def build_script(spec):
    """Vérifie la demande et renvoie (script de contrôle, script de construction, noms créés)."""
    objects = spec.get("objects") or []
    flows = spec.get("flows") or []
    centers = spec.get("centers") or []
    transports = spec.get("transports") or []
    if not (objects or flows or centers or transports):
        raise ValueError("rien à construire : indiquer objects, flows, centers ou transports")

    new = []
    for o in objects:
        name = _names(o.get("name"), "nom")
        if name in new:
            raise ValueError("nom en double : " + name)
        new.append(name)
        t = o.get("type")
        if not isinstance(t, str) or not re.fullmatch(r"/?[\w/]+", t):
            raise ValueError(f"type invalide pour {name} : {t!r}")

    refs = []
    for chain in flows:
        if len(chain) < 2:
            raise ValueError("chaque flux relie au moins deux objets")
        refs += chain
    for pair in centers + transports:
        if len(pair) != 2:
            raise ValueError("centers et transports : paires [a, b]")
        refs += pair
    for r in refs:
        _names(r, "référence")

    check = ['string err = "";']
    for o in objects:
        t = o["type"]
        paths = [t] if t.startswith("/") else [f + t for f in FOLDERS]
        cond = " && ".join(f"!objectexists(library().find({fs(p)}))" for p in paths)
        check.append(f'if ({cond}) err += "type inconnu : " + {fs(t)} + "; ";')
        check.append(f'if (objectexists(model().find({fs(o["name"])}))) err += "existe déjà : " + {fs(o["name"])} + "; ";')
    for r in sorted(set(refs) - set(new)):
        check.append(f'if (!objectexists(model().find({fs(r)}))) err += "objet introuvable : " + {fs(r)} + "; ";')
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

    for chain in flows:
        for a, c in zip(chain, chain[1:]):
            b.append(f'contextdragconnection(model().find({fs(a)}), model().find({fs(c)}), "A");')
    for a, c in centers:
        b.append(f'contextdragconnection(model().find({fs(a)}), model().find({fs(c)}), "S");')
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
    return (f"créé : {len(new)} objet(s) demandés, {out.split()[1]} nœud(s) ajoutés ; "
            f"{len(spec.get('flows') or [])} flux, {len(spec.get('transports') or [])} transport(s), règles compilées.\n"
            f"sauvegarde d'avant : {saved}")


# --- simulation --------------------------------------------------------------

STATS = """double t = Model.time;
string s = "nom | entrées | sorties | contenu | occupation%\\n";
for (int i = 1; i <= model().subnodes.length; i++) {
	treenode n = model().subnodes[i];
	if (!isclasstype(n, CLASSTYPE_FLEXSIMOBJECT)) continue;
	int te = isclasstype(n, CLASSTYPE_TASKEXECUTER);
	int fr = isclasstype(n, CLASSTYPE_FIXEDRESOURCE);
	if (!te && !fr) continue;
	if (PREFIX != "" && n.name.search(PREFIX) != 1) continue;
	Object o = n;
	s += o.name + " | " + string.fromNum(o.stats.input.value, 0) + " | " + string.fromNum(o.stats.output.value, 0);
	s += " | " + (fr ? string.fromNum(n.subnodes.length, 0) : "-");
	s += " | " + (te && t > 0 ? string.fromNum(100 * (1 - o.stats.state().getTotalTimeAt(STATE_IDLE) / t), 0) : "-") + "\\n";
}
return s;"""


def simulate(args, timeout_s=120):
    until = float(args["until"])
    if until <= 0:
        raise ValueError("until doit être positif (secondes simulées)")
    prefix = args.get("prefix") or ""
    reset = "resetmodel(); " if args.get("reset", True) else ""
    consoles = _read_console()
    old = run('return string.fromNum(stoptime(-1), 4) + " " + string.fromNum(node("MAIN:/project/exec/step").value, 4);')
    old_stop, old_speed = (float(x) for x in old.split())
    note = ""
    try:
        driver.execute(f"{reset}stoptime({until}); runspeed(100000); go(); return Model.time;")
        deadline, last, still = time.time() + timeout_s, -1.0, 0
        while True:
            now = float(driver.execute("return string.fromNum(Model.time, 3);").get("value") or 0)
            if now >= until - 0.001:
                break
            still = still + 1 if now == last else 0
            last = now
            if still >= 4:
                note = f"la simulation s'est arrêtée à t={now:.0f} (erreur ou plus aucun événement)\n"
                break
            if time.time() > deadline:
                note = f"délai dépassé ({timeout_s:.0f} s) : arrêt à t={now:.0f}\n"
                break
            time.sleep(1.0)
    finally:
        driver.execute(f"stop(); stoptime({old_stop}); runspeed({old_speed}); return 1;")
    stats = run(f"string PREFIX = {fs(prefix)};\n" + STATS)
    at = run("return string.fromNum(Model.time, 1);")
    errors, noise = _without_noise(driver._new_text(consoles, _read_console()))
    out = f"t={at} s simulées\n{note}{stats}"
    if errors:
        out += "\n[erreurs pendant la simulation]\n" + errors[-1500:]
    return out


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


def capture(width=1280, height=720):
    width, height = max(200, min(int(width), 2560)), max(150, min(int(height), 1440))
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
