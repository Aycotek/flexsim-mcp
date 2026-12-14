# flexsim-mcp

Pilotez FlexSim en langage naturel : ce serveur MCP permet à une IA (Claude ou toute autre application compatible MCP) d'exécuter du FlexScript dans la session FlexSim ouverte, sans capture d'écran.

Gratuit et open source (licence MIT).

## Installation

Prérequis : Windows, FlexSim 2027, Python 3.12 et une application compatible MCP, installée sur le même PC. Aucune autre dépendance.

### Avec Claude Code

1. Téléchargez ce dépôt (bouton **Code → Download ZIP**) et décompressez-le.
2. Double-cliquez sur `install.bat`.
3. Ouvrez un modèle dans FlexSim, puis une nouvelle conversation Claude Code.

Demandez par exemple : « Résume le modèle FlexSim ouvert ».

### Avec une autre application MCP

Cursor, VS Code avec Copilot, Codex CLI, Gemini CLI, etc. : ajoutez le serveur dans la configuration MCP de l'application. Le nom et le format exacts de ce fichier changent d'une application à l'autre ; la forme la plus courante est :

```json
{
  "mcpServers": {
    "flexsim": {
      "command": "python",
      "args": ["-I", "C:\\chemin\\vers\\flexsim-mcp\\server.py"]
    }
  }
}
```

Testé uniquement avec Claude Code pour l'instant.

## Outils

| Outil | Rôle |
|---|---|
| `flexsim_model` | Résumé du modèle : objets, positions, liaisons. |
| `flexsim_exec` | Exécute du FlexScript et renvoie le résultat et les erreurs. |

## À savoir

- Le code exécuté a tous les droits sur le modèle ouvert : enregistrez ou travaillez sur une copie.
- Un script long bloque l'interface de FlexSim jusqu'à sa fin.
- Le serveur déplace brièvement le curseur pour cliquer sur « Exécuter », puis le remet en place.
- `print()` n'est pas capturé : utilisez `return`.

Projet indépendant, sans lien avec Autodesk.
