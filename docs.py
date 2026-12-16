"""Aide FlexScript : index de la doc locale de FlexSim, fiche de pièges et erreurs raccourcies.

Sans dépendance. La doc est lue dans <FlexSim>/help (CommandReference + FlexScriptAPIReference),
l'index est construit au premier appel et gardé en mémoire (environ 1 s).
"""
import os
import re
import xml.etree.ElementTree as ET

DEFAULT_ROOT = "C:/Program Files/Autodesk/FlexSim 2027"

# Pièges appris à l'usage (France : ce que FlexSim 2027 accepte ou refuse).
PITFALLS = [
    ("agv path chemin control point controlpoint navigator", "AGV par script : les chemins et points de contrôle sont des ENFANTS du navigateur, pas du modèle. "
    "nav = navigateur créé par flexsim_build (type /AGV/AGVNavigator) ; p = createinstance(library().find(\"/AGV/StraightPath\"), nav) ; "
    "régler p.location, p.rotation (z), p.size, setvarnum(p,\"length\",L) ; puis function_s(p,\"finalizeSpatialChanges\") "
    "(construit les points) ; function_s(p1,\"joinTo\",p2,distSurP1,distSurP2) crée le virage ; "
    "ControlPoint idem (createinstance dans nav, location, finalizeSpatialChanges) ; function_s(nav,\"addMember\",te) enregistre un AGV ; "
    "vitesses : agvTypes[1].speeds (ligne 5 avant droit, ligne 10 arrière droit). Aire de contrôle : node(\"MAIN:/project/exec/globals/editmodes/AGV/AGV::ControlArea\") = mode ; q = function_s(mode,\"addControlArea\",x,y,0,model(),0) ; function_s(mode,\"dragCorner\",q,x2,y2,0) ; function_s(mode,\"validateSizes\",q) ; function_s(q,\"finalizeSpatialChanges\") ; setvarnum(q,\"maxAllocations\",n). Un seul navigateur (donc un seul réseau) par modèle : CP et AGV s'enregistrent toujours auprès du premier et les AGV repartent du premier chemin. Après les joinTo, refaire finalizeSpatialChanges sur les virages créés (sinon « route introuvable »). Un chemin de desserte est à double sens (isTwoWay=1) ainsi que son virage de raccord, sinon l'AGV ne peut pas y revenir. Mettre un point de contrôle d'attente avant chaque poste pour éviter l'interblocage."),

    ("operateur reglage setup processeur", "Opérateur de réglage : relier l'Operator au poste avec `centers`, puis `setvarnum(poste, \"usesetupoperators\", 1)` (nrofsetupoperators = 1). Le temps de réglage `setuptime` est alors attendu de l'opérateur."),
    ("slug builder convoyeur train accumulation", "Slug Builder (train de colis) : sur le convoyeur, `isSlugBuilder=1`, `isSlugReadyByFillPercent=0`, `isSlugReadyByItemCount=1`, `slugItemCount=4`. Marche sans autre réglage."),
    ("photoeye cellule photoelectrique onblock onclear", "PhotoEye : à poser par l'interface (glisser « Photo Eye » de la bibliothèque sur le convoyeur ; nommées PE1, PE2...). Leur fenêtre de propriétés reste vide et aucun noeud de déclencheur n'existe par script. Pour réagir : flexsim_processflow avec wait {object: \"PE1\", event: \"OnBlock\"} (ou OnClear), et setvarnum(PE1, \"blockTime\", 2) pour le temps de blocage. Réglage global des couleurs : menu contextuel > Conveyor System Properties."),
    ("mtbf etats panne apply states", "« Apply MTBF to a set of states » : la variable `mtbfstates` de l'objet MTBFMTTR (dans Tools/MTBFMTTR) n'a pas d'effet mesurable avec les valeurs 1, 3, 8, 16. Non résolu."),
    ("rack etiquette slot type niveau couleur rangement matching labels", "Rack par type (modèle 12) : `level.setSlotLabels(\"Type\", v)` pose le label sur tous les emplacements d'un niveau, mais les labels sont perdus au reset : le refaire au début du code `slotAssignment`, puis `if (slot.Type != type) continue;`. Couleur : `item.color = Color.red`. Taille : `item.size = Vec3(1,1,1)`. Zone au sol de 10 emplacements : `maxcontent` = 10 (les dimensions bays/levels ne se règlent pas par script)."),
    ("verifier cahier des charges conformite cours check", "Avant d'annoncer un modèle terminé : relire le cours (texte ET images des pages de disposition), écrire ou compléter specs/modeleNN.json (contrôles chiffrés : dimensions, couleurs, règles, résultats) et lancer flexsim_check spec=modeleNN. Un seul KO = pas terminé."),
    ("liste globale list pull push flux tire palettisation couches", "Liste globale : `treenode n = dropuserlibraryobject(library().find(\"List\")); n.name = \"Produits\";` (se place seule dans Tools/GlobalLists). `List(\"Produits\").push(item)` ; `List.PullResult r = List(\"Produits\").pull(\"WHERE Type = 2\", 4, 1); Object p = r[i];` (caster en Object ; le filtre lit le label Type). Flux : un Process Flow sur OnEntry du stock qui pousse l'article, un autre en boucle (delay 20 puis code) qui tire par couche. Ne pas tirer chaque seconde avec require = request : rien ne sort."),
    ("process flow structure reference blocs empiles liaison boucle flèche souris", "Process Flow : blocs EMPILÉS (même x=131, y espacés de 20), créés par createinstance + setnodenum(spatialx/spatialy) (pas createcopy : bloc vide), chaînés next/prev. Les flèches (source->pile, boucle) sont des connexions de PORT : celles créées par script sont EFFACÉES au Reset/Run, seules celles TIRÉES À LA SOURIS (du rond de port du bloc vers le bloc cible) persistent. Une flèche déposée sur une pile s'accroche à la TÊTE de la pile : pour boucler sur un bloc du milieu, couper la pile avant lui (le builder le fait). Vérifier avec les nombres de outObjects/inObjects de chaque bloc. Ne jamais boucler par next (FlexSim se fige à l'ouverture)."),
    ("process flow vide canvas dessin spatialx activites hang fige", "Onglet de Process Flow vide = blocs créés par createcopy (sans attributs spatiaux, irréparables : refaire le flux avec createinstance). Position : setnodenum(spatialx(n),131); setnodenum(spatialy(n),y). Sans flèche de port tirée à la souris, le jeton ne quitte pas la source après un Reset. Fonctionnement vérifié : M12, M14 à M17 (13/13, 5/5, 8/8, 7/7, 8/8)."),
    ("decision point routage conveyor sendItem merge controller", "Convoyeur : Decision Point = createinstance de /conveyor/DecisionPoint, doit être posé SUR l'axe du convoyeur (finalizeSpatialChanges rattache `dp.conveyor`). Merge Controller : contextdragconnection(mc, convoyeur, \"A\") crée les lanes, puis (mc, decisionpoint, \"A\"). Le déclencheur OnArrival (variable arrivaltrigger) posé par script ne s'exécute pas : routage d'un colis par Conveyor.sendItem(item, dest) non réussi en M11."),
    ("mtbfstates plantage ferme flexsim etats panne", "Pannes comptées seulement en usinage (Apply MTBF to a set of states) : `treenode st = model().find(\"Tools/MTBFMTTR/<nom>\").find(\">variables/mtbfstates\"); st.value = 1; nodeinsertinto(st).value = STATE_PROCESSING;` (une fois). Vérifié : % panne passe de 73 % à 4,2 % sur 1 semaine. Ne pas lancer 4 semaines d'un coup sur tout le projet (trop lourd, FlexSim s'est fermé) : 1 semaine."),
    ("rack copie createcopy labels reset slotLabels resetLabels", "Un Rack copié (createcopy) perd ses labels de slot au reset ; la copie de M12_Rack plante même à l'OnReset. Contournement : Process Flow démarrant à t=0 qui rappelle level.setSlotLabels. Les labels peints sur le rack d'origine survivent au reset."),
    ("variable objet", "Écrire `Object x = model().find(\"nom\");` et non `Object(...)`. `treenode` pour les noeuds bruts (rank, content, getname)."),
    ("try catch exception", "`try/catch` n'est pas accepté. Tester avant (objectexists, longueur) plutôt que d'attraper."),
    ("tableau chaîne array string", "Les tableaux de chaînes `string t[3]` ne compilent pas : utiliser `Array a = [\"x\",\"y\"];` ou des if/else."),
    ("chemin nom noeud path", "Chemin d'un noeud : `node.getPath()` ou `nodetopath(node, 1)` (1 = chemin complet) ; `getname(node)` pour le nom."),
    ("sous-chaîne texte left substr", "Pas de `left()` : utiliser `s.substr(debut, longueur)`, `s.length`, `s.find(\"x\")`."),
    ("boucle foreach", "`foreach` n'existe pas sur des littéraux : boucle `for(int i=1;i<=content(n);i++){ treenode x=rank(n,i); }`."),
    ("fonction déclaration function void", "On ne peut pas déclarer de fonction (`function void ...`) dans un script de la fenêtre Script."),
    ("chaîne longue tronquée résultat fichier", "Le champ résultat coupe les longues chaînes : écrire dans un fichier (fileopen/fpt/fileclose) ou utiliser features.dump."),
    ("label reset labels assert", "Les labels des objets sont remis à zéro au reset du modèle : `labels.assert(\"nom\")` au démarrage."),
    ("indexOf position base 1 chaîne", "`s.indexOf(\"x\")` est en base 1 : 1 = au début, -1 = absent (donc `== 1` pour « commence par »). `setnodestr` sur un code (sendtoport, creationtrigger) ne le recompile pas : appeler `buildnodeflexscript(noeud)` ensuite. Source -> 3 convoyeurs par type : connecter la source à chaque entrée (contextdragconnection) et mettre dans `>variables/sendtoport` : `Object item = param(1); return getlabel(item,\"Type\");`."),
    ("merge controller fusion lignes slug jonction", "Merge Controller (modèle 11) : les lignes doivent déboucher PHYSIQUEMENT sur le collecteur (pas par ExitTransfer/EntryTransfer, qui téléportent) : un convoyeur de jonction par ligne (rotation ±45° pour rejoindre l'axe), contextdragconnection(ligne, jonction, \"A\") puis (jonction, collecteur, \"A\"). Puis `mc = createinstance(library().find(\"/conveyor/MergeController\"), model())`, contextdragconnection(mc, ligne_i, \"A\") pour chaque ligne, un DecisionPoint posé sur l'axe du collecteur (+ finalizeSpatialChanges) et contextdragconnection(mc, dp, \"A\"). Contrôle : variables slugBuildLanes (3) et decisionPoints (1) du contrôleur ; ses outObjects restent vides."),
    ("numtostring arrondi décimale", "`numtostring(x)` ARRONDIT à l'entier : utiliser `numtostring(x,0,2)` pour 2 décimales (sinon un contrôle de couleur lit 0 ou 1)."),
    ("boîte compiler cmdcompile bloque", "La boîte « compiler d'abord ? » bloque tout appel MCP tant qu'elle est ouverte (flexsim_check échoue) : la fermer avec OK. Ne pas appeler cmdcompile() sur un modèle utilisateur (boîte « erreurs de syntaxe / Visual C++ », Annuler)."),
    ("sauvegarde fsm ctrl s backup", "`flexsim_backup save` n'écrit qu'une copie .t ; pour enregistrer le .fsm : Ctrl+S dans FlexSim (ou save_as une fois, nom nouveau)."),
    ("go asynchrone simulation run", "`go()` rend la main tout de suite : utiliser l'outil flexsim_run (attend la fin et lit les statistiques)."),
    ("compilation erreur silencieuse build", "`buildnodeflexscript` renvoie 0 même en cas de succès : vider la Compiler Console avant, chercher « Error » après."),
    ("process flow liste ressource zone", "Process Flow par script : les blocs List, Resource, Zone ne marchent pas (OnReset échoue). Variable, Delay, Sink, sources, tâches (CreateTS, TELoad...) marchent."),
    ("process flow chaînage next prev", "Chaîner deux activités : `nodepoint(getvarnode(a,\"next\"), b); nodepoint(getvarnode(b,\"prev\"), a);` (nodejoin ne marche pas)."),
    ("process flow source temporisée attachObject", "Sources ScheduleSource/InterArrivalSource/EventTriggeredSource : `function_s(pf,\"attachObject\",pf);` après avoir créé la source."),
    ("boîte dialogue figé unusual container", "`dropuserlibraryobject` d'une activité ouvre « Unusual Container » et fige la simulation : ne pas l'utiliser pour des activités (createcopy)."),
    ("tableau de bord dashboard graphique chart", "`applicationcommand(\"adddashboard\")` crée un tableau de bord, mais les graphiques créés par `createGraphWindow` restent vides en 2027."),
    ("décision decide split connecteur", "Les connecteurs (Decide, Split) ne sont pas créables par script : `createConnector` lève une exception."),
    ("main window fenêtre firefox", "La fenêtre FlexSim est repérée par sa classe CWindowMainAppWnd (une fenêtre de navigateur peut porter un titre « Autodesk FlexSim »)."),
]

_index = None


def help_root():
    for base in (DEFAULT_ROOT,):
        p = os.path.join(base, "help")
        if os.path.isdir(p):
            return p
    try:  # installation ailleurs : déduite du processus FlexSim ouvert
        import features
        p = os.path.join(features.install_dir(), "help")
        if os.path.isdir(p):
            return p
    except Exception:
        pass
    return None


def _text(el):
    return re.sub(r"\s+", " ", "".join(el.itertext())).strip() if el is not None else ""


def _first_code(el):
    c = el.find(".//code") if el is not None else None
    return _text(c)[:200] if c is not None else ""


def _cut(s, n):
    return s if len(s) <= n else s[: n - 1] + "…"


def _build():
    root = help_root()
    entries = []  # (nom, signature, résumé, exemple)
    if not root:
        return entries
    cmd = os.path.join(root, "CommandReference", "Commands.xml")
    if os.path.isfile(cmd):
        try:
            tree = ET.parse(cmd)
            for c in tree.getroot().iter("command"):
                name = _text(c.find("name"))
                if not name:
                    continue
                short = _text(c.find("shortdescription")) or _text(c.find("description"))
                entries.append((name, name + _text(c.find("parameters")) + " -> " + (_text(c.find("returntype")) or "void"),
                                short, ""))
        except ET.ParseError:
            pass
    api = os.path.join(root, "FlexScriptAPIReference")
    for dirpath, _, files in os.walk(api):
        for f in files:
            if not f.endswith(".xml"):
                continue
            try:
                r = ET.parse(os.path.join(dirpath, f)).getroot()
            except ET.ParseError:
                continue
            cls = r.get("name") or f[:-4]
            entries.append((cls, cls, _text(r.find("Summary")), ""))
            for m in r:
                if m.tag not in ("Method", "Property", "StaticMethod", "StaticProperty"):
                    continue
                name = m.get("name")
                if not name:
                    continue
                if m.tag.endswith("Property"):
                    sig = f"{cls}.{name}: {m.get('return-type') or '?'}" + (" (lecture seule)" if m.get("readonly") == "true" else "")
                else:
                    sigs = m.findall("Signature")
                    sig = f"{cls}.{name}(" + ", ".join(
                        f"{p.get('type') or p.get('return-type') or ''} {p.get('name') or ''}".strip()
                        for p in (sigs[0].iter("Param") if sigs else [])) + ")"
                    if sigs and sigs[0].get("return-type"):
                        sig += " -> " + sigs[0].get("return-type")
                entries.append((cls + "." + name, sig, _text(m.find("Summary")), _first_code(m)))
    return entries


def _tokens(q):
    return [t for t in re.findall(r"[a-zA-Z0-9_]+", q.lower()) if len(t) > 1]


def search(query, limit=5):
    """Texte compact : pièges correspondants, puis signatures de la doc locale."""
    global _index
    toks = _tokens(query)
    if not toks:
        raise ValueError("indiquer un mot-clé (nom de commande, classe ou sujet)")
    out = []
    for key, tip in PITFALLS:
        k = key.lower()
        if sum(t in k or t in tip.lower() for t in toks) >= max(1, (len(toks) + 1) // 2):
            out.append("PIÈGE · " + tip)
    if _index is None:
        _index = _build()
    scored = []
    for name, sig, summ, ex in _index:
        n = name.lower()
        last = n.rsplit(".", 1)[-1]
        s = 0
        for t in toks:
            if t == n or t == last:
                s += 10
            elif t in last:
                s += 5
            elif t in n:
                s += 3
            elif t in summ.lower():
                s += 1
        if s and summ.lower().startswith("deprecated"):
            s -= 2
        if s > 0:
            scored.append((s, len(name), name, sig, summ, ex))
    scored.sort(key=lambda x: (-x[0], x[1]))
    for _, _, name, sig, summ, ex in scored[:limit]:
        line = sig + (" — " + _cut(summ, 140) if summ else "")
        if ex:
            line += "\n    ex: " + ex
        out.append(line)
    if not _index:
        out.append("(doc locale introuvable : " + (help_root() or "dossier help absent") + ")")
    return "\n".join(out) or "rien trouvé pour : " + query


# --- erreurs raccourcies ------------------------------------------------------

_PREFIX = re.compile(r"(?:VIEW|MODEL|MAIN):[^\t>]*>?script\s*(?:Line\s+(\d+))?")
_CASCADE = ("Could not finish parsing", "Could not resolve correct operator", "Invalid type for",
            "Could not find a matching", "Not enough parameters")


def compact_errors(text, max_lines=6):
    """Dédoublonne, retire le préfixe de chemin et les erreurs en cascade ; ajoute une piste si connue."""
    lines, seen = [], set()
    root_cause = [l for l in text.splitlines() if re.search(r"Unknown (command|type|function)|syntax error|not defined|Not enough parameters", l)]
    for raw in text.splitlines():
        l = raw.strip()
        if not l:
            continue
        l = l.replace("Flexscript Error", "").strip()
        m = _PREFIX.search(l)
        if m:
            l = (f"ligne {m.group(1)} : " if m.group(1) else "") + _PREFIX.sub("", l).strip()
        l = re.sub(r"\s+", " ", l).strip()
        if not l or l.startswith("ligne") and l.endswith(":"):
            continue
        if root_cause and any(c in l for c in _CASCADE) and "Not enough parameters" not in l:
            continue
        if l in seen or not l:
            continue
        seen.add(l)
        lines.append(l)
    hints = []
    for l in lines:
        m = re.search(r"Unknown command (\w+)", l)
        if m:
            name = m.group(1)
            tip = [t for k, t in PITFALLS if name.lower() in k.lower() or name.lower() in t.lower()]
            hits = [s for n, s, _, _ in _ensure() if n.lower() == name.lower() and "." not in n]
            if tip:
                hints.append("piste : " + tip[0])
            elif hits:
                hints.append("piste : " + hits[0])
            else:
                hints.append(f"piste : « {name} » n'existe pas ; flexsim_aide pour chercher l'équivalent")
        if "Unknown type function" in l:
            hints.append("piste : pas de déclaration de fonction dans ce script")
    out = lines[:max_lines] + (["(+%d lignes)" % (len(lines) - max_lines)] if len(lines) > max_lines else [])
    return "\n".join(out + sorted(set(hints)))


def _ensure():
    global _index
    if _index is None:
        _index = _build()
    return _index
