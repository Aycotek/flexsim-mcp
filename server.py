"""Serveur MCP (stdio, sans dépendance) pour piloter la session FlexSim ouverte.

Le code FlexScript passe par la fenêtre Script de FlexSim, pilotée par messages
Windows (voir driver.py) : pas de capture d'écran, pas de clic visible.
"""
import json
import os
import re
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import docs  # noqa: E402
import driver  # noqa: E402
import features  # noqa: E402
import fswin  # noqa: E402

TOOLS = [
    {
        "name": "flexsim_exec",
        "description": (
            "Exécute du FlexScript dans FlexSim ; renvoie la valeur du `return` et les erreurs (courtes, avec piste). "
            "Données volumineuses : construire une chaîne. Sauvegarde auto avant suppression. Doute sur une commande : flexsim_aide."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "code": {"type": "string", "description": "Code FlexScript à exécuter."},
                "file": {"type": "string", "description": "Chemin d'un fichier .fs à exécuter à la place de `code`."},
                "timeout_s": {"type": "number", "description": "Délai maximal en secondes (défaut 120)."},
                "backup": {"type": "boolean", "description": "Sauvegarder avant un code destructif (défaut true)."},
            },
        },
    },
    {
        "name": "flexsim_aide",
        "description": "Cherche une commande, classe ou méthode FlexScript dans la doc locale (signature + exemple) et les pièges connus. À consulter avant d'écrire du code incertain.",
        "inputSchema": {"type": "object", "properties": {"q": {"type": "string", "description": "mot-clé"}, "n": {"type": "integer", "description": "résultats (défaut 5)"}}, "required": ["q"]},
    },
    {
        "name": "flexsim_model",
        "description": (
            "Résumé compact du modèle ouvert : fichier, temps simulé, et une ligne par objet "
            "(nom [classe] @x,y -> sorties ~ liaisons centrales)."
        ),
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "flexsim_inspect",
        "description": "Réglages d'un objet : ports, labels, variables et leur code. Sans `name` : types d'objets et d'articles disponibles.",
        "inputSchema": {"type": "object", "properties": {"name": {"type": "string"}}},
    },
    {
        "name": "flexsim_build",
        "description": (
            "Crée des objets, les relie et affecte les transports en un appel, puis compile leurs règles "
            "(obligatoire pour qu'ils fonctionnent). Refuse d'écraser un objet existant ; sauvegarde avant. "
            "Types : Source, Queue, Processor, Sink, Combiner, Operator, Transporter, TaskExecuter, Robot, Elevator, "
            "ASRSvehicle, Crane, Dispatcher, Rack, FloorStorage, StraightConveyor, Separator, MultiProcessor, "
            "NetworkNode, VisualTool. Réseau de déplacement : relier par `flows` les nœuds entre eux, puis chaque "
            "nœud à la ressource mobile et à chaque poste desservi. Navigation A* : `astar`. "
            "Routage : vars sendtoport (ex. \"item.Type\"). La réponse liste les ports dans l'ordre."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "objects": {"type": "array", "description": "Objets à créer.", "items": {"type": "object", "properties": {
                    "name": {"type": "string"}, "type": {"type": "string"},
                    "x": {"type": "number"}, "y": {"type": "number"}, "z": {"type": "number"},
                    "size": {"type": "array", "items": {"type": "number"}, "description": "[x, y, z]"},
                    "color": {"type": "array", "items": {"type": "number"}, "description": "[r, g, b] de 0 à 1"},
                    "rotation": {"type": "number", "description": "degrés autour de z"},
                    "length": {"type": "number", "description": "convoyeur : longueur ; x,y = départ"},
                    "vars": {"type": "object", "description": "ex. {\"cycletime\": \"10\", \"maxcontent\": 20} ; une chaîne est une expression FlexScript"},
                    "hide_name": {"type": "boolean"},
                    "item": {"type": "string", "description": "Source : type d'article (Box, Pallet...)."},
                    "components": {"type": "object", "description": "Combiner : quantité par port d'entrée, ex. {\"2\": 4}."},
                    "processes": {"type": "array", "items": {"type": "object"}, "description": "MultiProcessor : [{name, time, operators}]."},
                    "look": {"type": "string", "description": "Copier l'apparence d'un objet ou d'un type, ex. \"Queue\"."},
                    "labels": {"type": "object", "description": "Labels de l'objet, ex. {\"Type\": 1}."},
                    "triggers": {"type": "object", "description": "OnCreation, OnEntry, OnExit, OnProcessFinish, OnSetupFinish, OnLoad, OnUnload, OnReset, OnMessage -> code FlexScript (current et item définis)."},
                    "schedule": {"type": "array", "items": {"type": "array"}, "description": "Source : planning d'arrivée [[temps, nom, quantité], ...]."}},
                    "required": ["name", "type"]}},
                "agv": {"type": "object", "description": "Réseau AGV : {loop: [[x,y],...] boucle fermée parcourue dans l'ordre, radius: rayon des virages ; paths: [[[x1,y1],[x2,y2]] ou {from,to,two_way,spur}], joins: [[chemin,distance,chemin,distance],...] (distance None = bout), control_points: [{name,x,y,object}], wait (défaut vrai : points d'attente contre l'interblocage), members: [TaskExecuter], speeds: {forward, reverse}, areas: [{name,x1,y1,x2,y2,max}] (aires de contrôle), prefix}."},
                "astar": {"type": "object", "description": "{members: [ressources mobiles ou obstacles], barriers: [[[x1,y1],[x2,y2]], ...]}"},
                "tables": {"type": "array", "items": {"type": "object"}, "description": "Tables globales [{name, rows: [[...]]}]."},
                "timetables": {"type": "array", "items": {"type": "object"}, "description": "Emplois du temps [{name, members: [...], down: [[début_s, durée_s]], repeat: période_s (défaut 86400)}]."},
                "breakdowns": {"type": "array", "items": {"type": "object"}, "description": "Pannes [{name, members: [...], mtbf, mttr, first}] (expressions, en secondes)."},
                "flows": {"type": "array", "items": {"type": "array", "items": {"type": "string"}}, "description": "Chaînes de flux, ex. [[\"A\",\"B\",\"C\"]]"},
                "centers": {"type": "array", "items": {"type": "array", "items": {"type": "string"}}, "description": "Liaisons centrales [a, b] (opérateur de process, dispatcher)."},
                "transports": {"type": "array", "items": {"type": "array", "items": {"type": "string"}}, "description": "[expéditeur, ressource mobile] ; l'expéditeur peut être un convoyeur."},
                "reset": {"type": "boolean", "description": "Réinitialiser ensuite (défaut true)."},
            },
        },
    },
    {
        "name": "flexsim_processflow",
        "description": (
            "Crée un Process Flow général : des jetons parcourent les étapes dans l'ordre, sans embranchement. "
            "Étapes (une clé chacune) : delay (s ou expression), code (FlexScript ; token, token.item), "
            "set {label: expression}, wait {object, event}, puis tâches d'une ressource mobile : resource (nom), "
            "travel (nom ou \"item\"), work (s), load (\"item\"), unload (nom), end (termine la séquence). "
            "Pas de listes ni de décisions."
        ),
        "inputSchema": {"type": "object", "properties": {
            "name": {"type": "string"},
            "start": {"type": "object", "description": "{at: temps} (un jeton), {every: \"exponential(0,10,1)\"} "
                                                       "ou {on: {object, event}} (jeton avec token.item)."},
            "steps": {"type": "array", "items": {"type": "object"}},
            "repeat": {"description": "true, ou le numéro de l'étape où revenir en boucle."}},
            "required": ["name", "steps"]},
    },
    {
        "name": "flexsim_run",
        "description": (
            "Simule jusqu'à `until` s à vitesse max ; renvoie par objet entrées, sorties, contenu, séjour, % par état, "
            "et les erreurs. Réplications et scénarios (variable numérique) possibles ; état d'origine restauré."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "until": {"type": "number", "description": "Temps simulé à atteindre, en secondes."},
                "reset": {"type": "boolean", "description": "Repartir de zéro (défaut true)."},
                "prefix": {"type": "string", "description": "Ne détailler que les objets dont le nom commence ainsi."},
                "timeout_s": {"type": "number", "description": "Délai réel maximal par simulation (défaut 120)."},
                "replications": {"type": "integer", "description": "1 à 100 : moyenne, min et max."},
                "scenarios": {"type": "array", "items": {"type": "object"}, "description": "[{object, var, value}] : une série par valeur."},
            },
            "required": ["until"],
        },
    },
    {
        "name": "flexsim_capture",
        "description": "Image de la vue 3D active de FlexSim (sans capture d'écran de l'ordinateur). "
                       "view=top ou iso recadre la caméra sur tout le modèle, focus sur un objet.",
        "inputSchema": {"type": "object", "properties": {
            "width": {"type": "integer"}, "height": {"type": "integer"},
            "view": {"type": "string", "enum": ["current", "top", "iso"]}, "focus": {"type": "string"}}},
    },
    {
        "name": "flexsim_check",
        "description": ("Vérifie le modèle ouvert contre le cahier des charges du cours : `spec` (nom d'un fichier de specs/, ex. modele12 ; `all` rejoue tous les modèles et donne un résumé) "
                        "et/ou `checks` [{name, code FlexScript qui retourne une valeur, expect|min|max}]. `run` simule d'abord. "
                        "À lancer avant d'annoncer qu'un modèle est terminé ; chaque écart est listé."),
        "inputSchema": {"type": "object", "properties": {"spec": {"type": "string"}, "run": {"type": "number"},
                        "checks": {"type": "array", "items": {"type": "object"}}}},
    },
    {
        "name": "flexsim_backup",
        "description": (
            "Sauvegardes du modèle, sans changer le fichier ouvert : save, list, ou restore "
            "(remplace le modèle ouvert ; la dernière sauvegarde si `file` est absent). save_as enregistre le "
            "modèle sous un nouveau fichier .fsm, qui devient le document ouvert, sans jamais écraser."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"action": {"type": "string", "enum": ["save", "list", "restore", "save_as"]}, "file": {"type": "string"}},
            "required": ["action"],
        },
    },
]

_VIEW_PATH = re.compile(r"VIEW:/active/\S*?/Script>script")


def _clean_console(text):
    """Raccourcit le chemin de la fenêtre Script et retire les blocs répétés."""
    if "Flexscript Error" in text:
        return docs.compact_errors(text)
    text = _VIEW_PATH.sub("script", text.replace("\r\n", "\n"))
    blocks, seen = [], set()
    for block in re.split(r"\n\s*\n", text):
        block = block.strip()
        if block and block not in seen:
            seen.add(block)
            blocks.append(block)
    return "\n".join(blocks)


def _format(result):
    lines = []
    if result.get("value") is not None:
        lines.append(result["value"])
        if len(result["value"]) > 1000 and result["value"].endswith("..."):
            lines.append("[résultat coupé par FlexSim : écrire la chaîne avec fileopen/fpt/fileclose puis lire le fichier]")
    if result.get("error"):
        lines.append("[erreur] " + result["error"])
    for name in driver.CONSOLES:
        if result.get(name):
            lines.append(f"[{name}]\n" + _clean_console(result[name]))
    return "\n".join(lines) if lines else "(aucune valeur retournée)"


def call_tool(name, args):
    if name == "flexsim_exec":
        code = args.get("code")
        if args.get("file"):
            with open(args["file"], encoding="utf-8") as f:
                code = f.read()
        if not code:
            raise ValueError("indiquer `code` ou `file`")
        if re.search(r"(?i)\.(dwg|dxf)\b", code) and re.search(r"(?i)loadthreedobject|import", code):
            raise RuntimeError("code non exécuté : charger un plan .dwg/.dxf fait fermer FlexSim (plantage constaté avec le plan du modèle 9, par script et par l'interface). Convertir le plan ou le placer à la main.")
        saved = None
        if args.get("backup", True) and features.DESTRUCTIVE.search(code):
            try:
                saved = features.backup()
            except Exception as e:
                raise RuntimeError(f"code non exécuté : sauvegarde impossible ({e}). Passer backup=false pour forcer.")
        result = driver.execute(code, float(args.get("timeout_s", 120)))
        failed = bool(result.get("error")) or result.get("value") == "Unable to build correctly"
        text = _format(result)
        if saved:
            text += f"\n[sauvegarde avant suppression] {saved}"
        return text, failed
    if name == "flexsim_check":
        return features.check(args), False
    if name == "flexsim_aide":
        return docs.search(args.get("q", ""), max(1, min(int(args.get("n", 5)), 15))), False
    if name == "flexsim_inspect":
        return features.inspect(args.get("name")), False
    if name == "flexsim_build":
        return features.build(args), False
    if name == "flexsim_processflow":
        return features.processflow(args), False
    if name == "flexsim_run":
        return features.simulate(args, float(args.get("timeout_s", 120))), False
    if name == "flexsim_capture":
        data = features.capture(args.get("width", 1280), args.get("height", 720),
                                args.get("view", "current"), args.get("focus"))
        return [{"type": "image", "data": data, "mimeType": "image/png"}], False
    if name == "flexsim_backup":
        action = args.get("action")
        if action == "save":
            return "sauvegarde : " + features.backup(), False
        if action == "list":
            return "\n".join(features.list_backups()) or "aucune sauvegarde", False
        if action == "save_as":
            return features.save_as(args.get("file")), False
        if action == "restore":
            return features.restore(args.get("file")), False
        raise ValueError("action : save, list, restore ou save_as")
    if name == "flexsim_model":
        with open(os.path.join(HERE, "summary.fs"), encoding="utf-8") as f:
            result = driver.execute(f.read())
        title = fswin._text(fswin.find_main_window())
        return title + "\n" + _format(result), bool(result.get("error"))
    raise ValueError(f"outil inconnu : {name}")


def handle(msg):
    method = msg.get("method")
    params = msg.get("params") or {}
    if method == "initialize":
        return {
            "protocolVersion": params.get("protocolVersion", "2025-06-18"),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "flexsim", "version": "0.8.0"},
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": TOOLS}
    if method == "tools/call":
        try:
            text, failed = call_tool(params.get("name"), params.get("arguments") or {})
        except Exception as e:  # l'erreur est renvoyée au modèle, pas au protocole
            traceback.print_exc(file=sys.stderr)
            text, failed = f"{type(e).__name__}: {e}", True
        content = text if isinstance(text, list) else [{"type": "text", "text": text}]
        return {"content": content, "isError": failed}
    raise LookupError(method)


def main():
    out = open(sys.stdout.fileno(), "w", encoding="utf-8", newline="\n", closefd=False)
    for raw in sys.stdin.buffer:
        line = raw.decode("utf-8").strip()
        if not line:
            continue
        msg = json.loads(line)
        if "id" not in msg:  # notification (ex. notifications/initialized)
            continue
        try:
            reply = {"jsonrpc": "2.0", "id": msg["id"], "result": handle(msg)}
        except LookupError:
            reply = {"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32601, "message": f"méthode inconnue : {msg.get('method')}"}}
        except Exception as e:
            reply = {"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32603, "message": str(e)}}
        out.write(json.dumps(reply, ensure_ascii=False) + "\n")
        out.flush()


if __name__ == "__main__":
    main()
