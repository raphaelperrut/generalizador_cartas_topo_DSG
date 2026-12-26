"""Arquivo de correções e consulta das cartas já generalizadas.

Só biblioteca padrão: o agente consulta, escreve e confere as correções mesmo em máquina sem QGIS. Quem aplica é o
motor (dirigida.py), no plugin ou na linha de comando.
"""
import json
import math
import os
import re
import sqlite3
import statistics
import struct
import unicodedata

from . import folhas

ARQUIVO = "correcoes.geojson"
GERACAO = "geracao.json"
RETIRADAS = "retiradas.gpkg"
CAMPOS = ("id", "acao", "classe", "folha", "parametro", "valor", "pedido", "ativa", "situacao", "resultado")
ACOES = {
    "unir": "junta polígonos vizinhos da mesma classe: um ponto dentro de cada um",
    "separar": "impede que o polígono de origem sob o ponto seja unido aos vizinhos ou absorvido",
    "manter": "traz de volta uma feição que saiu: ponto sobre ela, ou um polígono com todas as da classe",
    "retirar": "tira uma feição que ficou: ponto sobre ela, ou um polígono com todas as da classe; "
               "mancha de vegetação ou água é absorvida pelo vizinho (em valor, a classe que deve receber)",
    "regra": "muda o valor de uma regra só dentro de um polígono ou de uma folha",
}
# parâmetros que o motor sabe aplicar em só uma parte da carta
PARAMETROS = {
    "edificacoes.distancia_generica_mm": "distância mínima entre edificações sem nome",
    "edificacoes.distancia_demais_mm": "distância mínima entre as demais edificações",
    "pontos.distancia_mm": "distância mínima entre outros símbolos de ponto",
    "viario.ponta_min_mm": "comprimento mínimo de rua sem saída",
    "viario.quadra_area_min_mm2": "área mínima de quadra",
    "viario.quadra_largura_min_mm": "largura mínima de quadra",
    "gerais.simplificacao_mm": "tolerância da simplificação das linhas",
    "minimos.area_min_mm2": "área mínima de polígono (diga a classe)",
    "minimos.comp_min_mm": "comprimento mínimo de linha (diga a classe)",
}


class ErroDeCorrecao(ValueError):
    """Pedido que não dá para atender; a mensagem vai para a pessoa."""


# ---------------------------------------------------------------- coordenadas
def utm_para_graus(e, n, meridiano, sul=True):
    """SIRGAS 2000 / UTM para longitude e latitude."""
    a, f = 6378137.0, 1 / 298.257222101
    e2 = f * (2 - f)
    ep = e2 / (1 - e2)
    m = (n - (1e7 if sul else 0)) / .9996
    mu = m / (a * (1 - e2 / 4 - 3 * e2 ** 2 / 64 - 5 * e2 ** 3 / 256))
    r = (1 - math.sqrt(1 - e2)) / (1 + math.sqrt(1 - e2))
    fi = (mu + (3 * r / 2 - 27 * r ** 3 / 32) * math.sin(2 * mu) + (21 * r ** 2 / 16 - 55 * r ** 4 / 32) * math.sin(4 * mu)
          + 151 * r ** 3 / 96 * math.sin(6 * mu))
    s, c, t = math.sin(fi), math.cos(fi), math.tan(fi) ** 2
    cc = ep * c * c
    nn = a / math.sqrt(1 - e2 * s * s)
    rr = a * (1 - e2) / (1 - e2 * s * s) ** 1.5
    d = (e - 5e5) / (nn * .9996)
    lat = fi - nn * math.tan(fi) / rr * (d ** 2 / 2 - (5 + 3 * t + 10 * cc - 4 * cc ** 2 - 9 * ep) * d ** 4 / 24
                                         + (61 + 90 * t + 298 * cc + 45 * t * t) * d ** 6 / 720)
    lon = (d - (1 + 2 * t + cc) * d ** 3 / 6 + (5 - 2 * cc + 28 * t) * d ** 5 / 120) / c
    return meridiano + math.degrees(lon), math.degrees(lat)


def lugar(p, bloco):
    """[longitude, latitude] em graus ou [E, N] em UTM, para graus; confere se cai no bloco."""
    x, y = float(p[0]), float(p[1])
    cx, cy = (bloco[0] + bloco[2]) / 2, (bloco[1] + bloco[3]) / 2
    if abs(x) > 180 or abs(y) > 90:
        x, y = utm_para_graus(x, y, math.floor(cx / 6) * 6 + 3, cy < 0)
    if not (bloco[0] - .001 <= x <= bloco[2] + .001 and bloco[1] - .001 <= y <= bloco[3] + .001):
        raise ErroDeCorrecao(f"o lugar {list(p)} está fora das cartas geradas; use [longitude, latitude] ou [E, N]")
    return [round(x, 8), round(y, 8)]


def _todas(coords, fn):
    return fn(coords) if isinstance(coords[0], (int, float)) else [_todas(c, fn) for c in coords]


def caixa_da_folha(nome, bloco, escalas):
    """Retângulo da folha (MI ou INOM) nas escalas dadas."""
    alvo = re.sub(r"^MI[ _]*|_\d+k$", "", str(nome).strip().upper())
    for esc in escalas:
        dx, dy = folhas.TAMANHO[esc]
        for c in folhas.celulas(*bloco, esc):
            if alvo in {str(n).upper() for n in folhas.nomes((c[0] + c[2]) / 2, (c[1] + c[3]) / 2, esc) if n}:
                return c
    raise ErroDeCorrecao(f"a folha {nome} não faz parte das cartas geradas")


# ---------------------------------------------------------------- arquivo de correções
def geracao(pasta):
    arq = os.path.join(pasta, GERACAO)
    if not os.path.exists(arq):
        raise ErroDeCorrecao(f"não achei {GERACAO} em {pasta}. A correção dirigida vale para cartas generalizadas a partir da "
                             "versão 0.7.0; generalize de novo uma vez")
    with open(arq, encoding="utf-8") as fp:
        return json.load(fp)


def ler(pasta):
    arq = os.path.join(pasta, ARQUIVO)
    if not os.path.exists(arq):
        return []
    return ler_geojson(arq)


def ler_geojson(arq):
    with open(arq, encoding="utf-8-sig") as fp:
        d = json.load(fp)
    return de_geojson(d) if isinstance(d, dict) and d.get("type") == "FeatureCollection" else \
        (d.get("correcoes", []) if isinstance(d, dict) else d)


def de_geojson(d):
    r = []
    for f in d.get("features", []):
        r.append({**{k: v for k, v in (f.get("properties") or {}).items() if v not in (None, "")}, "geometria": f.get("geometry")})
    return r


def grava(pasta, correcoes, nome=ARQUIVO):
    d = {"type": "FeatureCollection", "name": "correcoes",
         "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::4674"}},
         "features": [{"type": "Feature", "properties": {k: c.get(k) for k in CAMPOS}, "geometry": c.get("geometria")}
                      for c in correcoes]}
    arq = os.path.join(pasta, nome)
    with open(arq + ".novo", "w", encoding="utf-8") as fp:
        json.dump(d, fp, ensure_ascii=False, indent=1)
    os.replace(arq + ".novo", arq)
    return arq


def ativa(c):
    return str(c.get("ativa", "sim")).strip().lower() not in ("nao", "não", "n", "false", "0")


def marca(c):
    """O que define a correção; texto do pedido e resultado não contam."""
    return json.dumps([c.get(k) for k in ("acao", "classe", "folha", "parametro", "valor", "geometria")], sort_keys=True)


def normaliza(c, ger):
    """Confere uma correção e a deixa na forma gravada. Aceita as chaves curtas pontos, area e em."""
    bloco, escalas = ger["bloco"], (ger["origem"], ger["destino"])
    if not isinstance(c, dict):
        raise ErroDeCorrecao("cada correção é um objeto com acao, classe e lugar")
    r = {k: c[k] for k in CAMPOS if c.get(k) not in (None, "")}
    acao = str(r.get("acao", "")).strip().lower()
    if acao not in ACOES:
        raise ErroDeCorrecao(f"ação \"{acao}\" desconhecida; use uma destas: {', '.join(ACOES)}")
    r["acao"], r["ativa"] = acao, "sim" if ativa(c) else "nao"
    g = c.get("geometria")
    if not g and (c.get("pontos") or c.get("em")):
        p = c.get("pontos") or [c["em"]]
        g = {"type": "MultiPoint", "coordinates": p}
    if not g and c.get("area"):
        a = [list(p) for p in c["area"]]
        if len(a) == 2:      # dois cantos
            (x0, y0), (x1, y1) = a
            a = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]
        g = {"type": "Polygon", "coordinates": [a if a[0] == a[-1] else a + a[:1]]}
    if g:
        t, co = g["type"], g["coordinates"]
        if t == "Point":
            t, co = "MultiPoint", [co]
        elif t == "LineString":        # traço que passa pelas feições: valem os vértices
            t, co = "MultiPoint", co
        elif t == "MultiLineString":
            t, co = "MultiPoint", [p for li in co for p in li]
        elif t not in ("MultiPoint", "Polygon", "MultiPolygon"):
            raise ErroDeCorrecao(f"geometria {t} não serve; use ponto, linha ou polígono")
        g = {"type": t, "coordinates": _todas(co, lambda p: lugar(p, bloco))}
    elif r.get("folha"):
        caixa_da_folha(r["folha"], bloco, escalas)
    else:
        raise ErroDeCorrecao("falta o lugar: pontos, area ou folha")
    r["geometria"] = g
    cls = [re.sub(r"^edgv_", "", k.strip().lower()) for k in str(r.get("classe", "")).split(",") if k.strip()]
    conhecidas = set(ger["classes"])
    for k in cls:
        if k not in conhecidas:
            raise ErroDeCorrecao(f"a classe {k} não existe nestas cartas")
    if cls:
        r["classe"] = ",".join(cls)
    pontual = bool(g) and g["type"] == "MultiPoint"
    if acao == "regra":
        p = r.get("parametro")
        if p not in PARAMETROS:
            raise ErroDeCorrecao(f"a regra {p} não pode mudar em só uma parte da carta; as que podem: {', '.join(PARAMETROS)}. "
                                 "As outras mudam para a carta toda, no arquivo de ajustes")
        if pontual:
            raise ErroDeCorrecao("para mudar uma regra, desenhe a área ou diga a folha")
        if p.startswith("minimos.") and not cls:
            raise ErroDeCorrecao("para mudar um mínimo, diga a classe")
        try:
            r["valor"] = float(str(r["valor"]).replace(",", "."))
        except (KeyError, ValueError):
            raise ErroDeCorrecao("diga o valor da regra, em número") from None
        if not 0 <= r["valor"] < 1000:
            raise ErroDeCorrecao("valor da regra fora do razoável (0 a 1000)")
    elif not cls:
        raise ErroDeCorrecao("diga a classe da feição (veja na consulta)")
    if acao in ("unir", "separar"):
        if any(not k.endswith("_a") for k in cls):
            raise ErroDeCorrecao(f"{acao} só vale para polígonos; ruas e rios de mesmos atributos já são emendados")
        if len(cls) > 1:
            raise ErroDeCorrecao(f"{acao} exige uma classe só: classes diferentes nunca se unem. Para a mancha virar parte "
                                 "do vizinho, use retirar")
        if not pontual or acao == "unir" and len(g["coordinates"]) < 2:
            raise ErroDeCorrecao("para unir, marque um ponto dentro de cada polígono (dois ou mais)" if acao == "unir"
                                 else "para separar, marque pontos dentro do polígono")
    if any("curva_nivel" in k for k in cls) and acao == "manter" and not pontual:
        raise ErroDeCorrecao("para manter curva de nível, marque um ponto sobre ela")
    if acao == "retirar" and r.get("valor") not in (None, ""):
        r["valor"] = re.sub(r"^edgv_", "", str(r["valor"]).strip().lower())
        if r["valor"] not in conhecidas:
            raise ErroDeCorrecao(f"a classe {r['valor']}, que deveria receber a área, não existe nestas cartas")
    return r


def junta(atuais, novas, ger):
    """Acrescenta ou troca correções; tudo ou nada. Devolve a lista inteira, com números."""
    r = {int(c["id"]): c for c in atuais}
    erros = []
    prox = max([*r, 0]) + 1
    vistas = {marca(c): i for i, c in r.items()}
    for n, c in enumerate(novas, 1):
        try:
            q = normaliza(c, ger)
        except ErroDeCorrecao as e:
            erros.append(f"correção {n}: {e}")
            continue
        except (TypeError, ValueError, KeyError, IndexError) as e:
            erros.append(f"correção {n}: campo faltando ou inválido ({e})")
            continue
        i = q.get("id")
        i = int(i) if str(i or "").isdigit() and int(i) in r else vistas.get(marca(q))
        if i is None:
            i, prox = prox, prox + 1
        q["id"] = i
        if i in r and marca(r[i]) == marca(q) and ativa(r[i]) == ativa(q):
            q = {**r[i], **{k: v for k, v in q.items() if k == "pedido"}}
        vistas[marca(q)] = i
        r[i] = q
    if erros:
        raise ErroDeCorrecao("nada foi gravado. " + " | ".join(erros))
    return [r[i] for i in sorted(r)]


# ---------------------------------------------------------------- consulta
def chave(t):
    t = unicodedata.normalize("NFD", str(t).lower())
    return re.sub(r"[^a-z0-9]+", " ", "".join(c for c in t if not unicodedata.combining(c))).strip()


def _wkb(b, i=0):
    """Partes de um WKB: [(tipo 0/1/2, coordenadas)] e a posição final."""
    o = "<" if b[i] else ">"
    t = struct.unpack_from(o + "I", b, i + 1)[0]
    dim = 2 + {0: 0, 1: 1, 2: 1, 3: 2}[(t & 0xffff) // 1000] + (t >> 31 & 1) + (t >> 30 & 1)
    t = (t & 0xffff) % 1000
    i += 5

    def pts(i):
        n = struct.unpack_from(o + "I", b, i)[0]
        v = struct.unpack_from(f"{o}{n * dim}d", b, i + 4)
        return list(zip(v[::dim], v[1::dim])), i + 4 + 8 * n * dim
    if t == 1:
        return [(0, struct.unpack_from(o + "2d", b, i))], i + 8 * dim
    if t == 2:
        p, i = pts(i)
        return [(1, p)], i
    n = struct.unpack_from(o + "I", b, i)[0]
    i += 4
    r = []
    if t == 3:
        for _ in range(n):
            p, i = pts(i)
            r.append(p)
        return [(2, r)], i
    for _ in range(n):
        p, i = _wkb(b, i)
        r += p
    return r, i


def camadas_gpkg(arq):
    """Gera (camada, atributos, partes) de um GeoPackage, com sqlite3."""
    con = sqlite3.connect("file:" + os.path.abspath(arq).replace("\\", "/").replace("?", "%3f").replace("#", "%23") + "?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        for t, g in con.execute("select table_name, column_name from gpkg_geometry_columns").fetchall():
            for lin in con.execute(f'select * from "{t}"'):
                b = lin[g]
                if not b:
                    continue
                ini = 8 + (0, 32, 48, 48, 64)[b[3] >> 1 & 7]
                yield t, {k: lin[k] for k in lin.keys() if k != g}, _wkb(b, ini)[0]
    finally:
        con.close()


def camadas_ogr(arq):
    from osgeo import ogr
    ds = ogr.Open(arq)
    for lyr in ds:
        for f in lyr:
            yield lyr.GetName(), f.items(), _wkb(bytes(f.GetGeometryRef().ExportToIsoWkb()))[0]


def _dentro(p, aneis):
    x, y, d = p[0], p[1], False
    for a in aneis:
        for (x1, y1), (x2, y2) in zip(a, a[1:]):
            if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
                d = not d
    return d


def ponto_dentro(aneis):
    """Ponto no meio do trecho interno mais largo de algumas linhas horizontais."""
    ys = sorted({p[1] for p in aneis[0]})
    y0, y1, melhor = ys[0], ys[-1], None
    for k in range(1, 12):
        y = y0 + (y1 - y0) * k / 12 + (y1 - y0) * 1e-7
        xs = sorted((x2 - x1) * (y - a1) / (a2 - a1) + x1 for a in aneis for (x1, a1), (x2, a2) in zip(a, a[1:])
                    if (a1 > y) != (a2 > y))
        for a, b in zip(xs[::2], xs[1::2]):
            if melhor is None or b - a > melhor[0]:
                melhor = b - a, ((a + b) / 2, y)
    return melhor[1] if melhor else aneis[0][0]


def _dist(p, a, b, kx, ky):
    ax, ay, bx, by = (a[0] - p[0]) * kx, (a[1] - p[1]) * ky, (b[0] - p[0]) * kx, (b[1] - p[1]) * ky
    dx, dy = bx - ax, by - ay
    t = max(0, min(1, -(ax * dx + ay * dy) / (dx * dx + dy * dy))) if dx or dy else 0
    return math.hypot(ax + t * dx, ay + t * dy), (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))


def _perto(p, partes, kx, ky):
    """(distância em metros, ponto da feição mais próximo de p)."""
    melhor = (1e12, None)
    for t, c in partes:
        if t == 0:
            melhor = min(melhor, _dist(p, c, c, kx, ky))
        elif t == 1:
            melhor = min([melhor] + [_dist(p, a, b, kx, ky) for a, b in zip(c, c[1:])])
        elif _dentro(p, c):
            return 0.0, tuple(p)
        else:
            melhor = min([melhor] + [_dist(p, a, b, kx, ky) for an in c for a, b in zip(an, an[1:])])
    return melhor


def _meio(c, kx, ky):
    s = [math.hypot((b[0] - a[0]) * kx, (b[1] - a[1]) * ky) for a, b in zip(c, c[1:])]
    m = sum(s) / 2
    for (a, b), d in zip(zip(c, c[1:]), s):
        if m <= d and d:
            return a[0] + (b[0] - a[0]) * m / d, a[1] + (b[1] - a[1]) * m / d
        m -= d
    return c[0]


def _medida(partes, kx, ky):
    area = comp = 0
    for t, c in partes:
        if t == 1:
            comp += sum(math.hypot((b[0] - a[0]) * kx, (b[1] - a[1]) * ky) for a, b in zip(c, c[1:]))
        elif t == 2:
            for k, a in enumerate(c):
                s = abs(sum((p[0] - c[0][0][0]) * (q[1] - c[0][0][1]) - (q[0] - c[0][0][0]) * (p[1] - c[0][0][1]) for p, q in zip(a, a[1:]))) / 2 * kx * ky
                area += -s if k else s
    return {"area_m2": round(area)} if area else {"comprimento_m": round(comp)} if comp else {}


INTERNOS = ("id", "fid", "ogc_fid", "label_x", "label_y")


def consultar(pasta, texto=None, em=None, raio_mm=10, classe=None, folha=None, maximo=40, so_retiradas=False):
    """Feições das cartas geradas e da lista de retiradas, pelo nome ou perto de um lugar.

    O campo ponto cai sobre a própria feição e serve direto como lugar de uma correção.
    """
    ger = geracao(pasta)
    b = ger["bloco"]
    ky = 110600.0
    kx = 111320.0 * math.cos(math.radians((b[1] + b[3]) / 2))
    p = lugar(em, b) if em else None
    raio = raio_mm * ger["destino"] / 1000
    alvo = chave(texto) if texto else None
    classes = [re.sub(r"^edgv_", "", k.strip().lower()) for k in classe.split(",")] if classe else None
    cx = caixa_da_folha(folha, b, (ger["origem"], ger["destino"])) if folha else None
    r = []

    def examina(cam, atr, partes, extra):
        cam = re.sub(r"^edgv_", "", cam.lower())
        if cam.startswith("aux_") or classes and cam not in classes:
            return
        nome = next((v for k, v in atr.items() if k.lower() == "nome" and v), None)
        if alvo and alvo not in chave(nome or ""):
            return
        t, c = max(partes, key=lambda q: 0 if q[0] == 0 else len(q[1]) if q[0] == 1 else len(q[1][0]))
        pt = c if t == 0 else _meio(c, kx, ky) if t == 1 else None
        d = None
        if p:
            d, q = _perto(p, partes, kx, ky)
            if d > raio:
                return
            pt = q if t != 2 or d == 0 else None
        pt = pt or ponto_dentro(c)
        if cx and not (cx[0] <= pt[0] <= cx[2] and cx[1] <= pt[1] <= cx[3]):
            return
        reg = {"classe": cam, "nome": nome, "ponto": [round(pt[0], 7), round(pt[1], 7)], **extra}
        if t:
            reg.update(_medida(partes, kx, ky))
        if d is not None:
            reg["distancia_m"] = round(d, 1)
        reg["atributos"] = {k: v for k, v in atr.items() if v not in (None, "") and k.lower() not in INTERNOS + ("nome",)
                            and not str(v).lower().startswith("desconhecid")}
        r.append(reg)

    if not so_retiradas:
        for rot, arq in ger["folhas"].items():
            cam = os.path.join(pasta, arq)
            for c, atr, partes in camadas_gpkg(cam) if cam.endswith(".gpkg") else camadas_ogr(cam):
                examina(c, atr, partes, {"situacao": "na carta", "carta": rot})
    ret = os.path.join(pasta, RETIRADAS)
    if os.path.exists(ret):
        for _, atr, partes in camadas_gpkg(ret):
            n = len(r)
            med = atr.get("medida")
            examina(atr["classe"], {"nome": atr.get("nome")}, partes, {"situacao": "saiu: " + atr["motivo"]})
            if len(r) > n:
                if med:
                    r[-1]["area_m2" if r[-1]["classe"].endswith("_a") else "comprimento_m"] = round(med)
                del r[-1]["atributos"]
    r.sort(key=lambda q: (q.get("distancia_m", 0), q["classe"], str(q["nome"])))
    return r[:maximo], len(r)


# ---------------------------------------------------------------- sugestão de regra
REGRA_DO_MOTIVO = (
    ("ponta solta", "viario.ponta_min_mm"), ("quadra", "viario.quadra_area_min_mm2"),
    ("rede isolada", "viario.componente_min_mm"), ("afluente", "minimos.trecho_drenagem.comp_min_mm"),
    ("outra referência", "edificacoes.so_onde_falta_referencia.distancia_mm"),
    ("dentro de área edificada", "edificacoes.dentro_de_area_edificada"), ("mesmo nome", "edificacoes.homonimos_mm"),
    ("absorvida", "minimos.{c}.area_min_mm2"), ("área abaixo", "minimos.{c}.area_min_mm2"),
    ("linha abaixo", "minimos.{c}.comp_min_mm"), ("cotados", "pontos_cotados.distancia_min_mm"),
    ("não prevista", "minimos.{c}.escalas"), ("curva fechada", "curvas.fechada_perimetro_min_mm"))
CAMPOS_SUGESTAO = ("Resumo", "Versão do generalizador", "Passagem de escala", "Classe EDGV", "O que acontece hoje",
                   "O que deveria acontecer", "Regra e valor atual", "Valor sugerido", "Correções e cartas",
                   "Efeito medido", "Norma ou motivo")
PROIBIDO = re.compile(r"\b\d{1,4}-[1-4](-[NS][OE])?\b|\b[NS][A-V]-\d\d-|-?\d{1,3}[.,]\d{4,}|\b\d{6,7}([.,]\d+)?\b|[A-Za-z]:\\|/home/|@", re.I)


def repetidas(pasta, minimo=3):
    """Correções do mesmo tipo e classe que se repetem: candidatas a virar regra."""
    ger = geracao(pasta)
    motivos = {}
    ret = os.path.join(pasta, RETIRADAS)
    cs = [c for c in ler(pasta) if ativa(c)]
    if any(c["acao"] == "manter" for c in cs) and os.path.exists(ret):
        # a correção tira a feição da lista de retiradas; o motivo fica guardado no resultado
        for c in cs:
            m = re.search(r"saía por: ([^;.]+)", str(c.get("resultado", "")))
            if m:
                motivos[c["id"]] = m.group(1)
    g = {}
    for c in cs:
        g.setdefault((c["acao"], c.get("classe", ""), c.get("parametro", "")), []).append(c)
    r = []
    for (acao, cls, par), lst in sorted(g.items()):
        cartas = set()
        for c in lst:
            for p in _pontos(c, ger):
                cartas.add(folhas.nomes(*p, ger["destino"])[0])
        if len(lst) < minimo and not (len(lst) > 1 and len(cartas) > 1):
            continue
        classe = re.sub(r"_[pla]$", "", cls.split(",")[0])
        classe = classe.split("_", 1)[-1]
        mot = statistics.mode([motivos[c["id"]] for c in lst if c["id"] in motivos] or [""])
        if par:
            regra = par.replace("minimos.", f"minimos.{classe}.")
        elif mot:
            regra = next((v for k, v in REGRA_DO_MOTIVO if k in mot), "").format(c=classe)
        else:
            regra = "cobertura.uniao_vizinhas" if acao in ("unir", "separar") else ""
        r.append({"acao": acao, "classe": cls, "regra": regra, "motivo": mot, "correcoes": len(lst), "cartas": len(cartas),
                  "valores": [c["valor"] for c in lst if par]})
    return r


def _pontos(c, ger):
    g = c.get("geometria")
    if not g:
        x = caixa_da_folha(c["folha"], ger["bloco"], (ger["origem"], ger["destino"]))
        return [((x[0] + x[2]) / 2, (x[1] + x[3]) / 2)]
    co = g["coordinates"]
    return co if g["type"] == "MultiPoint" else [ponto_dentro(p) for p in ([co] if g["type"] == "Polygon" else co)]


def sugerir(pasta, textos=None, minimo=3):
    """Grava um texto por problema repetido, para a pessoa enviar a quem mantém o generalizador. Não leva lugar, nome nem carta."""
    ger, feitos = geracao(pasta), []
    esc = lambda e: "1:" + f"{e:,}".replace(",", ".")
    textos = {k: str(v) for k, v in (textos or {}).items() if v}
    for k, v in textos.items():
        m = PROIBIDO.search(v)
        if m:
            raise ErroDeCorrecao(f"o texto de {k} traz \"{m.group(0)}\", que parece carta, coordenada, pasta ou e-mail; "
                                 "escreva em termos gerais, sem identificar carta nem pessoa")
    fala = {"unir": ("polígonos vizinhos desta classe ficam separados", "os vizinhos deveriam virar um só"),
            "separar": ("polígonos desta classe são unidos ou absorvidos", "deveriam continuar separados"),
            "manter": ("feições desta classe saem da carta", "deveriam ficar"),
            "retirar": ("feições desta classe ficam na carta", "deveriam sair"),
            "regra": ("o valor padrão da regra não serviu em parte da carta", "usar o valor sugerido")}
    for s in repetidas(pasta, minimo):
        atual = ger["valores"]
        for k in s["regra"].split(".") if s["regra"] else ():
            atual = atual.get(k) if isinstance(atual, dict) else None
        if atual is None and s["regra"].startswith("minimos."):
            atual = "valor da ET-ADGV 3.0"
        hoje, deve = fala[s["acao"]]
        if s["motivo"]:
            hoje += f" (motivo do motor: {s['motivo']})"
        valor = f"{statistics.median(s['valores']):g}" if s["valores"] else ""
        txt = [textos.get("resumo") or f"{s['classe'] or 'regra geral'}: {deve}", ger["versao"],
               f"{esc(ger['origem'])} para {esc(ger['destino'])}", s["classe"] or "várias",
               textos.get("hoje") or hoje, textos.get("deveria") or deve,
               f"{s['regra']} = {json.dumps(atual, ensure_ascii=False)}" if s["regra"] else "sem regra correspondente",
               textos.get("valor") or valor, f"{s['correcoes']} correções em {s['cartas']} carta(s)",
               textos.get("efeito", ""), textos.get("motivo", "")]
        nome = f"sugestao_de_regra_{s['acao']}_{re.sub(r'[^a-z0-9_]+', '_', s['classe']) or 'geral'}"[:70] + ".txt"
        with open(os.path.join(pasta, nome), "w", encoding="utf-8") as fp:
            fp.write("\n".join(f"{t}: {' '.join(str(v).split()) or 'não informado'}" for t, v in zip(CAMPOS_SUGESTAO, txt)) + "\n")
        feitos.append({"arquivo": nome, **{k: s[k] for k in ("acao", "classe", "regra", "correcoes", "cartas")}})
    return feitos
