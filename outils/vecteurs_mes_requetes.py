"""Vecteurs de sens de mes propres requêtes (expérience de l'étape 6).

Les vecteurs fournis (fournis/vecteurs_requetes.json) ne couvrent que le jeu d'évaluation. Ce script encode d'autres
requêtes avec le même modèle que les vecteurs fournis, vérifie qu'il retrouve bien un vecteur fourni, et écrit
results/vecteurs_mes_requetes.json, que lit le notebook de l'étape 6.

    pip install sentence-transformers          # dans un environnement à part : le modèle est lourd (torch)
    python outils/vecteurs_mes_requetes.py
"""
import json
from pathlib import Path

import numpy as np

RACINE = Path(__file__).resolve().parent.parent
MODELE = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"   # celui de outils/calculer_vecteurs.py
MES_REQUETES = ["tronçonneuse", "enlever la mousse de la pelouse", "NF-508"]


def normer(v):
    return (v / np.linalg.norm(v, axis=-1, keepdims=True)).astype(np.float32)


def main():
    from sentence_transformers import SentenceTransformer
    m = SentenceTransformer(MODELE)
    fournis = json.loads((RACINE / "fournis" / "vecteurs_requetes.json").read_text(encoding="utf-8"))
    temoin = "ponceuse pour la terrasse"
    cos = float(normer(m.encode(temoin)) @ np.array(fournis[temoin], dtype=np.float32))
    assert cos > 0.999, f"le modèle ne retrouve pas le vecteur fourni (cosinus {cos:.4f})"
    print(f"✔ même modèle que les vecteurs fournis (cosinus {cos:.6f} sur « {temoin} »)")
    Q = normer(m.encode(MES_REQUETES))
    sortie = RACINE / "results" / "vecteurs_mes_requetes.json"
    sortie.write_text(json.dumps({q: v.round(6).tolist() for q, v in zip(MES_REQUETES, Q)}, ensure_ascii=False),
                      encoding="utf-8")
    print(f"✔ {len(MES_REQUETES)} vecteurs écrits dans {sortie.relative_to(RACINE)}")


if __name__ == "__main__":
    main()
