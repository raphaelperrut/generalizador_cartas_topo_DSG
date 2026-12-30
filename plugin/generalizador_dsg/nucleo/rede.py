"""Redes lineares: emendas, poda da drenagem por stroke e seleção da malha viária."""
import heapq
import math

from .base import Feicao, Grade, M, area2, comprimento


def segmenta(linhas, vertices_comuns=False):
    """Quebra linhas em vértices internos que são ponta de outra linha da rede.

    vertices_comuns: quebra também onde duas linhas se cruzam num vértice que não é ponta de
    nenhuma. Sem isso, as quadras formadas por esses cruzamentos não são vistas.
    """
    pontas, internos = set(), set()
    for f in linhas if vertices_comuns else ():
        meio = set(f.c[1:-1])
        pontas |= meio & internos
        internos |= meio
    for f in linhas:
        pontas.add(f.c[0])
        pontas.add(f.c[-1])
    r = []
    for f in linhas:
        ini = 0
        cortes = [i for i in range(1, len(f.c) - 1) if f.c[i] in pontas]
        if not cortes:
            r.append(f)
            continue
        for i in cortes + [len(f.c) - 1]:
            r.append(f.copia(c=f.c[ini:i + 1]))
            ini = i
    return r


def incidencia(linhas):
    nos = {}
    for i, f in enumerate(linhas):
        nos.setdefault(f.c[0], []).append((i, 0))
        nos.setdefault(f.c[-1], []).append((i, 1))
    return nos


def emenda(linhas, chave, fixos=(), orientada=False):
    """Une linhas de mesma chave nos nós de grau 2 que não estejam em fixos."""
    linhas = list(linhas)
    ks = [chave(f) for f in linhas]
    nos = incidencia(linhas)
    fixos = set(fixos)
    onde = list(range(len(linhas)))

    def raiz(i):
        while onde[i] != i:
            onde[i] = onde[onde[i]]
            i = onde[i]
        return i

    for no, inc in nos.items():
        if len(inc) != 2 or no in fixos:
            continue
        a, b = raiz(inc[0][0]), raiz(inc[1][0])
        if a == b or ks[a] != ks[b]:
            continue
        fa, fb = linhas[a], linhas[b]
        ca, cb = fa.c, fb.c
        if ca[-1] == no and cb[0] == no:
            c = ca + cb[1:]
        elif cb[-1] == no and ca[0] == no:
            c = cb + ca[1:]
        elif orientada:
            continue
        elif ca[-1] == no and cb[-1] == no:
            c = ca + cb[::-1][1:]
        else:
            c = ca[::-1] + cb[1:]
        linhas[a] = fa.copia(c=c)
        linhas[a].origem = tuple(dict.fromkeys(fa.origem + fb.origem))
        linhas[b] = None
        onde[b] = a
    return [f for f in linhas if f is not None]


def reune(linhas, chave):
    """Desfaz as quebras de segmenta() que não foram necessárias: pedaços da mesma feição original."""
    linhas = list(linhas)
    onde = list(range(len(linhas)))

    def raiz(i):
        while onde[i] != i:
            i = onde[i]
        return i

    for no, inc in incidencia(linhas).items():
        if len(inc) < 3:
            continue
        usados = set()
        for x in range(len(inc)):
            for y in range(x + 1, len(inc)):
                a, b = raiz(inc[x][0]), raiz(inc[y][0])
                if a == b or x in usados or y in usados:
                    continue
                fa, fb = linhas[a], linhas[b]
                if not set(fa.origem) & set(fb.origem) or chave(fa) != chave(fb):
                    continue
                if fa.c[-1] == no and fb.c[0] == no:
                    c = fa.c + fb.c[1:]
                elif fb.c[-1] == no and fa.c[0] == no:
                    c = fb.c + fa.c[1:]
                else:
                    continue
                linhas[a] = fa.copia(c=c)
                linhas[a].origem = tuple(dict.fromkeys(fa.origem + fb.origem))
                linhas[b] = None
                onde[b] = a
                usados |= {x, y}
    return [f for f in linhas if f is not None]


def poda_drenagem(linhas, comp_min, dentro_agua, na_moldura, tem_nome, protegido):
    """Elimina afluentes de cabeceira com menos de comp_min(f) metros fora d'água.

    Em cada confluência o curso mais longo a montante (ou o de mesmo nome) segue como
    principal, na ordenação de Horton; os outros terminam ali. O corte vale para o curso
    inteiro, então a poda nunca encurta aos poucos um rio longo.
    Supõe linhas digitalizadas no sentido da corrente, como na produção da DSG.
    """
    n = len(linhas)
    comp = [0.0 if dentro_agua(f) else comprimento(f.c) for f in linhas]
    chega, sai = {}, {}
    for i, f in enumerate(linhas):
        chega.setdefault(f.c[-1], []).append(i)
        sai.setdefault(f.c[0], []).append(i)
    faltam = [len(chega.get(f.c[0], ())) for f in linhas]
    fila = [i for i in range(n) if faltam[i] == 0]
    acum, stroke, total = [0.0] * n, [None] * n, {}
    intoc = set()
    ordem = 0
    while fila:
        i = fila.pop()
        ordem += 1
        ini = linhas[i].c[0]
        mont = chega.get(ini, [])
        saem = sai.get(ini, [])
        # numa bifurcação só um defluente herda o curso; os demais são braços, e ficam
        herda = max(saem, key=lambda j: (bool(tem_nome(linhas[j])), comp[j], j)) if saem else i
        if mont and herda == i:
            nome = tem_nome(linhas[i])
            p = max(mont, key=lambda j: (bool(nome) and tem_nome(linhas[j]) == nome, acum[j], j))
            stroke[i] = stroke[p]
            acum[i] = acum[p] + comp[i]
        else:
            stroke[i] = i
            acum[i] = comp[i]
            if mont or na_moldura(ini):
                intoc.add(i)
        total[stroke[i]] = max(total.get(stroke[i], 0), acum[i])
        if nome_ou_obra(linhas[i], tem_nome, protegido):
            intoc.add(stroke[i])
        for j in sai.get(linhas[i].c[-1], ()):
            faltam[j] -= 1
            if faltam[j] == 0:
                fila.append(j)
    fica, some = [], []
    for i, f in enumerate(linhas):
        s = stroke[i]
        if s is None or s in intoc or total[s] >= comp_min(linhas[s]):
            fica.append(f)
        else:
            some.append(f)
    # um curso eliminado não pode deixar para trás um afluente que dependia dele
    while True:
        chegada = {f.c[0] for f in fica}
        pontas = {f.c[-1] for f in fica} - chegada
        volta = [f for f in some if f.c[0] in pontas]
        if not volta:
            break
        ids = {id(f) for f in volta}
        fica += volta
        some = [f for f in some if id(f) not in ids]
    return fica, some, sum(1 for s in stroke if s is None)


def sentido_suspeito(linhas, ignora=lambda v: False):
    """Nós internos em que só chegam ou só saem trechos: algum deles foi digitalizado contra a corrente."""
    return [no for no, inc in incidencia(linhas).items()
            if len(inc) > 1 and len({p for _, p in inc}) == 1 and len({i for i, _ in inc}) > 1 and not ignora(no)]


def partidas(antes, depois):
    """Redes que a poda dividiu: [(ponta de um pedaço solto, em quantos pedaços a rede ficou)]."""
    rede = {v: k for k, ids in enumerate(componentes(antes)) for i in ids for v in (antes[i].c[0], antes[i].c[-1])}
    ped = {}
    for ids in componentes(depois):
        ped.setdefault(rede[depois[ids[0]].c[0]], []).append(ids)
    r = []
    for ps in ped.values():
        if len(ps) > 1:
            menor = min(ps, key=lambda ids: sum(comprimento(depois[i].c) for i in ids))
            r.append((depois[menor[0]].c[0], len(ps)))
    return r


def nome_ou_obra(f, tem_nome, protegido):
    return bool(tem_nome(f)) or protegido(f)


def _ang(a, b):
    return math.atan2(b[1] - a[1], b[0] - a[0])


def _direcao(c, ponta, alcance=30 * M):
    """Direção da linha ao sair do nó, olhando alguns metros adiante."""
    pts = c if ponta == 0 else c[::-1]
    o = pts[0]
    for p in pts[1:]:
        if math.hypot(p[0] - o[0], p[1] - o[1]) >= alcance:
            return _ang(o, p)
    return _ang(o, pts[-1]) if pts[-1] != o else _ang(o, pts[1])


def strokes(linhas, peso, desvio_max=math.radians(40)):
    """Comprimento do alinhamento contínuo (boa continuação) a que cada linha pertence."""
    pai = list(range(len(linhas)))

    def raiz(i):
        while pai[i] != i:
            pai[i] = pai[pai[i]]
            i = pai[i]
        return i

    for inc in incidencia(linhas).values():
        if len(inc) < 2:
            continue
        d = [(_direcao(linhas[i].c, p), i) for i, p in inc]
        pares = []
        for a in range(len(d)):
            for b in range(a + 1, len(d)):
                if d[a][1] == d[b][1]:
                    continue
                dv = abs(math.pi - abs((d[a][0] - d[b][0] + math.pi) % (2 * math.pi) - math.pi))
                if dv <= desvio_max:
                    pares.append((abs(peso(linhas[d[a][1]]) - peso(linhas[d[b][1]])), dv, a, b))
        usados = set()
        for _, _, a, b in sorted(pares):
            if a not in usados and b not in usados:
                usados |= {a, b}
                pai[raiz(d[a][1])] = raiz(d[b][1])
    tot = {}
    for i, f in enumerate(linhas):
        tot[raiz(i)] = tot.get(raiz(i), 0) + comprimento(f.c)
    return [(tot[raiz(i)], raiz(i)) for i in range(len(linhas))]


class _Faces:
    """Faces da malha pelo percurso de semiarestas (2i = ida, 2i+1 = volta)."""

    def __init__(self, linhas):
        self.l = linhas
        self.comp = [comprimento(f.c) for f in linhas]
        nos = {}
        for i, f in enumerate(linhas):
            nos.setdefault(f.c[0], []).append((_ang(f.c[0], f.c[1]), 2 * i))
            nos.setdefault(f.c[-1], []).append((_ang(f.c[-1], f.c[-2]), 2 * i + 1))
        prox = {}
        for inc in nos.values():
            inc.sort()
            for k, (_, h) in enumerate(inc):
                # quem chega por h^1 sai pela aresta anterior no sentido anti-horário
                prox[h ^ 1] = inc[k - 1][1]
        self.face = [-1] * (2 * len(linhas))
        self.area, self.arestas, self.per = [], [], []
        for h0 in range(2 * len(linhas)):
            if self.face[h0] >= 0:
                continue
            k, h, s, lst = len(self.area), h0, 0, []
            while self.face[h] < 0:
                self.face[h] = k
                c = linhas[h >> 1].c
                s += self._cruz(c) * (1 if h % 2 == 0 else -1)
                lst.append(h >> 1)
                h = prox[h]
            self.area.append(s / 2 / M / M)
            self.arestas.append(set(lst))
            self.per.append(0.0)
        for k, es in enumerate(self.arestas):
            for e in es:
                if self.face[2 * e] != self.face[2 * e + 1]:
                    self.per[k] += self.comp[e]

    @staticmethod
    def _cruz(c):
        s = 0
        for (x1, y1), (x2, y2) in zip(c, c[1:]):
            s += x1 * y2 - x2 * y1
        return s


def colapsa_rotatorias(linhas, area_max, preserva=lambda f: False):
    """Rotatória pequena vira o cruzamento das vias que chegam nela."""
    n_total = 0
    for _ in range(3):
        fc = _Faces(linhas)
        some, muda = set(), {}
        for k, a in enumerate(fc.area):
            if not 0 < a <= area_max or fc.per[k] == 0:
                continue
            if 4 * math.pi * a / fc.per[k] ** 2 < 0.85:
                continue
            es = [e for e in fc.arestas[k] if fc.face[2 * e] != fc.face[2 * e + 1]]
            nos = {linhas[e].c[0] for e in es} | {linhas[e].c[-1] for e in es}
            if any(e in some for e in es) or any(v in muda for v in nos) or any(preserva(linhas[e]) for e in es):
                continue
            pts = [p for e in es for p in linhas[e].c]
            cen = (round(sum(p[0] for p in pts) / len(pts)), round(sum(p[1] for p in pts) / len(pts)))
            some.update(es)
            for v in nos:
                muda[v] = cen
            n_total += 1
        if not some:
            break
        r = []
        for i, f in enumerate(linhas):
            if i in some:
                continue
            c = list(f.c)
            c[0], c[-1] = muda.get(c[0], c[0]), muda.get(c[-1], c[-1])
            if len(c) == 2 and c[0] == c[1]:
                continue
            r.append(f.copia(c=c))
        linhas = r
    return linhas, n_total


def rarefaz_malha(linhas, area_min, larg_min, peso, protege, intocavel=lambda f: False):
    """Remove vias até toda quadra ter área e largura representáveis (area_min e larg_min: funções da via).

    Largura média da quadra = 2 x área / perímetro. Sai sempre a via menos importante do
    contorno (classe e, depois, comprimento do alinhamento). Como a via removida separa
    duas faces diferentes, a rede nunca se desconecta.
    """
    fc = _Faces(linhas)
    st = strokes(linhas, peso)
    fixa = [intocavel(f) for f in linhas]
    imp = [(peso(f),) + st[i] + (fc.comp[i], i) for i, f in enumerate(linhas)]
    pai = list(range(len(fc.area)))

    def raiz(k):
        while pai[k] != k:
            pai[k] = pai[pai[k]]
            k = pai[k]
        return k

    # os mínimos podem variar com o lugar: vale o do lado mais exigente da quadra original
    amin, lmin = [area_min(f) for f in linhas], [larg_min(f) for f in linhas]
    amin = [max((amin[e] for e in es), default=0) for es in fc.arestas] if len(set(amin)) > 1 else amin[:1] * len(fc.area)
    lmin = [max((lmin[e] for e in es), default=0) for es in fc.arestas] if len(set(lmin)) > 1 else lmin[:1] * len(fc.area)

    def ruim(k):
        a = fc.area[k]
        return 0 < a and (a < amin[k] or (fc.per[k] > 0 and 2 * a / fc.per[k] < lmin[k]))

    h = [(fc.area[k], k) for k in range(len(fc.area)) if ruim(k)]
    heapq.heapify(h)
    fora = set()
    travadas = 0
    while h:
        a, k = heapq.heappop(h)
        if pai[k] != k or a != fc.area[k] or not ruim(k):
            continue
        cand = []
        for e in fc.arestas[k]:
            if e in fora or fixa[e]:
                continue
            f1, f2 = raiz(fc.face[2 * e]), raiz(fc.face[2 * e + 1])
            if f1 != f2:
                cand.append(e)
        if not cand:
            continue
        e = min(cand, key=lambda i: imp[i])
        estreita = 2 * a / fc.per[k] < lmin[k] if fc.per[k] else False
        if protege(linhas[e]) and not (estreita and len(cand) > 1):
            travadas += 1
            continue
        f1, f2 = raiz(fc.face[2 * e]), raiz(fc.face[2 * e + 1])
        fora.add(e)
        if fc.area[f1] <= 0 or (fc.area[f2] > 0 and len(fc.arestas[f1]) > len(fc.arestas[f2])):
            g, m = f1, f2
        else:
            g, m = f2, f1
        # as demais arestas comuns às duas faces viram pontas internas
        comuns = [x for x in fc.arestas[m] if x in fc.arestas[g] and x not in fora and
                  {raiz(fc.face[2 * x]), raiz(fc.face[2 * x + 1])} == {g, m}]
        fc.per[g] += fc.per[m] - 2 * (fc.comp[e] + sum(fc.comp[x] for x in comuns))
        fc.area[g] = fc.area[g] + fc.area[m] if fc.area[g] > 0 else fc.area[g]
        fc.arestas[g] |= fc.arestas[m]
        fc.arestas[m] = set()
        pai[m] = g
        if ruim(g):
            heapq.heappush(h, (fc.area[g], g))
    return ([f for i, f in enumerate(linhas) if i not in fora],
            [f for i, f in enumerate(linhas) if i in fora], travadas)


def poda_pontas(linhas, minimo, na_moldura, destino):
    """Elimina pontas soltas menores que minimo(f) metros, salvo as que têm via marcada como destino(f).

    A ponta é medida inteira, do fim solto até o primeiro cruzamento de verdade. Em cada
    cruzamento sai primeiro a mais curta; se com isso ele deixa de ser cruzamento, a que sobra
    é medida de novo com a continuação, e uma rua longa ramificada não é comida aos poucos.
    """
    linhas = list(linhas)
    fora = []
    while True:
        nos = incidencia(linhas)
        some, cand = set(), []
        for no, inc in nos.items():
            if len(inc) != 1 or na_moldura(no):
                continue
            i, p = inc[0]
            lim = minimo(linhas[i])
            trecho, soma, v = [], 0.0, no
            while True:
                f = linhas[i]
                soma += comprimento(f.c)
                lim = min(lim, minimo(f))
                trecho.append(i)
                if soma >= lim or destino(f):
                    trecho = []
                    break
                v = f.c[-1] if p == 0 else f.c[0]
                prox = [(j, q) for j, q in nos[v] if j != i]
                if na_moldura(v) and not prox:
                    trecho = []
                    break
                if len(prox) != 1 or prox[0][0] in trecho:
                    break
                i, p = prox[0]
            if trecho:
                cand.append((soma, trecho, v))
        mexido = set()
        for _, trecho, v in sorted(cand):
            if v not in mexido:
                mexido.add(v)
                some.update(trecho)
        if not some:
            break
        fora += [linhas[i] for i in some]
        linhas = [f for i, f in enumerate(linhas) if i not in some]
    return linhas, fora


def componentes(linhas):
    pai = {}

    def raiz(v):
        while pai[v] != v:
            pai[v] = pai[pai[v]]
            v = pai[v]
        return v

    for f in linhas:
        a, b = f.c[0], f.c[-1]
        pai.setdefault(a, a)
        pai.setdefault(b, b)
        pai[raiz(a)] = raiz(b)
    r = {}
    for i, f in enumerate(linhas):
        r.setdefault(raiz(f.c[0]), []).append(i)
    return list(r.values())


def ajusta_pontas(linhas, tol, na_costura):
    """Liga pontas soltas de folhas vizinhas a até tol mm. Devolve (ligadas, sem par)."""
    nos = incidencia(linhas)
    soltas = [v for v, inc in nos.items() if len(inc) == 1 and na_costura(v)]
    g = Grade(max(tol, M))
    for v in soltas:
        g.poe(v, v)
    feitas, sem_par = set(), []
    n = 0
    for v in soltas:
        if v in feitas:
            continue
        i, pi = nos[v][0]
        op = [(d, w) for d, w in g.perto(v, tol) if w != v and w not in feitas
              and nos[w][0][0] != i and linhas[nos[w][0][0]].camada == linhas[i].camada]
        if not op:
            sem_par.append(v)
            continue
        w = min(op)[1]
        j, pj = nos[w][0]
        c = list(linhas[j].c)
        c[0 if pj == 0 else -1] = v
        if len(set(c)) > 1:
            linhas[j].c = c
            feitas |= {v, w}
            n += 1
    return n, sem_par
