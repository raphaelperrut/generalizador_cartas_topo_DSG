"""Simplificação com topologia compartilhada.

As linhas e os limites de polígono são quebrados em arcos entre junções, no modelo do
TopoJSON. Cada arco é simplificado uma única vez, e todas as feições que passam por ele
recebem o mesmo resultado. Assim não surgem frestas nem sobreposições entre vizinhos, e
a ponte continua em cima da rodovia. Depois, cruzamentos novos dentro de um mesmo grupo
(cobertura, drenagem, curvas...) fazem os arcos envolvidos voltarem a uma tolerância menor.
"""
import heapq
import math

from .base import M

JUNCAO = 0
NIVEL_MAX = 5
INF = float("inf")


def _dp(pts, tol):
    """Douglas-Peucker (tol em mm)."""
    n = len(pts)
    if n <= 2:
        return pts
    manter = bytearray(n)
    manter[0] = manter[n - 1] = 1
    pilha = [(0, n - 1)]
    t2 = tol * tol
    while pilha:
        a, b = pilha.pop()
        if b - a < 2:
            continue
        ax, ay = pts[a]
        dx, dy = pts[b][0] - ax, pts[b][1] - ay
        l2 = dx * dx + dy * dy
        maior, k = -1.0, -1
        for i in range(a + 1, b):
            px, py = pts[i][0] - ax, pts[i][1] - ay
            if l2 == 0:
                d = px * px + py * py
            else:
                t = (px * dx + py * dy) / l2
                if t <= 0:
                    d = px * px + py * py
                elif t >= 1:
                    d = (px - dx) ** 2 + (py - dy) ** 2
                else:
                    c = px * dy - py * dx
                    d = c * c / l2
            if d > maior:
                maior, k = d, i
        if maior > t2:
            manter[k] = 1
            pilha.append((a, k))
            pilha.append((k, b))
    return [p for p, m in zip(pts, manter) if m]


def _vw(pts, tol):
    """Visvalingam-Whyatt: remove vértices cuja área efetiva é menor que tol²."""
    n = len(pts)
    if n <= 2:
        return pts
    lim = tol * tol
    ant = list(range(-1, n - 1))
    pro = list(range(1, n + 1))
    vivo = bytearray(b"\x01" * n)

    def area(i):
        a, b, c = pts[ant[i]], pts[i], pts[pro[i]]
        return abs((b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1])) / 2

    atual = [0.0] * n
    h = []
    for i in range(1, n - 1):
        atual[i] = area(i)
        if atual[i] < lim:
            h.append((atual[i], i))
    heapq.heapify(h)
    while h:
        a, i = heapq.heappop(h)
        if not vivo[i] or a != atual[i]:
            continue
        vivo[i] = 0
        p, q = ant[i], pro[i]
        pro[p], ant[q] = q, p
        for j in (p, q):
            if 0 < j < n - 1:
                atual[j] = max(area(j), a)
                if atual[j] < lim:
                    heapq.heappush(h, (atual[j], j))
    return [p for p, m in zip(pts, vivo) if m]


ALGORITMOS = {"dp": _dp, "vw": _vw}


def _simplifica(pts, alg, tol):
    if tol <= 0 or len(pts) <= 2:
        return pts
    fn = ALGORITMOS[alg]
    if pts[0] == pts[-1]:
        # anel sem junções: divide no vértice mais distante para não degenerar
        x0, y0 = pts[0]
        k = max(range(1, len(pts) - 1), key=lambda i: (pts[i][0] - x0) ** 2 + (pts[i][1] - y0) ** 2)
        r = fn(pts[:k + 1], tol)[:-1] + fn(pts[k:], tol)
        return r if len(r) >= 4 else pts
    return fn(pts, tol)


def _conflita(p, q, r, s):
    """Segmentos pq e rs se tocam fora de uma extremidade comum?"""
    comuns = (p == r) + (p == s) + (q == r) + (q == s)
    if comuns >= 2:
        return True
    if comuns == 1:
        o, a = (p, q) if p in (r, s) else (q, p)
        b = s if r == o else r
        ux, uy, vx, vy = a[0] - o[0], a[1] - o[1], b[0] - o[0], b[1] - o[1]
        return ux * vy - uy * vx == 0 and ux * vx + uy * vy > 0

    def lado(a, b, c):
        v = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        return (v > 0) - (v < 0)

    d1, d2, d3, d4 = lado(p, q, r), lado(p, q, s), lado(r, s, p), lado(r, s, q)
    if d1 != d2 and d3 != d4:
        return True
    return False


class Topologia:
    def __init__(self, pinos=(), fixo=None, desvio_max=INF):
        """desvio_max: maior afastamento aceito da linha original (m).
        pinos: vértices que não podem sair. fixo(v): vértice sobre a moldura do bloco."""
        self.pinos = set(pinos)
        self.desvio_max = desvio_max * M
        self.fixo = fixo or (lambda v: False)
        self.cadeias = []
        self.tol_local = None       # função(arco) -> tolerância em mm na carta, ou None

    def adiciona(self, pts, alg, tol_m, grupo, volta):
        """volta(novos_pts) recebe o resultado."""
        self.cadeias.append((pts, alg, tol_m * M, grupo, volta))

    def _juncoes(self):
        viz = {}
        for pts, *_ in self.cadeias:
            n = len(pts)
            fechado = pts[0] == pts[-1]
            if not fechado:
                viz[pts[0]] = viz[pts[-1]] = JUNCAO
            for i in range(0 if fechado else 1, n - 1):
                v = pts[i]
                a, b = pts[i - 1] if i else pts[n - 2], pts[i + 1]
                par = (a, b) if a < b else (b, a)
                antes = viz.get(v)
                if antes is None:
                    viz[v] = JUNCAO if v in self.pinos or self.fixo(v) else par
                elif antes != par:
                    viz[v] = JUNCAO
        return viz

    def resolve(self, aviso=lambda t: None, cancelado=lambda: False):
        viz = self._juncoes()
        arcos, chaves, montagem = [], {}, []

        def arco(pts, alg, tol, grupo):
            inverte = (pts[-1], pts[-2]) < (pts[0], pts[1])
            if inverte:
                pts = pts[::-1]
            k = (pts[0], pts[1], pts[-1], pts[-2], len(pts))
            i = chaves.get(k)
            if i is None:
                i = chaves[k] = len(arcos)
                arcos.append([pts, alg, tol, {grupo}, 0, None])
            else:
                a = arcos[i]
                a[3].add(grupo)
                if tol < a[2]:
                    a[2], a[1] = tol, alg
            return i, inverte

        for pts, alg, tol, grupo, volta in self.cadeias:
            if pts[0] == pts[-1]:
                cortes = [i for i in range(len(pts) - 1) if viz.get(pts[i]) == JUNCAO]
                k = cortes[0] if cortes else min(range(len(pts) - 1), key=lambda i: pts[i])
                pts = pts[k:-1] + pts[:k + 1]
            lst, ini = [], 0
            for i in range(1, len(pts)):
                if i == len(pts) - 1 or viz.get(pts[i]) == JUNCAO:
                    lst.append(arco(pts[ini:i + 1], alg, tol, grupo))
                    ini = i
            montagem.append((lst, volta))

        for a in arcos if self.tol_local else ():
            v = self.tol_local(a[0])
            if v is not None and a[2] > 0:
                a[2] = v * self.mm * M

        def calcula(a):
            pts, alg, tol, _, nivel, _ = a
            a[5] = pts if nivel >= NIVEL_MAX else _simplifica(pts, alg, tol / 2 ** nivel)
            if alg == "vw" and nivel < NIVEL_MAX and _desvio(pts, a[5]) > self.desvio_max:
                # Visvalingam controla área, não distância: aqui Douglas-Peucker dá a garantia
                a[5] = _simplifica(pts, "dp", tol / 2 ** nivel)

        for a in arcos:
            calcula(a)
        aviso(f"{len(arcos)} arcos; {sum(len(a[0]) for a in arcos)} vértices "
              f"-> {sum(len(a[5]) for a in arcos)}")

        # correção de conflitos
        mudou = set(range(len(arcos)))
        for volta_n in range(NIVEL_MAX + 1):
            if cancelado():
                return {}
            ruins = self._conflitos(arcos, mudou) | self._giros(arcos)
            # anel que perdeu área
            for lst, _ in montagem:
                if len(lst) <= 2:
                    pts = self._junta(arcos, lst)
                    if pts[0] == pts[-1] and len(set(pts)) < 3:
                        ruins.update(i for i, _ in lst)
            ruins = {i for i in ruins if arcos[i][4] < NIVEL_MAX and len(arcos[i][0]) > 2}
            if not ruins:
                break
            for i in ruins:
                arcos[i][4] += 1
                calcula(arcos[i])
            mudou = ruins
        ruins = self._conflitos(arcos, set(range(len(arcos))))
        self.conflitos = [(arcos[i][5][len(arcos[i][5]) // 2], sorted(map(str, arcos[i][3]))) for i in ruins]
        restantes = len(ruins)
        relaxados = sum(1 for a in arcos if a[4])
        for lst, volta in montagem:
            volta(self._junta(arcos, lst))
        return {"arcos": len(arcos), "vertices_antes": sum(len(a[0]) for a in arcos),
                "vertices_depois": sum(len(a[5]) for a in arcos),
                "arcos_com_tolerancia_reduzida": relaxados,
                "arcos_com_conflito_restante": restantes,
                "deslocamento_max_m": round(max((_desvio(a[0], a[5]) for a in arcos), default=0) / M, 2)}

    @staticmethod
    def _junta(arcos, lst):
        r = []
        for i, inv in lst:
            p = arcos[i][5]
            p = p[::-1] if inv else p
            r.extend(p if not r else p[1:])
        return r

    @staticmethod
    def _giros(arcos):
        """Arcos que trocaram de ordem em torno de uma junção (um passou para o outro lado)."""
        nos = {}
        for i, a in enumerate(arcos):
            if a[3] != {None}:
                nos.setdefault(a[0][0], []).append((i, 0))
                nos.setdefault(a[0][-1], []).append((i, 1))
        ruins = set()

        def ordem(v, inc, k):
            r = []
            for i, p in inc:
                pts = arcos[i][k]
                w = pts[1] if p == 0 else pts[-2]
                r.append((math.atan2(w[1] - v[1], w[0] - v[0]), i, p))
            r = [(i, p) for _, i, p in sorted(r)]
            j = r.index(min(r))
            return r[j:] + r[:j]

        for v, inc in nos.items():
            if len(inc) >= 3 and ordem(v, inc, 0) != ordem(v, inc, 5):
                ruins.update(i for i, _ in inc)
        return ruins

    @staticmethod
    def _conflitos(arcos, alvo):
        """Arcos do conjunto alvo que conflitam com algum arco do mesmo grupo (e o par)."""
        passo = 150 * M
        ruins = set()
        celulas = {}

        def cels(p, q):
            x1, x2 = sorted((p[0] // passo, q[0] // passo))
            y1, y2 = sorted((p[1] // passo, q[1] // passo))
            if x2 - x1 <= 1 or y2 - y1 <= 1:
                for i in range(x1, x2 + 1):
                    for j in range(y1, y2 + 1):
                        yield i, j
                return
            # segmento longo e diagonal: só as células por onde ele passa
            for i in range(x1, x2 + 1):
                t = []
                for bx in (i * passo, (i + 1) * passo):
                    bx = min(max(bx, min(p[0], q[0])), max(p[0], q[0]))
                    t.append(p[1] + (q[1] - p[1]) * (bx - p[0]) / (q[0] - p[0]))
                for j in range(int(min(t) // passo), int(max(t) // passo) + 1):
                    yield i, j

        uteis = [i for i, a in enumerate(arcos) if a[3] - {None}]
        for i in uteis:
            if i in alvo:
                for p, q in zip(arcos[i][5], arcos[i][5][1:]):
                    for c in cels(p, q):
                        celulas.setdefault(c, [])
        for i in uteis:
            pts = arcos[i][5]
            for k in range(len(pts) - 1):
                for c in cels(pts[k], pts[k + 1]):
                    if c in celulas:
                        celulas[c].append((i, k, pts[k], pts[k + 1]))
        for segs in celulas.values():
            n = len(segs)
            for a in range(n):
                i, ki, p, q = segs[a]
                ia = i in alvo
                x1, x2 = (p[0], q[0]) if p[0] < q[0] else (q[0], p[0])
                y1, y2 = (p[1], q[1]) if p[1] < q[1] else (q[1], p[1])
                for b in range(a + 1, n):
                    j, kj, r, s = segs[b]
                    if not (ia or j in alvo) or (i in ruins and j in ruins):
                        continue
                    if (r[0] < x1 and s[0] < x1) or (r[0] > x2 and s[0] > x2) or \
                       (r[1] < y1 and s[1] < y1) or (r[1] > y2 and s[1] > y2):
                        continue
                    if i != j and not ((arcos[i][3] & arcos[j][3]) - {None}):
                        continue
                    if i == j and ki == kj:
                        continue
                    if _conflita(p, q, r, s):
                        ruins.add(i)
                        ruins.add(j)
        return ruins


def _desvio(orig, simp):
    """Maior distância de um vértice original à linha simplificada (mm), arco a arco."""
    if len(orig) == len(simp):
        return 0
    pior, k = 0.0, 0
    pos = {}
    for i, p in enumerate(orig):
        pos.setdefault(p, []).append(i)
    ini = 0
    for a, b in zip(simp, simp[1:]):
        fim = next((i for i in pos[b] if i > ini), None)
        if fim is None:
            return pior
        dx, dy = b[0] - a[0], b[1] - a[1]
        l2 = dx * dx + dy * dy
        for i in range(ini + 1, fim):
            px, py = orig[i][0] - a[0], orig[i][1] - a[1]
            t = 0 if not l2 else min(1, max(0, (px * dx + py * dy) / l2))
            pior = max(pior, math.hypot(px - t * dx, py - t * dy))
        ini = fim
    return pior
