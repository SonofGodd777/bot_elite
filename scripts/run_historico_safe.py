import sys
import os

# To fix the stdout encoding
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import subprocess

def run_and_save():
    print("Corriendo scanner_historico_tiburon.py y guardando en utf-8...")
    with open("scripts/historico_corregido.txt", "w", encoding="utf-8") as outfile:
        result = subprocess.run([sys.executable, "scripts/scanner_historico_tiburon.py"], stdout=outfile, stderr=subprocess.STDOUT, text=True, encoding="utf-8")
    print(f"Finalizado con codigo {result.returncode}")

if __name__ == "__main__":
    run_and_save()
