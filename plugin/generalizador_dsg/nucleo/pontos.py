"""Seleção de pontos: prioridade, distância mínima e pontos cotados."""
from .base import Grade, M


def rarefaz(pontos, prioridade, dist, bloqueios=(), raio=None):
    """Mantém os mais importantes e descarta quem fica a menos de dist(f) metros de um mantido.

    raio: vizinhança em que se mede a densidade; por padrão, a maior distância.
    bloqueios: [(ponto mm, raio m)] já ocupados por outros símbolos.
    Entre pontos de mesma prioridade, entram antes os de vizinhança mais densa, o que
    preserva o desenho dos agrupamentos em vez de esvaziar o centro deles.
    """
    if not pontos:
        return [], []
    # não depende das distâncias locais: mudar a regra em um canto não reordena o resto da carta
    dmax = raio or max(dist(f) for f in pontos) or 1
    todos = Grade(dmax * M)
    for f in pontos:
        todos.poe(f.c, 1)
    dens = [sum(1 for _ in todos.perto(f.c, dmax * M)) for f in pontos]
    ocup = Grade(dmax * M)
    for p, r in bloqueios:
        ocup.poe(p, r)
    fica, fora = [], []
    for i in sorted(range(len(pontos)), key=lambda i: (-prioridade(pontos[i]), -dens[i], pontos[i].c)):
        f = pontos[i]
        d = dist(f)
        if d > 0 and next(ocup.perto(f.c, d * M), None) is not None:
            fora.append(f)
        else:
            fica.append(f)
            ocup.poe(f.c, 1)
    return fica, fora


def junta_homonimos(pontos, nome, dist):
    """Pontos de mesma camada e mesmo nome a menos de dist metros viram um só."""
    grupos, fica, fora = {}, [], []
    for f in pontos:
        n = nome(f)
        if n is None:
            fica.append(f)
        else:
            grupos.setdefault((f.camada, str(n)), []).append(f)
    for fs in grupos.values():
        restam = list(fs)
        while restam:
            # o representante é o mais central entre os que ainda restam
            def soma(f):
                return sum(min((f.c[0] - g.c[0]) ** 2 + (f.c[1] - g.c[1]) ** 2, (dist * M) ** 2) for g in restam)
            c = min(restam, key=lambda f: (soma(f), f.c))
            fica.append(c)
            prox = []
            for g in restam:
                if g is c:
                    continue
                d2 = (g.c[0] - c.c[0]) ** 2 + (g.c[1] - c.c[1]) ** 2
                (fora if d2 <= (dist * M) ** 2 else prox).append(g)
            restam = prox
    return fica, fora


def pontos_cotados(pontos, cota, quadricula, dist, comprovado):
    """Topos e fundos locais primeiro; depois um por quadrícula sem representante."""
    ok = [f for f in pontos if cota(f) is not None]
    g = Grade(quadricula * M)
    for f in ok:
        g.poe(f.c, cota(f))
    pr = {}
    for f in ok:
        v = [c for _, c in g.perto(f.c, quadricula * M)]
        z = cota(f)
        pr[id(f)] = 4 if comprovado(f) else 3 if z >= max(v) else 2 if z <= min(v) else 1
    if ok:
        pr[id(max(ok, key=cota))] = 5
    fica, fora = [], []
    ocup, cel = Grade(quadricula * M), set()
    for f in sorted(ok, key=lambda f: (-pr[id(f)], -cota(f), f.c)):
        k = (f.c[0] // (quadricula * M), f.c[1] // (quadricula * M))
        perto = next(ocup.perto(f.c, dist * M), None) is not None
        if pr[id(f)] < 4 and (perto or (pr[id(f)] < 2 and k in cel)):
            fora.append(f)
            continue
        fica.append(f)
        cel.add(k)
        ocup.poe(f.c, 1)
    return fica, fora + [f for f in pontos if cota(f) is None]
