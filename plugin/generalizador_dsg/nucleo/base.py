"""Estruturas básicas: feição em coordenadas inteiras (milímetros) e projeção local.

Todo o cálculo é feito em milímetros inteiros numa projeção equirretangular local.
Nela paralelos e meridianos são retas, então as molduras das folhas continuam
retângulos, e vértices iguais em folhas vizinhas continuam exatamente iguais.
O erro de escala num bloco de 1:250.000 fica abaixo de 1%, e de 0,1% num de 1:50.000.
"""
import math

from qgis.core import QgsGeometry, QgsPointXY, QgsWkbTypes

M = 1000  # milímetros por metro


class Feicao:
    __slots__ = ("camada", "atr", "tipo", "c", "origem", "marca")

    def __init__(self, camada, atr, tipo, c, origem=()):
        self.camada = camada      # nome normalizado (minúsculo)
        self.atr = atr            # dict campo -> valor
        self.tipo = tipo          # 'P', 'L' ou 'A'
        self.c = c                # P: (x,y); L: [(x,y)..]; A: [[anel externo], [furo]..]
        self.origem = tuple(origem)
        self.marca = None

    def copia(self, c=None, camada=None, atr=None, tipo=None):
        f = Feicao(camada or self.camada, dict(self.atr if atr is None else atr),
                   tipo or self.tipo, self.c if c is None else c, self.origem)
        f.marca = self.marca
        return f


class ProjecaoLocal:
    """Graus (SIRGAS 2000) <-> milímetros inteiros."""

    A = 6378137.0
    F = 1 / 298.257222101

    def __init__(self, xmin, ymin, xmax, ymax):
        self.lon0, self.lat0 = xmin, ymin
        fi = math.radians((ymin + ymax) / 2)
        e2 = self.F * (2 - self.F)
        w = math.sqrt(1 - e2 * math.sin(fi) ** 2)
        self.kx = math.radians(1) * self.A / w * math.cos(fi) * M
        self.ky = math.radians(1) * self.A * (1 - e2) / w ** 3 * M
        self._exato_x, self._exato_y = {}, {}

    def fixar_molduras(self, lons, lats):
        """Coordenadas de moldura voltam para graus sem erro de arredondamento."""
        for v in lons:
            self._exato_x[round((v - self.lon0) * self.kx)] = v
        for v in lats:
            self._exato_y[round((v - self.lat0) * self.ky)] = v

    def ida(self, lon, lat):
        return round((lon - self.lon0) * self.kx), round((lat - self.lat0) * self.ky)

    def volta(self, p):
        x, y = p
        lon = self._exato_x.get(x)
        lat = self._exato_y.get(y)
        return (self.lon0 + x / self.kx if lon is None else lon,
                self.lat0 + y / self.ky if lat is None else lat)


def sem_repetidos(pts):
    r = []
    for p in pts:
        if not r or r[-1] != p:
            r.append(p)
    return r


def limpa_anel(a):
    """Tira repetidos e espinhos (ida e volta pela mesma aresta) de um anel fechado."""
    p = sem_repetidos(a)
    if len(p) > 1 and p[0] == p[-1]:
        p = p[:-1]
    r = []
    for v in p:
        r.append(v)
        while len(r) >= 2 and r[-1] == r[-2] or len(r) >= 3 and r[-1] == r[-3]:
            del r[-1 if r[-1] == r[-2] else -2:]
    while len(r) >= 3 and (r[0] == r[-1] or r[1] == r[-1] or r[0] == r[-2]):
        if r[0] == r[-1]:
            r.pop()
        elif r[1] == r[-1]:
            r.pop(0)
        else:
            r.pop()
    return r + r[:1]


def comprimento(pts):
    """Em metros."""
    s = 0.0
    for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
        s += math.hypot(x2 - x1, y2 - y1)
    return s / M


def area2(anel):
    """Dobro da área com sinal, em mm² inteiros (positivo = anti-horário)."""
    s = 0
    for (x1, y1), (x2, y2) in zip(anel, anel[1:]):
        s += x1 * y2 - x2 * y1
    return s


def area_poligono(aneis):
    """Em m²."""
    a = abs(area2(aneis[0])) - sum(abs(area2(h)) for h in aneis[1:])
    return a / 2 / M / M


def _xy(pts):
    return [QgsPointXY(x / M, y / M) for x, y in pts]


def geom(f):
    return geom_de(f.tipo, f.c)


def geom_de(tipo, c):
    """QgsGeometry em metros na projeção local."""
    if tipo == "P":
        return QgsGeometry.fromPointXY(QgsPointXY(c[0] / M, c[1] / M))
    if tipo == "L":
        return QgsGeometry.fromPolylineXY(_xy(c))
    return QgsGeometry.fromPolygonXY([_xy(a) for a in c])


def _mm(p):
    return round(p.x() * M), round(p.y() * M)


def partes(g, tipo, area_min=0.0):
    """Decompõe uma QgsGeometry (metros) em coordenadas inteiras, uma por parte."""
    r = []
    if g is None or g.isNull() or g.isEmpty():
        return r
    for q in g.asGeometryCollection() if g.isMultipart() else [g]:
        t = QgsWkbTypes.geometryType(q.wkbType())
        t = int(t.value) if hasattr(t, "value") else int(t)
        if tipo == "A" and t == 2:
            for pol in (q.asMultiPolygon() if q.isMultipart() else [q.asPolygon()]):
                aneis = [limpa_anel([_mm(p) for p in a]) for a in pol]
                aneis = [a for i, a in enumerate(aneis) if len(a) >= 4 and area2(a) != 0 or i == 0]
                if aneis and len(aneis[0]) >= 4 and area_poligono(aneis) > area_min:
                    r.append(aneis)
        elif tipo == "L" and t == 1:
            for lin in (q.asMultiPolyline() if q.isMultipart() else [q.asPolyline()]):
                a = sem_repetidos([_mm(p) for p in lin])
                if len(a) >= 2:
                    r.append(a)
        elif tipo == "P" and t == 0:
            for p in (q.asMultiPoint() if q.isMultipart() else [q.asPoint()]):
                r.append(_mm(p))
    return r


def bbox(f):
    pts = [f.c] if f.tipo == "P" else f.c if f.tipo == "L" else f.c[0]
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def vazio(v):
    """Verdadeiro para nulo do Python, QVariant nulo ou texto em branco."""
    if v is None:
        return True
    if hasattr(v, "isNull") and v.isNull():
        return True
    return str(v).strip() in ("", "NULL")


def valor(f, campos):
    """Primeiro campo existente (sem diferenciar maiúsculas) entre os nomes dados."""
    if isinstance(campos, str):
        campos = [campos]
    baixo = {k.lower(): k for k in f.atr}
    for c in campos:
        k = baixo.get(c.lower())
        if k is not None:
            v = f.atr[k]
            return None if vazio(v) else v
    return None


def casa(f, cond):
    """Condição das regras: {"campo": valor | [valores] | "*" (preenchido)}; todas valem juntas."""
    for campo, alvo in (cond or {}).items():
        v = valor(f, campo.split("|"))
        if alvo == "*":
            if v is None:
                return False
            continue
        alvo = alvo if isinstance(alvo, list) else [alvo]
        if v is None or (v not in alvo and str(v) not in [str(a) for a in alvo]):
            return False
    return True


def chave_atributos(f, ignorar):
    return tuple(sorted((k, None if vazio(v) else str(v)) for k, v in f.atr.items()
                        if k.lower() not in ignorar))


class Grade:
    """Índice espacial simples para pontos (coordenadas em mm)."""

    def __init__(self, passo):
        self.p = max(1, int(passo))
        self.d = {}

    def poe(self, pt, v):
        self.d.setdefault((pt[0] // self.p, pt[1] // self.p), []).append((pt, v))

    def perto(self, pt, r):
        """Pares (distância², valor) a até r mm."""
        n = int(r // self.p) + 1
        cx, cy = pt[0] // self.p, pt[1] // self.p
        r2 = r * r
        for i in range(cx - n, cx + n + 1):
            for j in range(cy - n, cy + n + 1):
                for q, v in self.d.get((i, j), ()):
                    d = (q[0] - pt[0]) ** 2 + (q[1] - pt[1]) ** 2
                    if d <= r2:
                        yield d, v
