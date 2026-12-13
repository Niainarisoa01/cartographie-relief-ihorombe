#!/usr/bin/env python3
"""Vérifie le plafond de lignes de code par fichier.

Usage : check_file_limits.py [chemin] [--max N] [--warn-ratio R] [--ignore-file F]

- Compte les lignes non vides, hors bloc de licence en tête de fichier.
- Plafond : --max, sinon variable MAX_LINES, sinon 500.
- Alerte (sans échec) au-delà de R x plafond (défaut 0.8).
- Fichiers historiques tolérés : un motif glob par ligne dans .file-limits-ignore
  (à la racine du chemin analysé). Ils sont signalés mais ne font pas échouer.
- Code de sortie : 0 = conforme, 1 = dépassement, 2 = erreur d'usage.
"""
from __future__ import annotations

import argparse
import fnmatch
import os
import sys
from pathlib import Path

CODE_EXT = {
    ".py", ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".vue", ".svelte",
    ".rs", ".go", ".java", ".kt", ".kts", ".scala", ".c", ".h", ".cpp", ".hpp",
    ".cc", ".cs", ".php", ".rb", ".swift", ".dart", ".sh", ".bash", ".sql",
}
SKIP_DIRS = {
    ".git", "node_modules", "target", "dist", "build", "out", ".next", ".nuxt",
    ".turbo", ".cache", "coverage", "venv", ".venv", "env", "__pycache__",
    "vendor", ".gradle", ".idea", ".vscode", "site-packages", "gen", "generated",
}
SKIP_SUFFIXES = (".min.js", ".min.css", ".d.ts", ".lock", ".map", ".snap")
LICENSE_WORDS = ("license", "licence", "copyright", "spdx")


def strip_license_header(lines: list[str]) -> list[str]:
    """Retire un commentaire de licence placé tout en haut du fichier."""
    i = 0
    n = len(lines)
    while i < n and not lines[i].strip():
        i += 1
    if i >= n:
        return lines
    first = lines[i].lstrip()
    block: list[str] = []
    end = i
    if first.startswith("/*"):
        j = i
        while j < n:
            block.append(lines[j])
            if "*/" in lines[j]:
                break
            j += 1
        end = j + 1
    elif first.startswith(("//", "#")) and not first.startswith("#!"):
        j = i
        while j < n and lines[j].lstrip().startswith(("//", "#")):
            block.append(lines[j])
            j += 1
        end = j
    else:
        return lines
    text = "\n".join(block).lower()
    if any(w in text for w in LICENSE_WORDS):
        return lines[:i] + lines[end:]
    return lines


def count_loc(path: Path) -> int:
    try:
        raw = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return 0
    return sum(1 for ln in strip_license_header(raw) if ln.strip())


def load_ignore(root: Path, explicit: str | None) -> list[str]:
    f = Path(explicit) if explicit else root / ".file-limits-ignore"
    if not f.is_file():
        return []
    pats = []
    for ln in f.read_text(encoding="utf-8").splitlines():
        ln = ln.strip()
        if ln and not ln.startswith("#"):
            pats.append(ln)
    return pats


def iter_files(root: Path):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            p = Path(dirpath) / name
            if p.suffix.lower() in CODE_EXT and not name.endswith(SKIP_SUFFIXES):
                yield p


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("path", nargs="?", default=".")
    ap.add_argument("--max", type=int, default=None)
    ap.add_argument("--warn-ratio", type=float, default=0.8)
    ap.add_argument("--ignore-file", default=None)
    args = ap.parse_args()

    root = Path(args.path).resolve()
    if not root.is_dir():
        print(f"Erreur : {root} n'est pas un dossier", file=sys.stderr)
        return 2
    try:
        limit = args.max if args.max is not None else int(os.environ.get("MAX_LINES", "500"))
    except ValueError:
        print("Erreur : MAX_LINES doit être un entier", file=sys.stderr)
        return 2
    if limit <= 0 or not (0 < args.warn_ratio <= 1):
        print("Erreur : --max > 0 et 0 < --warn-ratio <= 1", file=sys.stderr)
        return 2

    ignore = load_ignore(root, args.ignore_file)
    over, tolerated, near = [], [], []
    total = 0
    for p in iter_files(root):
        total += 1
        rel = p.relative_to(root).as_posix()
        loc = count_loc(p)
        if loc > limit:
            if any(fnmatch.fnmatch(rel, pat) for pat in ignore):
                tolerated.append((loc, rel))
            else:
                over.append((loc, rel))
        elif loc > limit * args.warn_ratio:
            near.append((loc, rel))

    print(f"Plafond : {limit} lignes de code par fichier — {total} fichiers analysés")
    for title, items in (("DÉPASSEMENT", over), ("Toléré (historique)", tolerated), ("Proche du plafond", near)):
        if items:
            print(f"\n{title} :")
            for loc, rel in sorted(items, reverse=True):
                print(f"  {loc:>5}  {rel}")
    if over:
        print(f"\nÉCHEC : {len(over)} fichier(s) au-dessus du plafond. Extraire un module avant toute extension.")
        return 1
    print("\nOK : aucun dépassement.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
