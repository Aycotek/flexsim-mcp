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
import fswin  # noqa: E402

TOOLS = [
    {
        "name": "flexsim_exec",
        "description": (
            "Exécute du FlexScript dans la session FlexSim ouverte (fenêtre Script) et renvoie la valeur "
            "retournée par `return`, plus les nouvelles lignes des consoles (erreurs de compilation, exceptions). "
            "Pour lire beaucoup de données, construire une chaîne et la retourner. "
            "Contrôle de la simulation : resetmodel(); go(); stop(); Model.time."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "code": {"type": "string", "description": "Code FlexScript à exécuter."},
                "file": {"type": "string", "description": "Chemin d'un fichier .fs à exécuter à la place de `code`."},
                "timeout_s": {"type": "number", "description": "Délai maximal en secondes (défaut 120)."},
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
        result = driver.execute(code, float(args.get("timeout_s", 120)))
        failed = bool(result.get("error")) or result.get("value") == "Unable to build correctly"
        return _format(result), failed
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
            "serverInfo": {"name": "flexsim", "version": "0.1.0"},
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
        return {"content": [{"type": "text", "text": text}], "isError": failed}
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
