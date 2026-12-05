"""Exécute la chaîne cartographique complète d'Ihorombe (100 % code, sans QGIS)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
SRC_DIR = BASE_DIR / "src"

STEPS = [
    "01_fetch_data.py",
    "02_process_relief.py",
    "03_render_static_map.py",
    "04_export_web_and_styles.py",
    "05_export_qgis_3d.py",
]


def main() -> None:
    python_exe = sys.executable
    for script in STEPS:
        script_path = SRC_DIR / script
        print(f"\n=== Exécution : {script} ===")
        subprocess.run([python_exe, str(script_path)], check=True)
    print("\n=== Pipeline cartographique Ihorombe terminé avec succès ===")


if __name__ == "__main__":
    main()
