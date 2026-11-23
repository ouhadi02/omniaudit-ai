# Backend OmniAudit AI

Depuis la racine du dépôt, créez l'environnement et installez les dépendances.

PowerShell :

```powershell
python -m venv backend\.venv
backend\.venv\Scripts\Activate.ps1
python -m pip install -e "backend[dev]"
```

Bash :

```bash
python -m venv backend/.venv
source backend/.venv/bin/activate
python -m pip install -e "backend[dev]"
```

Dans l'environnement activé, les commandes suivantes fonctionnent dans les deux shells :

```bash
uvicorn omniaudit.api.main:app --reload
python -m pytest backend
python -m ruff check backend
python -m ruff format --check backend
```

L'API expose son état sur `http://127.0.0.1:8000/health` et sa documentation sur
`http://127.0.0.1:8000/docs`.

## Intégration continue

La CI exécute Ruff et les tests sur chaque pull request, sur chaque push vers `main`
et lors d'un lancement manuel. Avant d'ouvrir une pull request, exécutez ces trois
commandes depuis le répertoire `backend` et vérifiez qu'elles réussissent :

```bash
python -m ruff check .
python -m ruff format --check .
python -m pytest
```
