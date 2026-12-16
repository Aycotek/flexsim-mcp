"""Vérifie sans FlexSim que chaque cahier des charges (specs/*.json) est bien formé."""
import json, os, glob
d = os.path.join(os.path.dirname(__file__), "specs")
for p in sorted(glob.glob(os.path.join(d, "*.json"))):
    data = json.load(open(p, encoding="utf-8"))
    assert data.get("checks"), p
    for c in data["checks"]:
        assert c.get("name") and c.get("code"), (p, c)
        assert any(k in c for k in ("expect", "min", "max")), (p, c["name"])
    print("OK", os.path.basename(p), len(data["checks"]), "contrôles")
