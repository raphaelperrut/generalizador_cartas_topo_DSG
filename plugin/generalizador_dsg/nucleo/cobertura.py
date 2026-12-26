"""Cobertura do solo (água, área edificada, vegetação, terreno exposto) sem vãos nem sobreposições.

As fusões são feitas no grafo de arestas compartilhadas, e não por união geométrica:
dois polígonos fundidos perdem as arestas em comum, e o contorno restante é refeito.
"""
import heapq
import math

from qgis.core import QgsGeometry, QgsGeometryParameters, QgsRectangle, QgsSpatialIndex

from .base import (Feicao, Grade, M, area2, area_poligono, geom, geom_de, limpa_anel, partes, valor, vazio)

INF = float("inf")

# sobreposições calculadas já na grade de 1 mm, para o arredondamento não gerar polígono inválido
GRADE_MM = QgsGeometryParameters()
GRADE_MM.setGridSize(0.001)


def orienta(aneis):
    """Externo anti-horário e furos horários: o interior fica sempre à esquerda."""
    r = []
    for i, a in enumerate(aneis):
        r.append(a if (area2(a) > 0) == (i == 0) else a[::-1])
    return r


def _insere(a, sobre):
    """Insere em cada aresta do anel os vértices listados em sobre[aresta]."""
    r = [a[0]]
    for p, q in zip(a, a[1:]):
        extra = sobre.get((p, q) if p < q else (q, p))
        if extra:
            r.extend(sorted((e for e in extra if e != p and e != q),
                            key=lambda e: (e[0] - p[0]) ** 2 + (e[1] - p[1]) ** 2))
        r.append(q)
    return r


def _contagem(feicoes):
    c = {}
    for f in feicoes:
        for a in f.c:
            for p, q in zip(a, a[1:]):
                k = (p, q) if p < q else (q, p)
                c[k] = c.get(k, 0) + 1
    return c


def costura(feicoes, na_moldura, tol=3, extras=()):
    """Cria vértices comuns onde um polígono toca o meio da aresta do vizinho.

    extras: vértices adicionais (por exemplo, pontas de drenagem sobre a margem).
    Devolve quantas arestas internas seguem sem par.
    """
    for _ in range(4):
        cont = _contagem(feicoes)
        soltas = [k for k, n in cont.items() if n == 1 and not (na_moldura(k[0]) and na_moldura(k[1]))]
        if not soltas:
            break
        g = Grade(50 * M)
        for v in {v for k in soltas for v in k}:
            g.poe(v, v)
        for v in extras:
            g.poe(v, v)
        sobre = {}
        for p, q in soltas:
            l2 = (q[0] - p[0]) ** 2 + (q[1] - p[1]) ** 2
            passo = g.p
            vistos = set()
            for i in range(min(p[0], q[0]) // passo - 1, max(p[0], q[0]) // passo + 2):
                for j in range(min(p[1], q[1]) // passo - 1, max(p[1], q[1]) // passo + 2):
                    for v, _v in g.d.get((i, j), ()):
                        if v == p or v == q or v in vistos:
                            continue
                        t = (v[0] - p[0]) * (q[0] - p[0]) + (v[1] - p[1]) * (q[1] - p[1])
                        if not 0 < t < l2:
                            continue
                        c = (v[0] - p[0]) * (q[1] - p[1]) - (v[1] - p[1]) * (q[0] - p[0])
                        if c * c <= tol * tol * l2:
                            vistos.add(v)
            if vistos:
                sobre[(p, q)] = vistos
        if not sobre:
            break
        for f in feicoes:
            f.c = [limpa_anel(_insere(a, sobre)) for a in f.c]
    return sum(1 for k, n in _contagem(feicoes).items()
               if n == 1 and not (na_moldura(k[0]) and na_moldura(k[1])))


def contorno(listas):
    """Refaz os polígonos a partir de anéis orientados, cancelando as arestas comuns."""
    saldo = {}
    for aneis in listas:
        for a in aneis:
            for p, q in zip(a, a[1:]):
                if p < q:
                    saldo[(p, q)] = saldo.get((p, q), 0) + 1
                else:
                    saldo[(q, p)] = saldo.get((q, p), 0) - 1
    sai = {}
    for (p, q), n in saldo.items():
        if n > 0:
            sai.setdefault(p, []).extend([q] * n)
        elif n < 0:
            sai.setdefault(q, []).extend([p] * -n)
    fechados = []
    while sai:
        ini = next(iter(sai))
        anel, v, ant = [ini], ini, None
        while True:
            ops = sai[v]
            if len(ops) == 1 or ant is None:
                w = ops.pop()
            else:
                # mais à esquerda em relação à direção de chegada
                base = math.atan2(ant[1] - v[1], ant[0] - v[0])
                w = min(ops, key=lambda o: -((math.atan2(o[1] - v[1], o[0] - v[0]) - base) % (2 * math.pi)) %
                        (2 * math.pi))
                ops.remove(w)
            if not ops:
                del sai[v]
            anel.append(w)
            ant, v = v, w
            if v == ini or v not in sai:
                break
        # separa laços que se tocam num vértice
        pilha, onde = [], {}
        for p in anel:
            if p in onde:
                k = onde[p]
                laco = pilha[k:] + [p]
                for x in pilha[k + 1:]:
                    del onde[x]
                del pilha[k + 1:]
                if len(laco) >= 4:
                    fechados.append(laco)
            else:
                onde[p] = len(pilha)
                pilha.append(p)
    ext = [a for a in fechados if area2(a) > 0]
    furos = [a for a in fechados if area2(a) < 0]
    if len(ext) == 1:
        return [[ext[0]] + furos]
    pol = [[a] for a in ext]
    if furos:
        gs = [geom_de("A", [a]) for a in ext]
        bbs = [g.boundingBox() for g in gs]
        for h in furos:
            gh = geom_de("A", [h[::-1]])
            pt = gh.pointOnSurface()
            cand = [i for i in range(len(ext)) if bbs[i].contains(gh.boundingBox()) and gs[i].contains(pt)]
            if cand:
                pol[min(cand, key=lambda i: area2(ext[i]))].append(h)
    return pol


def desvira(feicoes, area_max=1.0):
    """Remove lascas que o arredondamento a 1 mm virou do avesso.

    A lasca passa a sobrepor o vizinho: percorre as arestas no mesmo sentido que ele. Somada
    ao contrário, ela cancela a sobreposição e sobra uma única fronteira comum.
    """
    lascas = {i for i, f in enumerate(feicoes) if len(f.c) == 1 and area_poligono(f.c) < area_max}
    if not lascas:
        return feicoes
    for f in feicoes:
        f.c = orienta(f.c)
    dono = {}
    for i, f in enumerate(feicoes):
        if i not in lascas:
            for a in f.c:
                for e in zip(a, a[1:]):
                    dono[e] = i
    fora = set()
    for i in lascas:
        a = feicoes[i].c[0]
        mesmo = {}
        for p, q in zip(a, a[1:]):
            j = dono.get((p, q))
            if j is not None:
                mesmo[j] = mesmo.get(j, 0) + math.hypot(p[0] - q[0], p[1] - q[1])
        if not mesmo or any((q, p) in dono for p, q in zip(a, a[1:])):
            continue            # lasca normal: a eliminação por área resolve
        j = max(mesmo, key=mesmo.get)
        novo = contorno([feicoes[j].c, [a[::-1]]])
        if len(novo) == 1:
            feicoes[j].c = novo[0]
            for an in novo[0]:
                for e in zip(an, an[1:]):
                    dono[e] = j
            fora.add(i)
    return [f for i, f in enumerate(feicoes) if i not in fora]


def _ignorado(v):
    return vazio(v) or str(v).lower().startswith("desconhecid")


class Fusao:
    """União de polígonos vizinhos por aresta compartilhada."""

    def __init__(self, feicoes):
        self.f = feicoes
        for f in feicoes:
            f.c = orienta(f.c)
        self.pai = list(range(len(feicoes)))
        self.area = [area_poligono(f.c) for f in feicoes]
        self.membros = [[i] for i in range(len(feicoes))]
        dono, self.viz = {}, [dict() for _ in feicoes]
        for i, f in enumerate(feicoes):
            for a in f.c:
                for p, q in zip(a, a[1:]):
                    j = dono.pop((q, p), None)
                    if j is None:
                        dono[(p, q)] = i
                    elif j != i:
                        d = math.hypot(p[0] - q[0], p[1] - q[1]) / M
                        self.viz[i][j] = self.viz[i].get(j, 0) + d
                        self.viz[j][i] = self.viz[j].get(i, 0) + d

    def une(self, i, j):
        """Funde i em j; j mantém classe e atributos."""
        self.pai[i] = j
        self.area[j] += self.area[i]
        self.membros[j] += self.membros[i]
        self.membros[i] = []
        for k, d in self.viz[i].items():
            del self.viz[k][i]
            if k != j:
                self.viz[j][k] = self.viz[j].get(k, 0) + d
                self.viz[k][j] = self.viz[k].get(j, 0) + d
        self.viz[i] = {}
        self.f[j].origem = tuple(dict.fromkeys(self.f[j].origem + self.f[i].origem))

    def iguais(self, chave):
        """Funde vizinhos com a mesma chave; valem os atributos do maior. Devolve os que foram fundidos."""
        feitos = []
        ks = [chave(f) for f in self.f]
        for i in range(len(self.f)):
            if self.pai[i] != i or ks[i] is None:
                continue
            while True:
                j = next((j for j in self.viz[i] if ks[j] == ks[i]), None)
                if j is None:
                    break
                fi, fj = self.f[i], self.f[j]
                a, b = (fj, fi) if self.area[j] > self.area[i] else (fi, fj)
                atr = dict(a.atr)
                if valor(a, "nome") == valor(b, "nome"):     # o mesmo rio: aproveita o que só um dos dois informa
                    for k, v in b.atr.items():
                        if _ignorado(atr.get(k)) and not _ignorado(v):
                            atr[k] = v
                fi.atr = atr
                self.une(j, i)
                feitos.append(fj)
        return feitos

    def elimina(self, minimo, afinidade):
        """Absorve no vizinho, do menor para o maior, os polígonos abaixo de minimo(f) m².

        afinidade(f, g) multiplica a fronteira comum; 0 proíbe a fusão.
        """
        h = [(-1 if self.f[i].camada is None else self.area[i], i)
             for i in range(len(self.f)) if self.pai[i] == i and self.area[i] < minimo(self.f[i])]
        heapq.heapify(h)
        feitos = []
        while h:
            _, i = heapq.heappop(h)
            if self.pai[i] != i or self.area[i] >= minimo(self.f[i]):
                continue
            ops = [(d * afinidade(self.f[i], self.f[j]), -self.area[j], j) for j, d in self.viz[i].items()]
            ops = [o for o in ops if o[0] > 0]
            if not ops:
                continue
            j = max(ops)[2]
            feitos.append((i, j, self.area[i]))
            self.une(i, j)
            if self.area[j] < minimo(self.f[j]):
                heapq.heappush(h, (self.area[j], j))
        return feitos

    def resultado(self):
        r = []
        for i, f in enumerate(self.f):
            if self.pai[i] != i:
                continue
            if len(self.membros[i]) == 1:
                r.append(f)
                continue
            for pol in contorno([self.f[k].c for k in self.membros[i]]):
                r.append(f.copia(c=pol))
        return r


def _faixas_estreitas(g, larg, comp_min):
    """Pedaços do polígono mais estreitos que larg e mais longos que comp_min (m)."""
    aberto = g.buffer(-larg / 2, 6).buffer(larg / 2 * 1.02, 6)
    resto = g.difference(aberto) if not aberto.isEmpty() else QgsGeometry(g)
    r = []
    for p in resto.asGeometryCollection():
        if p.area() > 1 and p.length() / 2 >= comp_min:
            r.append(p)
    return r


def colapsa_estreitos(feicoes, alvo, larg, comp_min, eixos, preserva=lambda g: False):
    """Tira dos polígonos-alvo os trechos estreitos, que ficam representados só pela linha.

    A faixa retirada é dividida pelo eixo (as linhas de drenagem), e cada lado fica sem
    classe para depois ser absorvido pelo vizinho da própria margem. Trecho estreito sem
    linha de drenagem dentro não é retirado: a informação se perderia.
    Devolve (feições, comprimento colapsado em m, trechos mantidos por falta de eixo).
    """
    idx = QgsSpatialIndex()
    ge = [geom(f) for f in eixos]
    for i, g in enumerate(ge):
        idx.addFeature(i, g.boundingBox())
    r, total, sem_eixo = [], 0.0, []
    for f in feicoes:
        if not alvo(f):
            r.append(f)
            continue
        g = geom(f)
        faixas = []
        for p in _faixas_estreitas(g, larg, comp_min):
            if preserva(p):
                continue
            dentro = 0.0
            linhas = [ge[i] for i in idx.intersects(p.boundingBox())]
            linhas = [q for q in linhas if q.intersects(p)]
            for q in linhas:
                dentro += q.intersection(p).length()
            if dentro < 0.5 * p.length() / 2:
                sem_eixo.append(p)
                continue
            total += dentro
            faixas.append((p, linhas))
        if not faixas:
            r.append(f)
            continue
        resto = g
        for p, linhas in faixas:
            resto = resto.difference(p, GRADE_MM)
        for c in partes(resto, "A", 1.0):
            r.append(f.copia(c=c))
        for p, linhas in faixas:
            bb = p.boundingBox()
            cortes = [q.constGet().clone() for q in linhas]
            corte = QgsGeometry.unaryUnion([QgsGeometry(q) for q in cortes])
            # fatias transversais, para cada trecho de margem seguir o seu próprio vizinho
            nx = int(bb.width() // (2 * larg)) + 1
            ny = int(bb.height() // (2 * larg)) + 1
            pecas = []
            for i in range(nx):
                for j in range(ny):
                    cel = QgsGeometry.fromRect(QgsRectangle(
                        bb.xMinimum() + i * 2 * larg, bb.yMinimum() + j * 2 * larg,
                        bb.xMinimum() + (i + 1) * 2 * larg + (1 if i == nx - 1 else 0),
                        bb.yMinimum() + (j + 1) * 2 * larg + (1 if j == ny - 1 else 0)))
                    if cel.intersects(p):
                        pecas.append(cel.intersection(p, GRADE_MM))
            for peca in pecas:
                malha = QgsGeometry.unaryUnion([QgsGeometry(peca.constGet().boundary()), corte])
                for q in QgsGeometry.polygonize([malha]).asGeometryCollection():
                    if q.area() > 0 and peca.contains(q.pointOnSurface()):
                        for c in partes(q, "A"):
                            r.append(Feicao(None, {}, "A", c, f.origem))
    return r, total, sem_eixo


def fecha_vazios(feicoes, alvo, proibido, dist, grupo):
    """Fechamento morfológico: une manchas do alvo separadas por menos de 2*dist metros."""
    grupos = {}
    for i, f in enumerate(feicoes):
        if alvo(f):
            grupos.setdefault(grupo(f), []).append(i)
    fechos = []
    for ids in grupos.values():
        u = QgsGeometry.unaryUnion([geom(feicoes[i]) for i in ids])
        vao = u.buffer(dist, 8).buffer(-dist, 8).difference(u)
        for p in vao.asGeometryCollection():
            if p.area() > 25:
                fechos.append((p, feicoes[ids[0]]))
    if not fechos:
        return feicoes, 0.0
    idx = QgsSpatialIndex()
    for i, (p, _) in enumerate(fechos):
        idx.addFeature(i, p.boundingBox())
    r, ganho = [], 0.0
    for f in feicoes:
        if alvo(f) or proibido(f):
            r.append(f)
            continue
        g = geom(f)
        toca = [i for i in idx.intersects(g.boundingBox()) if fechos[i][0].intersects(g)]
        novos = []
        for i in toca:
            for c in partes(g.intersection(fechos[i][0], GRADE_MM), "A", 25.0):
                novos.append(fechos[i][1].copia(c=c))
                ganho += area_poligono(c)
        if novos:
            g = g.difference(QgsGeometry.unaryUnion([geom(n) for n in novos]), GRADE_MM)
        if not novos:
            r.append(f)
            continue
        r += novos
        for c in partes(g, "A", 0.5):
            q = f.copia(c=c)
            q.marca = "resto"       # sobra de corte: não vale como feição própria na moldura
            r.append(q)
    return r, ganho
