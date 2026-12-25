"""Uso sem abrir o QGIS (no OSGeo4W Shell / Python do QGIS):

  python linha_de_comando.py --entrada PASTA_OU_ZIPS... --saida PASTA [--escala 50000|100000]
         [--origem 25000|50000] [--regras ajustes.json] [--formato GPKG|SHP]
"""
import argparse
import json
import os
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))


def main():
    p = argparse.ArgumentParser(description="Generalizador cartográfico DSG")
    p.add_argument("--entrada", nargs="+", required=True, help="pastas, .shp, .gpkg ou .zip das folhas de origem")
    p.add_argument("--saida", required=True)
    p.add_argument("--escala", type=int, default=50000, choices=(50000, 100000))
    p.add_argument("--origem", type=int, default=25000, choices=(25000, 50000))
    p.add_argument("--regras", help="JSON só com as chaves que mudam em relação a regras_padrao.json")
    p.add_argument("--formato", default="GPKG", choices=("GPKG", "SHP"))
    a = p.parse_args()
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from qgis.core import QgsApplication
    app = QgsApplication([], False)
    app.initQgis()
    from generalizador_dsg.nucleo.motor import generalizar
    r = generalizar(a.entrada, a.saida, a.escala, a.origem, a.regras, formato=a.formato,
                    aviso=lambda t: print(t, flush=True))
    print(json.dumps({"totais": r["totais"], "tempo_total_s": r["tempo_total_s"], "alertas": r["alertas"],
                      "relatorio": os.path.join(a.saida, "relatorio.md")}, ensure_ascii=False, indent=1))
    app.exitQgis()


if __name__ == "__main__":
    main()
