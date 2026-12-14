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
import driver  # noqa: E402
import features  # noqa: E402
import fswin  # noqa: E402

TOOLS = [
    {
        "name": "flexsim_exec",
        "description": (
            "Exécute du FlexScript dans la session FlexSim ouverte (fenêtre Script) et renvoie la valeur "
            "retournée par `return`, plus les nouvelles lignes des consoles (erreurs de compilation, exceptions). "
            "Pour lire beaucoup de données, construire une chaîne et la retourner. "
            "Contrôle de la simulation : resetmodel(); go(); stop(); Model.time. "
            "Si le code supprime ou recharge des objets, le modèle est d'abord sauvegardé automatiquement."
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
        "name": "flexsim_model",
        "description": (
            "Résumé compact du modèle ouvert : fichier, temps simulé, et une ligne par objet "
            "(nom [classe] @x,y -> sorties ~ liaisons centrales)."
        ),
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "flexsim_build",
        "description": (
            "Crée des objets, les relie et affecte les transports en un appel, puis compile leurs règles "
            "(obligatoire pour qu'ils fonctionnent). Refuse d'écraser un objet existant ; sauvegarde avant. "
            "Types : Source, Queue, Processor, Sink, Combiner, Operator, Transporter, TaskExecuter, Robot, Elevator, "
            "ASRSvehicle, Crane, Dispatcher, Rack, FloorStorage, StraightConveyor, VisualTool."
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
                    "hide_name": {"type": "boolean"}}, "required": ["name", "type"]}},
                "flows": {"type": "array", "items": {"type": "array", "items": {"type": "string"}}, "description": "Chaînes de flux, ex. [[\"A\",\"B\",\"C\"]]"},
                "centers": {"type": "array", "items": {"type": "array", "items": {"type": "string"}}, "description": "Liaisons centrales [a, b] (opérateur de process, dispatcher)."},
                "transports": {"type": "array", "items": {"type": "array", "items": {"type": "string"}}, "description": "[expéditeur, ressource mobile] ; l'expéditeur peut être un convoyeur."},
                "reset": {"type": "boolean", "description": "Réinitialiser ensuite (défaut true)."},
            },
        },
    },
    {
        "name": "flexsim_run",
        "description": (
            "Simule jusqu'à un temps donné à vitesse maximale, puis renvoie entrées, sorties, contenu et occupation "
            "de chaque objet, plus les erreurs survenues. Remet ensuite la vitesse et l'arrêt d'origine."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "until": {"type": "number", "description": "Temps simulé à atteindre, en secondes."},
                "reset": {"type": "boolean", "description": "Repartir de zéro (défaut true)."},
                "prefix": {"type": "string", "description": "Ne détailler que les objets dont le nom commence ainsi."},
                "timeout_s": {"type": "number", "description": "Délai réel maximal (défaut 120)."},
            },
            "required": ["until"],
        },
    },
    {
        "name": "flexsim_capture",
        "description": "Image de la vue 3D active de FlexSim (sans capture d'écran de l'ordinateur).",
        "inputSchema": {"type": "object", "properties": {"width": {"type": "integer"}, "height": {"type": "integer"}}},
    },
    {
        "name": "flexsim_backup",
        "description": (
            "Sauvegardes du modèle, sans changer le fichier ouvert : save, list, ou restore "
            "(remplace le modèle ouvert ; la dernière sauvegarde si `file` est absent)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"action": {"type": "string", "enum": ["save", "list", "restore"]}, "file": {"type": "string"}},
            "required": ["action"],
        },
    },
]

_VIEW_PATH = re.compile(r"VIEW:/active/\S*?/Script>script")


def _clean_console(text):
    """Raccourcit le chemin de la fenêtre Script et retire les blocs répétés."""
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
    if name == "flexsim_build":
        return features.build(args), False
    if name == "flexsim_run":
        return features.simulate(args, float(args.get("timeout_s", 120))), False
    if name == "flexsim_capture":
        data = features.capture(args.get("width", 1280), args.get("height", 720))
        return [{"type": "image", "data": data, "mimeType": "image/png"}], False
    if name == "flexsim_backup":
        action = args.get("action")
        if action == "save":
            return "sauvegarde : " + features.backup(), False
        if action == "list":
            return "\n".join(features.list_backups()) or "aucune sauvegarde", False
        if action == "restore":
            return features.restore(args.get("file")), False
        raise ValueError("action : save, list ou restore")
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
            "serverInfo": {"name": "flexsim", "version": "0.2.0"},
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
