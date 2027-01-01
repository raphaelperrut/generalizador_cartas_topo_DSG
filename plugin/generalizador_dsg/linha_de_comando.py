"""Uso sem abrir o QGIS (no OSGeo4W Shell / Python do QGIS):

  python linha_de_comando.py --entrada PASTA_OU_ZIPS... --saida PASTA [--escala 50000|100000]
         [--origem 25000|50000] [--regras ajustes.json] [--formato GPKG|SHP]
         [--nomes "1644-1=PALMAS; 1644-3=LAJEADO"] [--sem_zip]

Além da pasta de saída, grava ao lado dela um .zip por carta no padrão do BDGEx.

Correção dirigida de cartas já generalizadas (PASTA é a pasta de saída da generalização):

  consultar PASTA [--texto NOME] [--em X Y] [--raio_mm 10] [--classe C] [--folha F] [--retiradas]
  registrar PASTA novas.json          confere e grava no correcoes.geojson, sem mexer nas cartas
  corrigir  PASTA [--arquivo A] [--desfazer N...] [--entrada PASTA] [--simular]
  sugerir   PASTA [--hoje T] [--deveria T] ...     texto de sugestão para os problemas que se repetem

consultar, registrar e sugerir só precisam de Python; corrigir e a generalização precisam do QGIS.
"""
import argparse
import json
import os
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))


def _qgis():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from qgis.core import QgsApplication
    app = QgsApplication([], False)
    app.initQgis()
    return app


def _mostra(d):
    print(json.dumps(d, ensure_ascii=False, indent=1))


def correcao(cmd, args):
    from generalizador_dsg.nucleo import correcoes as co
    p = argparse.ArgumentParser(prog=cmd)
    p.add_argument("pasta", help="pasta de saída da generalização")
    if cmd == "consultar":
        p.add_argument("--texto")
        p.add_argument("--em", nargs=2, type=float, help="longitude latitude, ou E N em UTM")
        p.add_argument("--raio_mm", type=float, default=10)
        p.add_argument("--classe")
        p.add_argument("--folha")
        p.add_argument("--retiradas", action="store_true", help="só o que saiu na generalização")
        p.add_argument("--maximo", type=int, default=40)
    elif cmd == "registrar":
        p.add_argument("arquivo", help="JSON com a lista de correções")
    elif cmd == "corrigir":
        p.add_argument("--arquivo", help="JSON, GeoJSON, GeoPackage ou shapefile; sem ele, vale o correcoes.geojson da pasta")
        p.add_argument("--desfazer", nargs="+", type=int, default=[])
        p.add_argument("--entrada", nargs="+", help="só se as folhas de origem mudaram de lugar")
        p.add_argument("--simular", action="store_true")
    else:
        p.add_argument("--minimo", type=int, default=3, help="quantas correções iguais contam como repetição")
        for k in ("resumo", "hoje", "deveria", "valor", "efeito", "motivo"):
            p.add_argument("--" + k)
    # um valor negativo depois de --em não é opção
    p._negative_number_matcher = __import__("re").compile(r"^-\d+(\.\d+)?$")
    a = p.parse_args(args)
    try:
        if cmd == "consultar":
            r, n = co.consultar(a.pasta, a.texto, a.em, a.raio_mm, a.classe, a.folha, a.maximo, a.retiradas)
            _mostra({"encontradas": n, "mostradas": len(r), "feicoes": r})
        elif cmd == "registrar":
            r = co.junta(co.ler(a.pasta), co.ler_geojson(a.arquivo), co.geracao(a.pasta))
            for c in r:
                c.setdefault("situacao", "a aplicar")
            _mostra({"arquivo": co.grava(a.pasta, r), "correcoes": len(r),
                     "a_aplicar": [c["id"] for c in r if c["situacao"] == "a aplicar"]})
        elif cmd == "corrigir":
            app = _qgis()
            from generalizador_dsg.nucleo.dirigida import corrigir
            _mostra(corrigir(a.pasta, a.arquivo, None, a.desfazer, a.entrada, a.simular,
                             aviso=lambda t: print(t, file=sys.stderr, flush=True)))
            app.exitQgis()
        else:
            _mostra(co.sugerir(a.pasta, {k: getattr(a, k) for k in ("resumo", "hoje", "deveria", "valor", "efeito", "motivo")}, a.minimo))
    except co.ErroDeCorrecao as e:
        print(f"ERRO: {e}", file=sys.stderr)
        sys.stderr.flush()
        os._exit(1)


def main():
    if len(sys.argv) > 1 and sys.argv[1] in ("consultar", "registrar", "corrigir", "sugerir"):
        return correcao(sys.argv[1], sys.argv[2:])
    p = argparse.ArgumentParser(description="Generalizador cartográfico DSG")
    p.add_argument("--entrada", nargs="+", required=True, help="pastas, .shp, .gpkg ou .zip das folhas de origem")
    p.add_argument("--saida", required=True)
    p.add_argument("--escala", type=int, default=50000, choices=(50000, 100000))
    p.add_argument("--origem", type=int, default=25000, choices=(25000, 50000))
    p.add_argument("--regras", help="JSON só com as chaves que mudam em relação a regras_padrao.json")
    p.add_argument("--formato", default="GPKG", choices=("GPKG", "SHP"))
    p.add_argument("--nomes", default="", help='nome das cartas para o zip, como "1644-1=PALMAS; 1644-3=LAJEADO"; sem ele vale o MI')
    p.add_argument("--sem_zip", action="store_true", help="não grava os .zip no padrão do BDGEx ao lado da pasta de saída")
    a = p.parse_args()
    app = _qgis()
    from generalizador_dsg.nucleo.motor import generalizar
    try:
        r = generalizar(a.entrada, a.saida, a.escala, a.origem, a.regras, formato=a.formato, zips=not a.sem_zip, nomes=a.nomes,
                        aviso=lambda t: print(t, flush=True))
    except ValueError as e:         # pedido que não dá para atender; a mensagem é para a pessoa
        print(f"ERRO: {e}", file=sys.stderr, flush=True)
        os._exit(1)
    print(json.dumps({"totais": r["totais"], "tempo_total_s": r["tempo_total_s"], "alertas": r["alertas"],
                      "zips": [os.path.join(os.path.dirname(os.path.abspath(a.saida)), z) for z in r["zips"].values()],
                      "relatorio": os.path.join(a.saida, "relatorio.md")}, ensure_ascii=False, indent=1))
    app.exitQgis()


if __name__ == "__main__":
    main()
