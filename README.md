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
| `flexsim_aide` | Notices courtes et pièges connus (AGV, pannes, Process Flow...), à consulter avant de scripter. |
| `flexsim_inspect` | Ports, labels, variables et code d'un objet ; sans nom, types d'objets et d'articles disponibles. |
| `flexsim_exec` | Exécute du FlexScript et renvoie le résultat et les erreurs. |
| `flexsim_build` | Crée et relie des objets en un appel, puis compile leurs règles. N'écrase rien. |
| `flexsim_processflow` | Crée un Process Flow général : source de jetons, étapes à la suite, boucle éventuelle. |
| `flexsim_check` | Vérifie le modèle contre un cahier des charges chiffré (`spec=modele12`, ou `spec=all` pour rejouer tous les modèles du cours) : chaque écart est listé, un second passage signale les résultats instables. |
| `flexsim_run` | Simule et renvoie entrées, sorties, stocks moyens et max, temps de séjour, temps par état et erreurs. Réplications et scénarios. |
| `flexsim_capture` | Image de la vue 3D : vue actuelle, de dessus ou en biais, sur tout le modèle ou un objet. |
| `flexsim_backup` | Sauvegarde, liste, restaure, ou enregistre sous un nouveau fichier. |

`flexsim_build` sait aussi régler : type d'article et planning d'arrivée d'une source, quantités d'un Combiner, étapes d'un MultiProcessor, apparence, labels, déclencheurs, réseaux de déplacement, navigation A* avec obstacles, tables globales, emplois du temps et pannes.

`flexsim_processflow` sait faire : délais, code FlexScript, attente d'un événement, et tâches d'une ressource mobile (se déplacer, travailler, charger, décharger). Les étapes s'enchaînent dans l'ordre : pas de listes, de décisions ni d'embranchements. Les blocs sont empilés comme dans FlexSim ; **les flèches (source vers première étape, boucle) doivent être tirées à la souris**, car celles créées par script sont effacées au Reset. Le serveur indique lesquelles tirer.

`flexsim_build` crée aussi un réseau AGV complet (option `agv` : boucle à coins arrondis, chemins, raccords, points de contrôle, aires de contrôle, vitesses).

Limites connues (V1) : connecteurs Decide/Split du Process Flow non créables par script ; import Excel impossible sans Excel installé ; plan DWG du modèle 9 non importé.

Pas encore couvert : listes et embranchements du Process Flow, déclencheurs des cellules photoélectriques, stationnement des AGV (Process Flow du module), labels d'emplacement des racks, import Excel, import de plans DWG (un DWG abîmé peut faire fermer FlexSim : le serveur refuse de charger un .dwg/.dxf par script).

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

## Utiliser une IA locale (conforme RGPD)

Le serveur ne fait aucun appel réseau : il parle seulement à FlexSim, sur le même PC. Si le modèle de langage tourne lui aussi sur ce PC, **aucune donnée (modèle FlexSim, noms, volumes) ne quitte la machine** : c'est la voie la plus simple pour un usage conforme au RGPD. Avec un service en ligne, le texte de vos échanges et les résultats des outils partent chez le fournisseur.

```
Vous  ->  application (LM Studio, ...)  ->  modèle local (Gemma)
                    |
                    | MCP (stdio)
                    v
          server.py (ce dépôt)  ->  messages Windows  ->  FlexSim ouvert
```

- Le **modèle** comprend la demande et choisit les outils.
- L'**application** (hôte MCP) lance `server.py`, lui transmet les appels du modèle et rend les réponses au modèle.
- **`server.py`** exécute dans FlexSim et renvoie le résultat. FlexSim doit être ouvert avec un modèle.

### 1. Choisir le moteur

| Moteur | MCP | Remarque |
|---|---|---|
| [LM Studio](https://lmstudio.ai) (0.3.17 ou plus) | Intégré | Le plus simple : interface graphique et fichier `mcp.json`. |
| [Ollama](https://ollama.com) | Non, par lui-même | Il ne fait que servir le modèle. Il faut une application cliente qui parle MCP et utilise Ollama (Cline, Continue, Open WebUI, etc. : à vérifier selon la version). |

### 2. Choisir le modèle Gemma selon la mémoire vidéo (VRAM)

Gemma 4 existe en plusieurs tailles (E2B, E4B, 12B, 26B A4B, 31B). Valeurs indicatives en quantification 4 bits, hors contexte long (les guides publiés varient de 2 à 4 Go ; vérifiez la fiche du modèle) :

| VRAM de la carte | Modèle conseillé | Étiquette Ollama |
|---|---|---|
| 6 Go | Gemma 4 E4B | `gemma4:e4b` |
| 8 à 12 Go | Gemma 4 12B | `gemma4:12b` |
| 16 à 24 Go | Gemma 4 26B A4B | `gemma4:26b` |
| 24 Go et plus | Gemma 4 31B | `gemma4:31b` |

Plus le modèle est petit, plus il se trompe dans les appels d'outils : commencez par le plus grand que votre carte accepte, gardez de la marge pour le contexte, et préférez les petites demandes. Pour vérifier la mémoire : `nvidia-smi`.

### 3. Brancher le serveur

**LM Studio** : onglet *Program* > *Install* > *Edit mcp.json*, puis :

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

Enregistrez : le serveur démarre. Chargez le modèle Gemma, ouvrez FlexSim avec un modèle, puis demandez : « Résume le modèle FlexSim ouvert ».

**Ollama** : installez le modèle (`ollama pull gemma4:12b`), puis déclarez le même bloc `mcpServers` dans l'application cliente choisie.

### 4. Vérifier

1. FlexSim est ouvert avec un modèle.
2. Dans l'application, l'outil `flexsim_model` apparaît dans la liste des outils MCP.
3. Une demande de résumé du modèle renvoie la liste de vos objets.

### Précautions

- Mettez les données d'entreprise sensibles hors du modèle de test tant que vous n'avez pas validé le montage.
- Les sauvegardes automatiques sont dans `Documents\flexsim-mcp-sauvegardes` : ce sont des copies de votre modèle, à protéger comme le modèle lui-même.
- Le RGPD vise les données personnelles : un modèle FlexSim n'en contient en général pas, mais des noms d'opérateurs ou d'équipes peuvent en être.

## À savoir

- Le code exécuté a tous les droits sur le modèle ouvert : enregistrez ou travaillez sur une copie.
- Un script long bloque l'interface de FlexSim jusqu'à sa fin.
- Votre souris n'est pas déplacée : pour cliquer sur « Exécuter », le serveur glisse un instant ce bouton sous le curseur.
- Avant `flexsim_build`, une restauration ou un code qui semble supprimer des objets, le modèle est sauvegardé dans `Documents\flexsim-mcp-sauvegardes` (20 dernières gardées), sans changer le fichier ouvert. La détection des suppressions repose sur les commandes courantes : elle ne remplace pas vos propres sauvegardes.
- Une restauration remplace tout le modèle ouvert.
- `print()` n'est pas capturé : utilisez `return`.

Projet indépendant, sans lien avec Autodesk.
