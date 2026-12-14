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
| `flexsim_inspect` | Ports, labels, variables et code d'un objet ; sans nom, types d'objets et d'articles disponibles. |
| `flexsim_exec` | Exécute du FlexScript et renvoie le résultat et les erreurs. |
| `flexsim_build` | Crée et relie des objets en un appel, puis compile leurs règles. N'écrase rien. |
| `flexsim_processflow` | Crée un Process Flow général : source de jetons, étapes à la suite, boucle éventuelle. |
| `flexsim_run` | Simule et renvoie entrées, sorties, stocks moyens et max, temps de séjour, temps par état et erreurs. Réplications et scénarios. |
| `flexsim_capture` | Image de la vue 3D : vue actuelle, de dessus ou en biais, sur tout le modèle ou un objet. |
| `flexsim_backup` | Sauvegarde, liste, restaure, ou enregistre sous un nouveau fichier. |

`flexsim_build` sait aussi régler : type d'article et planning d'arrivée d'une source, quantités d'un Combiner, étapes d'un MultiProcessor, apparence, labels, déclencheurs, réseaux de déplacement, navigation A* avec obstacles, tables globales, emplois du temps et pannes.

`flexsim_processflow` sait faire : délais, code FlexScript, attente d'un événement, et tâches d'une ressource mobile (se déplacer, travailler, charger, décharger). Les étapes s'enchaînent dans l'ordre : pas de listes, de décisions ni d'embranchements.

Pas encore couvert : listes et embranchements du Process Flow, chemins AGV, points de décision et cellules photoélectriques, labels d'emplacement des racks, arrière-plan, import Excel.

Exemple pour `flexsim_build` :

```json
{
  "objects": [
    {"name": "Arrivee", "type": "Source", "x": 0, "y": 0},
    {"name": "Stock", "type": "Queue", "x": 5, "y": 0},
    {"name": "Sortie", "type": "Sink", "x": 12, "y": 0},
    {"name": "AGV", "type": "TaskExecuter", "x": 5, "y": -3}
  ],
  "flows": [["Arrivee", "Stock", "Sortie"]],
  "transports": [["Stock", "AGV"]]
}
```

## À savoir

- Le code exécuté a tous les droits sur le modèle ouvert : enregistrez ou travaillez sur une copie.
- Un script long bloque l'interface de FlexSim jusqu'à sa fin.
- Votre souris n'est pas déplacée : pour cliquer sur « Exécuter », le serveur glisse un instant ce bouton sous le curseur.
- Avant `flexsim_build`, une restauration ou un code qui semble supprimer des objets, le modèle est sauvegardé dans `Documents\flexsim-mcp-sauvegardes` (20 dernières gardées), sans changer le fichier ouvert. La détection des suppressions repose sur les commandes courantes : elle ne remplace pas vos propres sauvegardes.
- Une restauration remplace tout le modèle ouvert.
- `print()` n'est pas capturé : utilisez `return`.

Projet indépendant, sans lien avec Autodesk.
