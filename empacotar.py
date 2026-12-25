"""Gera em dist/ o zip do plugin do QGIS e o zip do agente (instruções e motor juntos).

Uso: python empacotar.py
Só depende da biblioteca padrão do Python.
"""
import zipfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
PLUGIN = RAIZ / "plugin" / "generalizador_dsg"
AGENTE = RAIZ / "agente" / "generalizar-cartas-dsg"
DIST = RAIZ / "dist"


def adiciona(z, pasta, destino):
    for arq in sorted(pasta.rglob("*")):
        if arq.is_file() and "__pycache__" not in arq.parts:
            z.write(arq, f"{destino}/{arq.relative_to(pasta).as_posix()}")


def main():
    DIST.mkdir(exist_ok=True)
    pacotes = {
        "generalizador_dsg.zip": [(PLUGIN, "generalizador_dsg")],
        "agente_generalizar-cartas-dsg.zip": [(AGENTE, "generalizar-cartas-dsg"),
                                              (PLUGIN, "generalizar-cartas-dsg/generalizador_dsg")],
    }
    for nome, pastas in pacotes.items():
        with zipfile.ZipFile(DIST / nome, "w", zipfile.ZIP_DEFLATED) as z:
            for pasta, destino in pastas:
                adiciona(z, pasta, destino)
        print(DIST / nome)


if __name__ == "__main__":
    main()
