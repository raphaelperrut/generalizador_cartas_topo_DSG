"""Correções apontadas pela pessoa, no espaço do motor: que feição cada uma alcança em cada etapa."""
from collections import defaultdict

from qgis.core import QgsGeometry, QgsPointXY, QgsSpatialIndex

from . import correcoes as co
from .base import M, comprimento, geom


def ponto_de(f):
    """Ponto representativo, em metros, sobre a feição."""
    if f.tipo == "P":
        return QgsGeometry.fromPointXY(QgsPointXY(f.c[0] / M, f.c[1] / M))
    g = geom(f)
    return g.interpolate(comprimento(f.c) / 2) if f.tipo == "L" else g.pointOnSurface()


class Apontadas:
    def __init__(self, lista, proj, bloco, origem, destino):
        self.tol = 0.5 * destino / 1000          # o ponto pode ter sido marcado na carta já simplificada
        self.poracao, self.feito = defaultdict(list), defaultdict(list)
        for c in lista or ():
            if not co.ativa(c):
                continue
            g, pts, area = c.get("geometria"), [], None
            if g is None:
                x0, y0, x1, y1 = co.caixa_da_folha(c["folha"], bloco, (origem, destino))
                g = {"type": "Polygon", "coordinates": [[(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]]}
            xy = lambda p: QgsPointXY(*(v / M for v in proj.ida(p[0], p[1])))
            if g["type"] == "MultiPoint":
                pts = [QgsGeometry.fromPointXY(xy(p)) for p in g["coordinates"]]
            else:
                area = QgsGeometry.unaryUnion([QgsGeometry.fromPolygonXY([[xy(p) for p in a] for a in pol])
                                               for pol in ([g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"])])
            self.poracao[c["acao"]].append({"id": c["id"], "classes": [k for k in c.get("classe", "").split(",") if k],
                                            "pts": pts, "area": area, "par": c.get("parametro"), "valor": c.get("valor")})

    def nota(self, cid, texto):
        if texto not in self.feito[cid]:
            self.feito[cid].append(texto)

    def acha(self, acao, fs, usadas=()):
        """{id(feição): correção} das feições alcançadas. Ponto pega a mais próxima da classe; polígono, todas as de dentro."""
        r = {}
        for c in self.poracao.get(acao, ()):
            if c["id"] in usadas:
                continue
            for f in self.alcanca(c, fs):
                r[id(f)] = c
        return r

    def alcanca(self, c, fs):
        cand = [f for f in fs if f.camada in c["classes"]]
        if not cand:
            return []
        if c["area"] is not None:
            bb = c["area"].boundingBox()
            return [f for f in cand if geom(f).boundingBox().intersects(bb) and c["area"].contains(ponto_de(f))]
        if len(cand) > 50:
            idx, gs = QgsSpatialIndex(), [geom(f) for f in cand]
            for i, g in enumerate(gs):
                idx.addFeature(i, g.boundingBox())
        else:
            idx, gs = None, [geom(f) for f in cand]
        r = {}
        for p in c["pts"]:
            ids = idx.intersects(p.boundingBox().buffered(self.tol)) if idx else range(len(gs))
            ds = [(gs[i].distance(p), i) for i in ids]
            if ds and min(ds)[0] <= self.tol:
                r[min(ds)[1]] = 1
        return [cand[i] for i in r]

    def regra(self, par, f=None, padrao=None, ponto=None, camada=None):
        """Valor da regra no lugar da feição; fora das áreas apontadas, o padrão."""
        cs = [c for c in self.poracao.get("regra", ()) if c["par"] == par]
        if not cs:
            return padrao
        camada = f.camada if f is not None else camada
        p = None
        for c in reversed(cs):
            if c["classes"] and camada not in c["classes"]:
                continue
            if p is None:
                p = ponto_de(f) if f is not None else QgsGeometry.fromPointXY(QgsPointXY(ponto[0] / M, ponto[1] / M))
            if c["area"].contains(p):
                self.nota(c["id"], "regra local usada")
                return c["valor"]
        return padrao

    def tem_regra(self, par):
        return any(c["par"] == par for c in self.poracao.get("regra", ()))
