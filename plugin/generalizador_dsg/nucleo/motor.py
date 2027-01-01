"""Orquestra a generalização de um bloco de folhas."""
import math
import os
import re
import time
from collections import Counter, defaultdict

from qgis.core import QgsGeometry, QgsPointXY, QgsRectangle, QgsSpatialIndex

from . import cobertura as cob
from . import folhas, pontos, rede, relatorio
from .apontar import Apontadas, ponto_de
from .base import (Feicao, Grade, M, ProjecaoLocal, area_poligono, bbox, geom_de, casa, chave_atributos,
                   comprimento, geom, limpa_anel, partes, valor)
from .dados import Dados, grava_camada
from .regras import Regras, equidistancia
from .topologia import Topologia

VERSAO = "0.8.0"
PASSAGENS = ((25000, 50000), (50000, 100000))   # 1:250.000 desabilitada até ser testada


class Cancelado(Exception):
    pass


class Motor:
    def __init__(self, dados, regras, aviso=print, progresso=lambda p: None, cancelado=lambda: False, correcoes=()):
        self.dd, self.r, self.correcoes = dados, regras, correcoes
        self.retiradas = []                 # o que saiu e por quê, para consulta e correção
        self.sep = {}
        self.aviso, self._prog, self._canc = aviso, progresso, cancelado
        self.log = defaultdict(Counter)     # camada -> motivo -> quantidade
        self.pend = []                      # (tipo, descrição, ponto mm)
        self.info = {}
        self.tempos = {}
        self.ign = {c.lower() for c in regras["gerais"]["campos_ignorados_na_fusao"]}

    # ---------------------------------------------------------------- utilidades
    def etapa(self, nome, pct):
        if self._canc():
            raise Cancelado()
        t = time.time()
        if getattr(self, "_et", None):
            self.tempos[self._et[0]] = round(t - self._et[1], 1)
        self._et = (nome, t)
        self._prog(pct)
        if nome:
            self.aviso(nome)

    def sai(self, fs, motivo):
        for f in fs:
            self.log[f.camada][motivo] += 1
            p = ponto_de(f).asPoint()
            med = 0 if f.tipo == "P" else comprimento(f.c) if f.tipo == "L" else area_poligono(f.c)
            self.retiradas.append(Feicao("retiradas_p", {
                "classe": f.camada, "nome": valor(f, "nome"), "motivo": motivo, "medida": round(med, 1)},
                "P", (round(p.x() * M), round(p.y() * M))))

    # ---------------------------------------------------------------- correções apontadas
    def manter(self, fs, usa=True):
        """Teste: a feição foi apontada para ficar."""
        ids = self.ap.acha("manter", fs)
        if usa:
            for c in ids.values():
                self.ap.nota(c["id"], "mantida")
        return lambda f: id(f) in ids

    def volta(self, fica, fora):
        """Devolve a fica o que saiu mas foi apontado para ficar."""
        if not fora or not self.ap.poracao.get("manter"):
            return fica, fora
        m = self.manter(fica + fora)
        return fica + [f for f in fora if m(f)], [f for f in fora if not m(f)]

    def minimo(self, f, k):
        """Mínimo da classe (mm ou mm²) no lugar da feição."""
        return self.ap.regra("minimos." + k, f, self.r.minimo(f.camada).get(k) or 0)

    def retira_apontadas(self):
        """Pontos, linhas e áreas soltas apontados para sair. Redes e cobertura saem nas suas etapas."""
        r = self.r
        outras = (r["drenagem"]["camadas"] + r["viario"]["camadas"] + r["cobertura"]["agua"]
                  + r["cobertura"]["urbana"] + r["cobertura"]["demais"])
        ids = self.ap.acha("retirar", [f for f in self.fs if not r.casa(f.camada, outras)])
        fora = self.tira(lambda f: id(f) in ids)
        for f in fora:
            self.ap.nota(ids[id(f)]["id"], "retirada")
        self.sai(fora, "retirada por correção")

    def nota(self, tipo, texto, pt):
        self.pend.append((tipo, texto, pt))

    def tira(self, teste):
        a = [f for f in self.fs if teste(f)]
        ids = {id(f) for f in a}
        self.fs = [f for f in self.fs if id(f) not in ids]
        return a

    def chave(self, f):
        return (f.camada,) + chave_atributos(f, self.ign)

    def chave_vizinha(self, f):
        """Polígonos vizinhos de cobertura com a mesma chave viram um só."""
        for u in self.r["cobertura"]["uniao_vizinhas"]:
            if self.r.casa(f.camada, u["camadas"]):
                if "separa" in u:
                    return self.sep.get(id(f), ()) + (f.camada,) + tuple(str(valor(f, c)) for c in u["separa"])
                return self.sep.get(id(f), ()) + (f.camada,) + chave_atributos(f, self.ign | set(u["ignora"]))
        return self.sep.get(id(f), ()) + self.chave(f)

    def _separa(self, fs):
        ids = self.ap.acha("separar", fs)
        for c in ids.values():
            self.ap.nota(c["id"], "separada")
        self.sep = {k: (("correcao", c["id"]),) for k, c in ids.items()}

    # ---------------------------------------------------------------- preparação
    def prepara(self):
        cx = list(self.dd.caixas.values())
        if not cx:
            raise ValueError("Nenhuma feição lida. Confira a pasta e os nomes das camadas EDGV.")
        o, d = self.r.origem, self.r.destino
        self.fol_o = sorted({c for b in cx for c in folhas.celulas(*b, o)})
        if not self.fol_o:
            raise ValueError("Os dados não cobrem nenhuma folha inteira na escala de origem.")
        self.bloco = (min(c[0] for c in self.fol_o), min(c[1] for c in self.fol_o),
                      max(c[2] for c in self.fol_o), max(c[3] for c in self.fol_o))
        # folhas de destino: as que contêm o centro de alguma folha de origem
        dx, dy = folhas.TAMANHO[d]
        self.fol_d = {}
        for c in self.fol_o:
            mx, my = (c[0] + c[2]) / 2, (c[1] + c[3]) / 2
            x0, y0 = math.floor((mx + 180) / dx) * dx - 180, math.floor((my + 90) / dy) * dy - 90
            self.fol_d.setdefault((x0, y0, x0 + dx, y0 + dy), []).append(c)
        p = self.proj = ProjecaoLocal(*self.bloco)
        lons = {v for c in list(self.fol_o) + list(self.fol_d) for v in (c[0], c[2])}
        lats = {v for c in list(self.fol_o) + list(self.fol_d) for v in (c[1], c[3])}
        p.fixar_molduras(lons, lats)
        ox = {round((v - p.lon0) * p.kx) for v in lons}
        oy = {round((v - p.lat0) * p.ky) for v in lats}
        b0, b1 = p.ida(*self.bloco[:2]), p.ida(*self.bloco[2:])
        self.bmm = (*b0, *b1)
        self.cost_x = sorted(v for v in ox if b0[0] < v < b1[0])
        self.cost_y = sorted(v for v in oy if b0[1] < v < b1[1])
        self.limites = self._limites()
        self.tol_moldura = int(self.r["gerais"]["ajuste_entre_folhas_m"] * M)
        self.ap = Apontadas(self.correcoes, p, self.bloco, o, d)
        self.fs, corr = self.dd.feicoes(p)
        self.info["geometrias_corrigidas_na_leitura"] = corr
        nesp = (dx * dy) / (folhas.TAMANHO[o][0] * folhas.TAMANHO[o][1])
        for c, orig in self.fol_d.items():
            if len(orig) < nesp:
                self.aviso(f"Atenção: folha {folhas.nomes((c[0]+c[2])/2, (c[1]+c[3])/2, d)} "
                           f"tem só {len(orig)} de {nesp:.0f} folhas de origem.")
        for f in self.fs:
            self.log[f.camada]["entrada"] += 1

    def _limites(self):
        """Lados das folhas de destino e limites dos dados (onde falta folha de origem vizinha)."""
        lados = set()
        for c in self.fol_d:
            a, b = self.proj.ida(c[0], c[1]), self.proj.ida(c[2], c[3])
            lados |= {(a[0], a[1], a[0], b[1]), (b[0], a[1], b[0], b[1]),
                      (a[0], a[1], b[0], a[1]), (a[0], b[1], b[0], b[1])}
        cel = [self.proj.ida(c[0], c[1]) + self.proj.ida(c[2], c[3]) for c in self.fol_o]
        tem = lambda x, y: any(o[0] < x < o[2] and o[1] < y < o[3] for o in cel)
        for x0, y0, x1, y1 in cel:
            mx, my = (x0 + x1) // 2, (y0 + y1) // 2
            for lado, x, y in (((x0, y0, x0, y1), x0 - M, my), ((x1, y0, x1, y1), x1 + M, my),
                               ((x0, y0, x1, y0), mx, y0 - M), ((x0, y1, x1, y1), mx, y1 + M)):
                if not tem(x, y):
                    lados.add(lado)
        return sorted(lados)

    def toca_moldura(self, f, folga=0):
        """Linha ou área que chega à moldura de uma folha: continua na carta vizinha e não pode sumir."""
        if f.tipo == "P" or not self.r["gerais"]["manter_na_moldura"]:
            return False
        x0, y0, x1, y1 = bbox(f)
        t = self.tol_moldura + folga
        return any(x0 - t <= c and x1 + t >= a and y0 - t <= d and y1 + t >= b for a, b, c, d in self.limites)

    def na_moldura(self, v):
        x0, y0, x1, y1 = self.bmm
        return v[0] <= x0 + 1 or v[0] >= x1 - 1 or v[1] <= y0 + 1 or v[1] >= y1 - 1

    def na_costura(self, v, tol=20):
        return any(abs(v[0] - x) <= tol for x in self.cost_x) or any(abs(v[1] - y) <= tol for y in self.cost_y)

    # ---------------------------------------------------------------- execução
    def executa(self):
        t0 = time.time()
        self.etapa("Preparando o bloco de folhas", 2)
        self.prepara()
        r = self.r
        self.entrada_resumo = relatorio.resumo(self.fs, self)
        self.etapa("Retirando classes não previstas na escala de destino", 8)
        prev = lambda f: r.prevista(f.camada) and not r.casa(f.camada, r["eliminar_camadas"])
        manter = self.manter([f for f in self.fs if not prev(f)])
        self.sai(self.tira(lambda f: not prev(f) and not manter(f)), "classe não prevista na escala (ET-ADGV)")
        self.etapa("Unindo as folhas de origem", 10)
        self.une_folhas()
        self.etapa("Cobertura do solo e massas d'água", 20)
        self.cobertura()
        self.so_onde_falta_referencia()
        self.etapa("Drenagem", 40)
        self.drenagem()
        self.etapa("Malha viária", 48)
        self.viario()
        self.dependentes()
        self.etapa("Relevo", 60)
        self.curvas()
        self.cotados()
        self.etapa("Áreas isoladas, edificações e outros pontos", 65)
        self.areas()
        self.edificacoes()
        self.pontos()
        self.linhas_curtas()
        self.retira_apontadas()
        self.etapa("Simplificação topológica", 72)
        self.simplifica()
        for f in self.fs:
            for c in list(f.atr):
                if c.lower() in r["gerais"]["campos_limpos"]:
                    f.atr[c] = None
        self.etapa(None, 90)
        self.info["tempo_generalizacao_s"] = round(time.time() - t0, 1)
        return self.fs

    # ---------------------------------------------------------------- união das folhas
    def une_folhas(self):
        tol = int(self.r["gerais"]["ajuste_entre_folhas_m"] * M)
        porcam = defaultdict(list)
        for f in self.fs:
            porcam[f.camada].append(f)
        novo, ligadas, sempar = [], 0, Counter()
        cobs = self.r["cobertura"]["agua"] + self.r["cobertura"]["urbana"] + self.r["cobertura"]["demais"]
        for cam, fs in porcam.items():
            t = fs[0].tipo
            if t == "L":
                n, sp = rede.ajusta_pontas(fs, tol, self.na_costura)
                ligadas += n
                for v in sp:
                    sempar[cam] += 1
                    self.nota("ligação entre folhas", f"{cam}: linha termina na divisa sem continuação", v)
                # aqui só emenda o que foi cortado na divisa; a rede é emendada depois
                nos = [v for f in fs for v in (f.c[0], f.c[-1]) if not self.na_costura(v)]
                m = rede.emenda(fs, self.chave, nos, orientada=self.r.casa(cam, self.r["drenagem"]["camadas"]))
                self.log[cam]["emendada entre folhas"] += len(fs) - len(m)
                novo += m
            elif t == "A" and not self.r.casa(cam, cobs):
                self._costura_divisa(fs)
                fu = cob.Fusao(fs)
                self.log[cam]["emendada entre folhas"] += len(fu.iguais(self.chave))
                novo += fu.resultado()
            else:
                novo += fs
        self.fs = novo
        self._une_obras()
        self.info["pontas_ligadas_entre_folhas"] = ligadas
        self.info["pontas_sem_continuacao_entre_folhas"] = dict(sempar)

    def _une_obras(self):
        """Ponte ou túnel em trechos seguidos, com o nome por extenso num e abreviado noutro, vira um só."""
        c = self.r["obras_continuas"]
        palavras = lambda f: set(str(valor(f, "nome") or "").casefold().split())
        porcam = defaultdict(list)
        for f in self.tira(lambda f: f.tipo == "L" and self.r.casa(f.camada, c["camadas"])):
            porcam[f.camada].append(f)
        for cam, fs in porcam.items():
            resto = lambda f: chave_atributos(f, self.ign | {"nome"})
            mudou = True
            while mudou:
                mudou = False
                for inc in rede.incidencia(fs).values():
                    if len(inc) != 2:
                        continue
                    a, b = sorted((fs[i[0]] for i in inc), key=lambda f: len(palavras(f)))
                    if palavras(a) and palavras(a) < palavras(b) and resto(a) == resto(b):
                        k = next(k for k in a.atr if k.lower() == "nome")
                        a.atr[k] = valor(b, "nome")
                        mudou = True
            m = rede.emenda(fs, self.chave)
            if len(m) < len(fs):
                self.log[cam]["trechos seguidos da mesma obra unidos"] += len(fs) - len(m)
            self.fs += m

    def _costura_divisa(self, fs):
        # só as arestas sobre a divisa interessam: as demais bordas são livres
        cob.costura(fs, lambda v: not self.na_costura(v))

    # ---------------------------------------------------------------- cobertura
    def cobertura(self):
        r, c = self.r, self.r["cobertura"]
        agua = lambda f: f.camada is not None and r.casa(f.camada, c["agua"])
        urb = lambda f: f.camada is not None and r.casa(f.camada, c["urbana"])
        todas = c["agua"] + c["urbana"] + c["demais"]
        fs = self.tira(lambda f: f.tipo == "A" and r.casa(f.camada, todas))
        self.agua_orig = [f.copia() for f in fs if agua(f)]
        if not fs:
            self.info["cobertura"] = "ausente"
            return
        margens = [v for f in self.fs if f.tipo == "L" and r.casa(f.camada, r["drenagem"]["camadas"])
                   for v in (f.c[0], f.c[-1])]
        soltas0 = cob.costura(fs, self.na_moldura, extras=margens)
        self._separa(fs)
        fu = cob.Fusao(fs)
        for f in fu.iguais(self.chave_vizinha):
            self.log[f.camada]["unida à vizinha da mesma classe"] += 1
        fs = fu.resultado()
        antes = Counter(f.camada for f in fs)
        # rios estreitos passam a ser só linha
        eixos = [f for f in self.fs if f.tipo == "L" and r.casa(f.camada, r["drenagem"]["camadas"])]
        larg = r.m(r.tab["massa_dagua"]["larg_min_mm"])
        # faixa que corre ao longo da moldura só parece estreita porque a folha a cortou
        lados = QgsGeometry.unaryUnion([geom_de("L", [(a, b), (x, y)]) for a, b, x, y in self.limites])
        ficam = [p for c in self.ap.poracao.get("manter", ()) if any(r.casa(k, r["cobertura"]["agua"]) for k in c["classes"])
                 for p in c["pts"] + ([c["area"]] if c["area"] is not None else [])]
        cortada = lambda g: r["gerais"]["manter_na_moldura"] and g.buffer(.01, 2).intersection(lados).length() > larg \
            or any(g.distance(p) <= self.ap.tol for p in ficam)
        fs, colap, sem_eixo = cob.colapsa_estreitos(
            fs, agua, larg, r.m(c["faixa_estreita_comp_min_mm"]), eixos, cortada)
        for g in sem_eixo:
            p = g.pointOnSurface().asPoint()
            self.nota("água estreita sem eixo", f"trecho de massa d'água com menos de {larg:.0f} m sem linha "
                      "de drenagem; mantido como área", (round(p.x() * M), round(p.y() * M)))
        cob.costura(fs, self.na_moldura)
        # áreas edificadas próximas
        d = r.m(c["urbana_fechamento_mm"]) / 2
        pequena = lambda f: f.camada is not None and area_poligono(f.c) < \
            (r.minimo(f.camada).get("area_min_mm2") or 0) * r.mm2 and self.toca_moldura(f)
        self._separa(fs)
        fs, ganho = cob.fecha_vazios(fs, urb, lambda f: agua(f) or pequena(f), d,
                                     lambda f: self.sep.get(id(f), ()) + self.chave(f))
        fs = self._aproxima_urbanas(fs, urb, agua)
        soltas = cob.costura(fs, self.na_moldura)
        self._separa(fs)
        fu = cob.Fusao(fs)
        fu.iguais(lambda f: None if f.camada is None else self.chave_vizinha(f))
        self._une_apontadas(fu)
        af = c["afinidade"]
        grupo = {n: i for i, g in enumerate(af["grupos"]) for n in g}

        def afinidade(f, g):
            if g.camada is None:
                return 0.0001 if f.camada is None else 0
            if agua(g):
                return af["recebe_agua"]
            p = af["outro_grupo"]
            if f.camada == g.camada:
                p = af["mesma_classe"]
            elif f.camada in grupo and grupo[f.camada] == grupo.get(g.camada, -1):
                p = af["mesmo_grupo"]
            return p * (af["recebe_urbana"] if urb(g) and not urb(f) else 1)

        def minimo(f):
            if f.camada is None:
                return cob.INF
            return self.minimo(f, "area_min_mm2") * r.mm2

        # água mais estreita que o mínimo, sem relação com eixo: lagoa pequena
        # some. A que toca outra água de verdade continua com ela.
        for i, f in enumerate(fu.f):
            if fu.pai[i] == i and agua(f):
                g = QgsGeometry.unaryUnion([geom(fu.f[k]) for k in fu.membros[i]])
                if g.buffer(-larg / 2, 4).isEmpty():
                    vz = [j for j in fu.viz[i] if agua(fu.f[j])]
                    if not vz:
                        f.marca = "estreita"
        borda = set()      # polígonos que chegam à moldura ficam com qualquer tamanho
        sair, recebe, usadas = set(), {}, set()
        lim = lambda f: cob.INF if id(f) in sair else 0 if id(f) in borda else cob.INF if f.marca == "estreita" else minimo(f)
        # a vegetação de uma ilha que fica na carta não vira água: ou passa a outra mancha da ilha, ou fica como está
        guardada = set()
        proibe = lambda f, g: id(f) in guardada and id(f) not in sair and g.camada is not None and agua(g)
        afim = lambda f, g: 0 if proibe(f, g) else afinidade(f, g) * (1e6 if g.camada and recebe.get(id(f)) == g.camada else 1)
        # a fusão pode deixar um pedaço ligado só por um vértice, que vira polígono próprio:
        # por isso repete até não sobrar nada abaixo do mínimo
        for _ in range(5):
            borda = {id(fu.f[i]) for i, ms in enumerate(fu.membros) if fu.pai[i] == i and fu.f[i].camada
                     and any(fu.f[k].camada and fu.f[k].marca != "resto" and self.toca_moldura(fu.f[k]) for k in ms)}
            fica = {**self.ap.acha("manter", fu.f), **self.ap.acha("separar", fu.f)}
            tirar = self.ap.acha("retirar", fu.f, usadas)       # uma vez só: depois o ponto cai no vizinho
            usadas |= {c["id"] for c in tirar.values()}
            ilhadas = {id(f) for f in self.em_ilha([f for f in fu.f if f.camada and not agua(f)])}
            guardada.clear()
            guardada.update(id(fu.f[i]) for i, ms in enumerate(fu.membros) if any(id(fu.f[k]) in ilhadas for k in ms))
            sair.clear()
            for i, ms in enumerate(fu.membros):
                for k in ms:
                    q = fu.f[k]
                    if id(q) in fica:
                        borda.add(id(fu.f[i]))
                        self.ap.nota(fica[id(q)]["id"], "mantida")
                    if id(q) in tirar:
                        sair.add(id(fu.f[i]))
                        recebe[id(fu.f[i])] = tirar[id(q)]["valor"]
                        self.ap.nota(tirar[id(q)]["id"], "retirada")
            fora = fu.elimina(lim, afim)
            for i, j, a in fora:
                if fu.f[i].camada:
                    self.sai([fu.f[i]], "retirada por correção" if id(fu.f[i]) in sair else
                             "área absorvida pelo vizinho (abaixo do mínimo)")
            self._separa(fu.f)
            fu.iguais(lambda f: None if f.camada is None else self.chave_vizinha(f))
            fs = cob.desvira(fu.resultado())
            if not fora:
                break
            fu = cob.Fusao(fs)
        if self.ap.poracao.get("unir"):
            fu = cob.Fusao(fs)
            if self._une_apontadas(fu, True):
                fs = cob.desvira(fu.resultado())
        for f in fs:
            f.marca = None
            if f.camada is None:
                p = geom(f).pointOnSurface().asPoint()
                self.nota("cobertura sem classe", "pedaço sem vizinho para absorver",
                          (round(p.x() * M), round(p.y() * M)))
        fs = [f for f in fs if f.camada]
        self.agua = [f for f in fs if agua(f)]
        self.urbana = [f for f in fs if urb(f)]
        self.fs += fs
        self.info["cobertura"] = {
            "poligonos_apos_unir_folhas": dict(antes), "arestas_sem_par_na_entrada": soltas0,
            "arestas_sem_par_apos_edicao": soltas, "rio_estreito_convertido_em_linha_km": round(colap / 1000, 2),
            "area_edificada_acrescida_km2": round(ganho / 1e6, 3)}

    def em_ilha(self, fs):
        """Polígonos que ficam sobre uma ilha que continua na carta."""
        r = self.r
        cs = r["cobertura"]["ilhas"]
        ilhas = [f for f in self.fs if f.tipo == "A" and r.casa(f.camada, cs)]
        if not ilhas or not fs:
            return []
        fica, sai = self.manter(ilhas, False), self.ap.acha("retirar", ilhas)
        ilhas = [f for f in ilhas if id(f) not in sai and (
            area_poligono(f.c) >= self.minimo(f, "area_min_mm2") * r.mm2 or self.toca_moldura(f) or fica(f))]
        idx, gs = self._indice(ilhas)
        ok = []
        for f in fs:
            p = ponto_de(f)
            if any(gs[i].contains(p) for i in idx.intersects(p.boundingBox().buffered(.01))):
                ok.append(f)
        return ok

    def _aproxima_urbanas(self, fs, urb, agua):
        """Manchas urbanas apontadas para unir e separadas por uma faixa: a faixa entre elas é preenchida."""
        r = self.r
        for c in self.ap.poracao.get("unir", ()):
            alvo = [f for f in self.ap.alcanca(c, fs) if urb(f)]
            if len(alvo) < 2:
                continue
            ids = {id(f) for f in alvo}
            gs = [geom(f) for f in alvo]
            d = max(min(g.distance(h) for h in gs if h is not g) for g in gs)
            if d < .01:
                continue
            if d > r.m(4):
                self.ap.nota(c["id"], f"não uniu: as manchas estão a {d:.0f} m uma da outra (limite {r.m(4):.0f} m)")
                continue
            fs, _ = cob.fecha_vazios(fs, lambda f: id(f) in ids, agua, d / 2 + r.m(.2), lambda f: 0)
            self.ap.nota(c["id"], f"unida, preenchendo a faixa de {d:.0f} m entre as manchas")
        return fs

    def _une_apontadas(self, fu, fim=False):
        """Junta polígonos vizinhos apontados, mesmo com atributos diferentes. Valem os atributos do maior."""
        n = 0
        dono = {id(fu.f[k]): i for i, ms in enumerate(fu.membros) for k in ms}
        for c in self.ap.poracao.get("unir", ()):
            alvo = sorted({dono[id(f)] for f in self.ap.alcanca(c, fu.f)}, key=lambda i: (-fu.area[i], i))
            if not alvo:
                if fim:
                    self.ap.nota(c["id"], "não uniu: nenhum polígono desta classe no lugar marcado")
                continue
            if len(alvo) == 1 and fim and not self.ap.feito[c["id"]]:
                self.ap.nota(c["id"], "não uniu: os pontos caem no mesmo polígono")
            j, resto, andou = alvo[0], alvo[1:], True
            while resto and andou:
                andou = False
                for i in list(resto):
                    if i in fu.viz[j]:
                        for k in fu.membros[i]:
                            dono[id(fu.f[k])] = j
                        fu.une(i, j)
                        resto.remove(i)
                        n, andou = n + 1, True
                        self.ap.nota(c["id"], "unida")
            if fim and resto:
                self.ap.nota(c["id"], "não uniu tudo: os polígonos marcados não se encostam na carta generalizada")
        return n

    # ---------------------------------------------------------------- drenagem
    def _indice(self, fs):
        idx, gs = QgsSpatialIndex(), []
        for i, f in enumerate(fs):
            g = geom(f)
            gs.append(g)
            idx.addFeature(i, g.boundingBox())
        return idx, gs

    def drenagem(self):
        r, c = self.r, self.r["drenagem"]
        fs = self.tira(lambda f: f.tipo == "L" and r.casa(f.camada, c["camadas"]))
        self.dren_fora = []
        if not fs:
            return
        fs = rede.segmenta(fs)
        ag = getattr(self, "agua", [])
        idx, gs = self._indice(ag)
        # corta a drenagem na margem que restou, e cria o vértice comum na margem
        bordas = {v for f in ag for a in f.c for v in a}
        novo, novos_nos = [], []
        for f in fs:
            g = geom(f)
            cor = set()
            for i in idx.intersects(g.boundingBox()):
                if not gs[i].intersects(g):
                    continue
                x = g.intersection(QgsGeometry(gs[i].constGet().boundary()))
                cor.update(tuple(p) for p in partes(x, "P"))
                cor.update(e for q in partes(x, "L") for e in (q[0], q[-1]))
            partes_f = self._corta(f.c, cor)
            novos_nos += [v for q in partes_f for v in (q[0], q[-1])]
            novo += [f.copia(c=q) for q in partes_f]
        fs = novo
        if ag:
            alvo = [f for f in self.fs if f.tipo == "A" and r.casa(
                f.camada, r["cobertura"]["agua"] + r["cobertura"]["urbana"] + r["cobertura"]["demais"])]
            self._vertices_na_borda(alvo, [v for v in novos_nos if v not in bordas])

        def dentro(f):
            m = geom(f).interpolate(comprimento(f.c) / 2)
            return any(gs[i].contains(m) for i in idx.intersects(m.boundingBox().buffered(.01)))
        dentro_ids = {id(f) for f in fs if ag and dentro(f)}
        obras = [f for f in self.fs if r.casa(f.camada, c["obras_que_protegem"])]
        oi, og = self._indice(obras)

        manter = self.manter(fs)

        def protegido(f):
            if self.toca_moldura(f) or manter(f):
                return True
            if not obras:
                return False
            g = geom(f)
            return any(og[i].distance(g) < 1 for i in oi.intersects(g.boundingBox().buffered(1)))
        lim = lambda f: r.m(self.minimo(f, "comp_min_mm"))
        # na água e na moldura é normal dois cursos terminarem no mesmo ponto
        molhados = {v for f in fs if id(f) in dentro_ids for v in (f.c[0], f.c[-1])} | {v for f in ag for a in f.c for v in a}
        for v in rede.sentido_suspeito(fs, lambda v: v in molhados or self.na_moldura(v)):
            self.nota("sentido da drenagem", "só chegam ou só saem trechos neste ponto: algum foi digitalizado contra a corrente", v)
        fica, fora, ciclo = rede.poda_drenagem(
            fs, lim, lambda f: id(f) in dentro_ids, self.na_moldura, lambda f: valor(f, c["nome"]), protegido)
        for v, n in rede.partidas(fs, fica):
            self.nota("drenagem partida", f"a retirada de trechos curtos dividiu esta rede em {n} pedaços; confira o sentido dos trechos", v)
        self.sai(fora, "afluente abaixo do comprimento mínimo")
        fica, tirados = self._retira_curso(fica)
        fora += tirados
        self.dren_fora = fora
        self.info["drenagem"] = {"trechos_em_ciclo_mantidos": ciclo, "comprimento_minimo_m": r.m(r.minimo(fs[0].camada).get("comp_min_mm") or 0)}
        # emenda, sem passar por cima da margem; campo de situação da EDGV Topo é refeito
        nos_margem = set()
        for f in fica:
            f.marca = id(f) in dentro_ids
            for k in f.atr:
                if k.lower() == "situacao_em_poligono" and not f.marca:
                    f.atr[k] = 1
        for no, inc in rede.incidencia(fica).items():
            if len({fica[i].marca for i, _ in inc}) > 1:
                nos_margem.add(no)
        m = rede.emenda(fica, self.chave, nos_margem, orientada=True)
        self.log[fs[0].camada]["emendada (mesmo curso)"] += len(fica) - len(m)
        self.fs += m
        self.dren = m

    def _retira_curso(self, fs):
        """Tira o trecho apontado, entre confluências, e o que corre para ele."""
        ids = self.ap.acha("retirar", fs)
        if not ids:
            return fs, []
        chega, sai = defaultdict(list), defaultdict(list)
        for f in fs:
            chega[f.c[-1]].append(f)
            sai[f.c[0]].append(f)
        some = {}
        for f in fs:
            if id(f) not in ids:
                continue
            c = ids[id(f)]
            fila = [f]
            v = f
            while c["area"] is None and len(sai[v.c[-1]]) == 1 and len(chega[v.c[-1]]) == 1 and sai[v.c[-1]][0] not in fila:
                v = sai[v.c[-1]][0]
                fila.append(v)
            km = 0
            while fila:
                v = fila.pop()
                if id(v) in some:
                    continue
                some[id(v)] = v
                km += comprimento(v.c) / 1000
                if all(id(q) in some for q in sai[v.c[0]]):
                    fila += chega[v.c[0]]
            self.ap.nota(c["id"], f"retirada com o que corre para ela ({km:.1f} km)")
        fora = list(some.values())
        self.sai(fora, "retirada por correção")
        return [f for f in fs if id(f) not in some], fora

    def _corta(self, pts, cortes):
        """Divide a linha nos pontos dados (que podem estar no meio de um segmento)."""
        if not cortes:
            return [pts]
        r, atual = [], [pts[0]]
        for p, q in zip(pts, pts[1:]):
            l2 = (q[0] - p[0]) ** 2 + (q[1] - p[1]) ** 2
            no = []
            for v in cortes:
                if v == p or v == q:
                    continue
                t = (v[0] - p[0]) * (q[0] - p[0]) + (v[1] - p[1]) * (q[1] - p[1])
                x = (v[0] - p[0]) * (q[1] - p[1]) - (v[1] - p[1]) * (q[0] - p[0])
                if 0 < t < l2 and x * x <= 9 * l2:
                    no.append((t, v))
            for _, v in sorted(no):
                atual.append(v)
                r.append(atual)
                atual = [v]
            atual.append(q)
            if q in cortes:
                r.append(atual)
                atual = [q]
        if len(atual) > 1:
            r.append(atual)
        return [a for a in r if len(a) > 1]

    def _vertices_na_borda(self, fs, pts, tol=4):
        """Insere na cobertura os pontos que caem sobre arestas dela."""
        if not pts:
            return
        g = Grade(50 * M)
        for v in set(pts):
            g.poe(v, v)
        sobre = {}
        for f in fs:
            for a in f.c:
                for p, q in zip(a, a[1:]):
                    k = (p, q) if p < q else (q, p)
                    if k in sobre:
                        continue
                    l2 = (q[0] - p[0]) ** 2 + (q[1] - p[1]) ** 2
                    ach = set()
                    for i in range((min(p[0], q[0]) - tol) // g.p, (max(p[0], q[0]) + tol) // g.p + 1):
                        for j in range((min(p[1], q[1]) - tol) // g.p, (max(p[1], q[1]) + tol) // g.p + 1):
                            for v, _ in g.d.get((i, j), ()):
                                t = (v[0] - p[0]) * (q[0] - p[0]) + (v[1] - p[1]) * (q[1] - p[1])
                                x = (v[0] - p[0]) * (q[1] - p[1]) - (v[1] - p[1]) * (q[0] - p[0])
                                if 0 < t < l2 and x * x <= tol * tol * l2:
                                    ach.add(v)
                    sobre[k] = ach
        for f in fs:
            f.c = [limpa_anel(cob._insere(a, sobre)) for a in f.c]

    # ---------------------------------------------------------------- vias
    def _peso(self, f):
        for p in self.r["viario"]["pesos"]:
            if self.r.casa(f.camada, [p["camada"]]) and casa(f, p["se"]):
                return p["peso"], p.get("protege", False)
        return 0, False

    def viario(self):
        r, c = self.r, self.r["viario"]
        fs = self.tira(lambda f: f.tipo == "L" and r.casa(f.camada, c["camadas"]))
        self.via_fora = []
        if not fs:
            return
        orig = fs
        obras = [f for f in self.fs if r.casa(f.camada, c["nos_preservados"])]
        fixos = {v for f in obras for v in (f.c[0], f.c[-1])}
        fs = rede.segmenta(fs, c["cruzamento_em_vertice_comum"])
        comp0 = rede.componentes(fs)
        fs = rede.emenda(fs, self.chave)
        pc = {}

        def peso(f):
            k = self.chave(f)
            if k not in pc:
                pc[k] = self._peso(f)
            return pc[k][0]
        protege = lambda f: (peso(f), pc[self.chave(f)][1])[1]
        manter = self.manter(fs)
        fs, nrot = rede.colapsa_rotatorias(fs, c["rotatoria_area_mm2"] * r.mm2,
                                           lambda f: self.toca_moldura(f) or manter(f))
        manter = self.manter(fs)
        fs, fora, trav = rede.rarefaz_malha(
            fs, lambda f: self.ap.regra("viario.quadra_area_min_mm2", f, c["quadra_area_min_mm2"]) * r.mm2,
            lambda f: r.m(self.ap.regra("viario.quadra_largura_min_mm", f, c["quadra_largura_min_mm"])),
            peso, protege, lambda f: self.toca_moldura(f) or manter(f))
        self.sai(fora, "via de quadra menor que o mínimo representável")
        fora_t = list(fora)
        # cada destino nomeado segura um acesso só: a via mais próxima dele
        raio = r.m(c["destino_raio_mm"])
        idx, gs = self._indice(fs)
        manter = self.manter(fs)
        acesso = {id(f) for f in fs if manter(f)}
        for f in self.fs:
            if f.tipo in "PA" and r.casa(f.camada, c["destino_camadas"]) and valor(f, "nome") is not None:
                g = geom(f)
                perto = [(round(gs[i].distance(g), 1), -peso(fs[i]), -comprimento(fs[i].c), i)
                         for i in idx.intersects(g.boundingBox().buffered(raio))]
                if perto and min(perto)[0] <= raio:
                    acesso.add(id(fs[min(perto)[3]]))
        destino = lambda f: id(f) in acesso or self.toca_moldura(f)
        ponta = lambda f: r.m(self.ap.regra("viario.ponta_min_mm", f, r.por_camada(c["ponta_min_mm"], f.camada)))
        fs, fora = rede.poda_pontas(fs, ponta, self.na_moldura, destino)
        self.sai(fora, "ponta solta abaixo do comprimento mínimo")
        fora_t += fora
        # pedaços de rede isolados e pequenos
        some = set()
        for ids in rede.componentes(fs):
            if sum(comprimento(fs[i].c) for i in ids) < r.m(c["componente_min_mm"]) and not any(
                    destino(fs[i]) for i in ids):
                some.update(ids)
        fora = [fs[i] for i in some]
        self.sai(fora, "rede isolada pequena")
        fora_t += fora
        fs = [f for i, f in enumerate(fs) if i not in some]
        fs, tirados = self._retira_vias(fs)
        if tirados:
            fs, pontas = rede.poda_pontas(fs, ponta, self.na_moldura, destino)
            self.sai(pontas, "ponta solta abaixo do comprimento mínimo")
            fora_t += tirados + pontas
        fs = self._refixa(fs, fixos)
        fs = rede.reune(rede.emenda(fs, self.chave, fixos), self.chave)
        self.via_fora = fora_t
        self.vias = fs
        self.info["viario"] = {
            "rotatorias_viraram_cruzamento": nrot, "quadras_travadas_por_via_protegida": trav,
            "comprimento_antes_km": round(sum(comprimento(f.c) for f in orig) / 1000, 1),
            "comprimento_depois_km": round(sum(comprimento(f.c) for f in fs) / 1000, 1),
            "redes_desconexas_antes": len(comp0), "redes_desconexas_depois": len(rede.componentes(rede.segmenta(fs, c["cruzamento_em_vertice_comum"])))}
        self.fs += fs

    def _retira_vias(self, fs):
        """Tira a via apontada entre os dois cruzamentos que restaram (ponto), ou os trechos de dentro da área."""
        ids = self.ap.acha("retirar", fs)
        if not ids:
            return fs, []
        nos, some = rede.incidencia(fs), {}
        antes = len(rede.componentes(fs))
        for i, f in enumerate(fs):
            c = ids.get(id(f))
            if c is None:
                continue
            some[i] = c
            for lado in (0, 1) if c["area"] is None else ():
                k, v = i, f.c[0 if lado == 0 else -1]
                while len(nos[v]) == 2:
                    j = next((j for j, _ in nos[v] if j != k), k)
                    if j in some:
                        break
                    some[j] = c
                    k, v = j, fs[j].c[-1] if fs[j].c[0] == v else fs[j].c[0]
        fora = [fs[i] for i in some]
        fica = [f for i, f in enumerate(fs) if i not in some]
        for c in {c["id"]: c for c in some.values()}.values():
            km = sum(comprimento(fs[i].c) for i, d in some.items() if d is c) / 1000
            self.ap.nota(c["id"], f"retirada ({km:.2f} km)")
            if len(rede.componentes(fica)) > antes:
                self.ap.nota(c["id"], "atenção: a malha viária ficou partida em mais pedaços")
        self.sai(fora, "retirada por correção")
        return fica, fora

    def _refixa(self, fs, nos):
        """Volta a separar a via nas pontas de pontes, túneis e viadutos."""
        r = []
        for f in fs:
            ini = 0
            for i in range(1, len(f.c) - 1):
                if f.c[i] in nos:
                    r.append(f.copia(c=f.c[ini:i + 1]))
                    ini = i
            r.append(f.copia(c=f.c[ini:]) if ini else f)
        return r

    def dependentes(self):
        """Ponte, bueiro, aterro, barragem... saem junto com a via ou o rio que os sustentava."""
        r = self.r
        agua_antes = getattr(self, "agua_orig", [])
        bases = {"viario": (getattr(self, "vias", []), self.via_fora),
                 "drenagem": (getattr(self, "dren", []), self.dren_fora),
                 "agua": (getattr(self, "agua", []) + getattr(self, "dren", []) + getattr(self, "vias", []),
                          agua_antes + self.dren_fora)}
        for regra in r["dependentes"]:
            fica, fora = bases[regra["base"]]
            i1, g1 = self._indice(fica)
            i2, g2 = self._indice(fora)

            def perto(g, idx, gs, tol=2.0):
                return any(gs[i].distance(g) <= tol for i in idx.intersects(g.boundingBox().buffered(tol)))
            cai = set()
            for f in self.fs:
                if not r.casa(f.camada, regra["camadas"]) or self.toca_moldura(f):
                    continue
                g = geom(f)
                ref = g
                if regra["base"] == "viario" and f.tipo == "L" and comprimento(f.c) > 0:
                    ref = g.interpolate(comprimento(f.c) / 2)
                if not perto(ref, i1, g1) and perto(ref, i2, g2):
                    cai.add(id(f))
            manter = self.manter([f for f in self.fs if id(f) in cai])
            self.sai(self.tira(lambda f: id(f) in cai and not manter(f)), f"apoiava-se em feição eliminada ({regra['base']})")

    # ---------------------------------------------------------------- relevo
    def curvas(self):
        r, c = self.r, self.r["curvas"]
        fs = self.tira(lambda f: f.tipo == "L" and r.casa(f.camada, c["camadas"]))
        if not fs:
            return
        cota = lambda f: float(valor(f, c["cota"]))
        semc = [f for f in fs if valor(f, c["cota"]) is None]
        for f in semc:
            self.nota("curva sem cota", "curva de nível sem cota preenchida; eliminada", f.c[0])
        self.sai(semc, "sem cota")
        fs = [f for f in fs if valor(f, c["cota"]) is not None]
        amp = max(map(cota, fs)) - min(map(cota, fs))
        eq = c["equidistancia"]
        if eq == "padrao":
            eq = c["equidistancia_padrao_m"].get(str(r.destino), "norma")
        eq, mestra = equidistancia(r.destino, amp) if eq in ("norma", "auto") else (eq, 5 * eq)
        self.info["relevo"] = {"amplitude_m": amp, "equidistancia_m": eq, "mestra_m": mestra}
        cotas = set(map(cota, fs))
        k0, k1 = math.ceil(min(cotas) / eq), math.floor(max(cotas) / eq)
        faltam = [k * eq for k in range(k0, k1 + 1) if k * eq not in cotas]
        if faltam:
            self.info["relevo"]["cotas_sem_curva_na_origem"] = faltam
        fora = [f for f in fs if cota(f) % eq]
        self.sai(fora, f"fora da equidistância de {eq} m")
        fs = [f for f in fs if not cota(f) % eq]
        tipos = {str(v): k for k, vs in c["valores_tipo"].items() for v in vs}
        for f in fs:
            novo = "mestra" if cota(f) % mestra == 0 else "normal"
            for k in f.atr:
                if k.lower() in c["tipo"] and tipos.get(str(f.atr[k])) not in (None, novo):
                    txt = not str(f.atr[k]).isdigit()
                    f.atr[k] = c["valores_tipo"][novo][0 if txt else 1]
        fs = rede.emenda(fs, self.chave)
        lim = r.m(c["fechada_perimetro_min_mm"])
        pequena = lambda f: f.c[0] == f.c[-1] and comprimento(f.c) < lim and not self.toca_moldura(f)
        fica, fora = self.volta([f for f in fs if not pequena(f)], [f for f in fs if pequena(f)])
        self.sai(fora, "curva fechada abaixo do perímetro mínimo")
        self.fs += fica

    def cotados(self):
        r, c = self.r, self.r["pontos_cotados"]
        fs = self.tira(lambda f: f.tipo == "P" and r.casa(f.camada, c["camadas"]))
        cota = lambda f: None if valor(f, c["cota"]) is None else float(valor(f, c["cota"]))
        fica, fora = pontos.pontos_cotados(fs, cota, int(r.m(c["quadricula_mm"])),
                                           r.m(c["distancia_min_mm"]), lambda f: casa(f, c["comprovado"]))
        fica, fora = self.volta(fica, fora)
        self.sai(fora, "densidade de pontos cotados")
        self.fs += fica

    # ---------------------------------------------------------------- áreas, edificações, pontos
    def areas(self):
        r = self.r
        cobs = r["cobertura"]["agua"] + r["cobertura"]["urbana"] + r["cobertura"]["demais"]
        fica = []
        self.convertidos = Counter()
        manter = self.manter([f for f in self.fs if f.tipo == "A" and not r.casa(f.camada, cobs)])
        for f in self.fs:
            m = r.minimo(f.camada)
            if f.tipo != "A" or r.casa(f.camada, cobs):
                fica.append(f)
                continue
            if area_poligono(f.c) >= self.minimo(f, "area_min_mm2") * r.mm2 or self.toca_moldura(f) or manter(f):
                fica.append(f)
                continue
            if m.get("ponto"):
                nova = self.dd.camada_gemea(f.camada, "P")
                p = geom(f).pointOnSurface().asPoint()
                q = f.copia(c=(round(p.x() * M), round(p.y() * M)), camada=nova, tipo="P")
                fica.append(q)
                self.log[f.camada]["área convertida em ponto"] += 1
                self.log[nova]["recebida de área"] += 1
            else:
                self.sai([f], "área abaixo do mínimo")
        self.fs = fica

    def so_onde_falta_referencia(self):
        """Escola, unidade de saúde e igreja ficam só longe de outra referência (ET-RDG 2025, item 2.2.18).

        Roda antes da malha viária, para a via não ser mantida como acesso a algo que sai.
        """
        r, c = self.r, self.r["edificacoes"]["so_onde_falta_referencia"]
        if not c["camadas"]:
            return
        raio = r.m(c["distancia_mm"])
        relevante = re.compile(c["nome_relevante"], re.I)
        cand, ref = [], []
        for f in self.fs:
            if f.tipo not in "PA":
                continue
            nome = str(valor(f, "nome") or "")
            if r.casa(f.camada, c["camadas"]) and not relevante.search(nome):
                m = r.minimo(f.camada).get("area_min_mm2") or 0
                if f.tipo == "P" or area_poligono(f.c) < m * r.mm2 and not self.toca_moldura(f):
                    cand.append(f)
                    continue
            if nome and (r.casa(f.camada, c["referencias"]) or r.casa(f.camada, c["camadas"])):
                ref.append(f)
        gs = [geom(f) for f in ref]
        idx = QgsSpatialIndex()
        for i, g in enumerate(gs):
            idx.addFeature(i, g.boundingBox())
        cai = set()
        # entre os candidatos, os de nome conhecido entram antes e servem de referência aos seguintes
        for f in sorted(cand, key=lambda f: (valor(f, "nome") is None, f.camada, str(f.c))):
            g = geom(f)
            if any(gs[i].distance(g) < raio for i in idx.intersects(g.boundingBox().buffered(raio))):
                cai.add(id(f))
            else:
                idx.addFeature(len(gs), g.boundingBox())
                gs.append(g)
        manter = self.manter(cand)
        self.sai(self.tira(lambda f: id(f) in cai and not manter(f)), "há outra referência por perto (ET-RDG)")

    def edificacoes(self):
        r, c = self.r, self.r["edificacoes"]
        fs = self.tira(lambda f: f.tipo == "P" and r.casa(f.camada, c["camadas"]))
        nome = lambda f: valor(f, "nome")

        def generica(f):
            if nome(f) is not None:
                return False
            return r.casa(f.camada, c["genericas"]) or casa(f, c["generica_se"].get(f.camada, {"_": "*"}))
        idx, gs = self._indice(getattr(self, "urbana", []))
        prep = {}

        def em_area(f):
            x = f.c[0] / M, f.c[1] / M
            p = QgsGeometry.fromPointXY(QgsPointXY(*x))
            for i in idx.intersects(QgsRectangle(x[0] - .01, x[1] - .01, x[0] + .01, x[1] + .01)):
                if i not in prep:
                    prep[i] = QgsGeometry.createGeometryEngine(gs[i].constGet())
                    prep[i].prepareGeometry()
                if prep[i].contains(p.constGet()):
                    return True
            return False
        if c["dentro_de_area_edificada"] == "so_nomeadas":
            manter = self.manter(fs)
            cai = {id(f) for f in fs if generica(f) and em_area(f) and not manter(f)}
            self.sai([f for f in fs if id(f) in cai], "genérica dentro de área edificada (ET-RDG)")
            fs = [f for f in fs if id(f) not in cai]
        fs, fora = pontos.junta_homonimos(fs, nome, r.m(c["homonimos_mm"]))
        fica, fora = self.volta(fs, fora)
        voltou = fica[len(fs):]
        self.sai(fora, "mesmo nome a curta distância")
        dg = lambda f: r.m(self.ap.regra("edificacoes.distancia_generica_mm", f, c["distancia_generica_mm"]))
        dd = lambda f: r.m(self.ap.regra("edificacoes.distancia_demais_mm", f, c["distancia_demais_mm"]))
        bloq = []
        for f in self.fs:
            if f.tipo == "A" and re.match(r"(edf_|constr_edif)", f.camada):
                bloq += [(v, 0) for v in f.c[0]]
        gen = {id(f): generica(f) for f in fs}
        fica, fora = pontos.rarefaz(fs, lambda f: 0 if gen[id(f)] else 2 if nome(f) is not None else 1,
                                    lambda f: dg(f) if gen[id(f)] else dd(f), bloq,
                                    r.m(max(c["distancia_generica_mm"], c["distancia_demais_mm"])))
        fica, fora = self.volta(fica, fora)
        fica += voltou
        self.sai(fora, "símbolo sobreposto a outro mais importante")
        self.fs += fica

    def pontos(self):
        r, c = self.r, self.r["pontos"]
        ja = r["edificacoes"]["camadas"] + r["pontos_cotados"]["camadas"]
        fs = self.tira(lambda f: f.tipo == "P" and not r.casa(f.camada, ja))
        grupos = defaultdict(list)
        for f in fs:
            grupos[f.camada].append(f)
        for cam, g in grupos.items():
            d = r.m(r.por_camada(c["distancia_mm"], cam) or 0)
            fica, fora = pontos.rarefaz(g, lambda f: valor(f, "nome") is not None,
                                        lambda f: r.m(self.ap.regra("pontos.distancia_mm", f, d / r.mm)), raio=d)
            fica, fora = self.volta(fica, fora)
            self.sai(fora, "símbolo sobreposto a outro mais importante")
            self.fs += fica

    def linhas_curtas(self):
        """Mínimo de comprimento das linhas que não formam rede."""
        r = self.r
        redes = r["drenagem"]["camadas"] + r["viario"]["camadas"] + r["curvas"]["camadas"]
        lig = r["linhas_ligadas"]
        toque = {}
        for cam, d in lig.items():
            if isinstance(d, dict):
                t = toque[cam] = Counter()
                for f in self.fs:
                    if f.tipo == "L" and r.casa(f.camada, d["camadas"]):
                        t.update(set(f.c))

        def ligada(f):
            t = toque.get(f.camada)
            return t is not None and sum(t[v] > 1 for v in (f.c[0], f.c[-1])) >= lig[f.camada]["pontas"]
        fica = []
        manter = self.manter([f for f in self.fs if f.tipo == "L" and not r.casa(f.camada, redes)])
        for f in self.fs:
            if f.tipo != "L" or r.casa(f.camada, redes) or comprimento(f.c) >= self.minimo(f, "comp_min_mm") * r.mm \
                    or self.toca_moldura(f) or manter(f):
                fica.append(f)
            elif ligada(f):
                fica.append(f)
            elif r.casa(f.camada, r["linhas_sem_camada_de_ponto"]):
                fica.append(f)
            elif r.minimo(f.camada).get("ponto"):
                nova = self.dd.camada_gemea(f.camada, "P")
                p = geom(f).interpolate(comprimento(f.c) / 2).asPoint()
                fica.append(f.copia(c=(round(p.x() * M), round(p.y() * M)), camada=nova, tipo="P"))
                self.log[f.camada]["linha convertida em ponto"] += 1
                self.log[nova]["recebida de linha"] += 1
            else:
                self.sai([f], "linha abaixo do comprimento mínimo")
        self.fs = fica

    # ---------------------------------------------------------------- simplificação
    def simplifica(self):
        r = self.r
        tol = r.m(r["gerais"]["simplificacao_mm"])
        cobs = r["cobertura"]["agua"] + r["cobertura"]["urbana"] + r["cobertura"]["demais"]
        pinos = {f.c for f in self.fs if f.tipo == "P"}
        t = Topologia(pinos, self.na_moldura, r.m(r["gerais"]["deslocamento_max_mm"]))
        if self.ap.tem_regra("gerais.simplificacao_mm"):
            t.tol_local = lambda pts: self.ap.regra("gerais.simplificacao_mm", None, None, pts[len(pts) // 2])
            t.mm = r.mm
        reta = re.compile(r"^(edf|cbge|rod|tra|enc|fer|aer|laz|dut|snb|constr|infra|hdv|lml_area)_")
        for f in self.fs:
            if f.tipo == "P":
                continue
            grupo = None
            if r.casa(f.camada, cobs):
                grupo = "cobertura"
            elif r.casa(f.camada, r["drenagem"]["camadas"]):
                grupo = "drenagem"
            elif r.casa(f.camada, r["curvas"]["camadas"]):
                grupo = "curvas"
            elif r.casa(f.camada, r["viario"]["camadas"]):
                grupo = "vias"
            alg = "dp" if reta.match(f.camada) else "vw"
            tf = 0 if r.casa(f.camada, r["sem_simplificar"]) else tol
            if f.tipo == "A" and grupo is None:
                tf = min(tf, tol / 2)
            if f.tipo == "L":
                t.adiciona(f.c, alg, tf, grupo, lambda n, f=f: setattr(f, "c", n))
            else:
                novo = [None] * len(f.c)
                f.c, antigos = novo, f.c
                for i, a in enumerate(antigos):
                    t.adiciona(a, alg, tf, grupo or ("area" + str(id(f))),
                               lambda n, novo=novo, i=i: novo.__setitem__(i, n))
        self.info["simplificacao"] = t.resolve(self.aviso, self._canc)
        self.info["simplificacao"]["tolerancia_m"] = tol
        for pt, gr in t.conflitos:
            self.nota("cruzamento sem nó", "linhas do mesmo tema se cruzam ou se sobrepõem sem vértice comum: "
                      + ", ".join(gr), pt)
        for f in self.fs:
            if f.tipo == "A":
                f.c = [a for i, a in enumerate(f.c) if i == 0 or len(set(a)) >= 3]
        self.fs = [f for f in self.fs if f.tipo != "A" or len(set(f.c[0])) >= 3]

    # ---------------------------------------------------------------- saída
    def recorta(self, folha):
        """Feições dentro da folha de destino, com as da divisa cortadas nela."""
        a, b = self.proj.ida(folha[0], folha[1]), self.proj.ida(folha[2], folha[3])
        ret = QgsRectangle(a[0] / M, a[1] / M, b[0] / M, b[1] / M)
        gr = QgsGeometry.fromRect(ret)
        r = []
        for f in self.fs:
            x0, y0, x1, y1 = bbox(f)
            if x1 < a[0] or y1 < a[1] or x0 > b[0] or y0 > b[1]:
                continue
            if x0 >= a[0] and y0 >= a[1] and x1 <= b[0] and y1 <= b[1]:
                # ponto na divisa pertence à folha a oeste/sul, para não duplicar
                if f.tipo == "P" and ((x0 == a[0] and a[0] != self.bmm[0]) or (y0 == a[1] and a[1] != self.bmm[1])):
                    continue
                r.append(f)
                continue
            if f.tipo == "P":
                continue
            for c in partes(geom(f).intersection(gr), f.tipo, 0.05):
                r.append(f.copia(c=c))
        return r

    def exporta(self, pasta, formato="GPKG", continuo=True):
        os.makedirs(pasta, exist_ok=True)
        r = {}
        for folha in sorted(self.fol_d):
            inom, mi = folhas.nomes((folha[0] + folha[2]) / 2, (folha[1] + folha[3]) / 2, self.r.destino)
            rot = f"MI_{mi}" if mi else inom
            fs = self.recorta(folha)
            r[rot] = {"inom": inom, "mi": mi, "folha": folha, "feicoes": fs,
                      "arquivo": self._grava(pasta, f"{rot}_{self.r.destino // 1000}k", fs, [(folha, mi, inom)], formato)}
        if continuo and len(r) > 1:
            self._grava(pasta, f"bloco_continuo_{self.r.destino // 1000}k", self.fs,
                        [(v["folha"], v["mi"], v["inom"]) for v in r.values()], formato)
        return r

    def _grava(self, pasta, nome, fs, molduras, formato):
        from qgis.core import QgsField, QgsFields
        from qgis.PyQt.QtCore import QVariant
        if formato == "GPKG":
            destino = os.path.join(pasta, nome + ".gpkg")
        else:
            destino = os.path.join(pasta, nome)
            os.makedirs(destino, exist_ok=True)
        porcam = defaultdict(list)
        for f in fs:
            porcam[f.camada].append(f)
        novo = True
        for cam in sorted(porcam):
            grava_camada(destino, self.dd.nomes[cam], self.dd.campos[cam], porcam[cam], self.proj,
                         cam[-1].upper(), self.dd.crs, formato, novo)
            novo = False
        if "aux_moldura_a" not in porcam:
            cs = QgsFields()
            for n in ("mi", "inom", "escala"):
                cs.append(QgsField(n, QVariant.String, "", 30))
            ms = []
            for fo, mi, inom in molduras:
                a, b = self.proj.ida(fo[0], fo[1]), self.proj.ida(fo[2], fo[3])
                ms.append(Feicao("aux_moldura_a", {"mi": mi, "inom": inom, "escala": f"1:{self.r.destino}"}, "A",
                                 [[a, (b[0], a[1]), b, (a[0], b[1]), a]]))
            grava_camada(destino, "aux_moldura_a", cs, ms, self.proj, "A", self.dd.crs, formato, False)
        return destino


def generalizar(entradas, saida, destino=50000, origem=25000, arquivo_regras=None, ajustes=None,
                formato="GPKG", camadas_qgis=None, aviso=print, progresso=lambda p: None,
                cancelado=lambda: False, correcoes=None, estrito=True, zips=True, nomes=""):
    """Ponto de entrada único, usado pelo plugin, pela linha de comando e pelo agente.

    zips: grava também, ao lado da pasta de saída, um zip por carta no padrão do BDGEx.
    nomes: nome das cartas para o zip, como em "1644-1=PALMAS; 1644-3=LAJEADO"; sem ele vale o MI.
    """
    t0 = time.time()
    from . import bdgex, dirigida
    from .correcoes import ARQUIVO, ativa, ler
    if (origem, destino) not in PASSAGENS:
        raise ValueError(f"A passagem de 1:{origem} para 1:{destino} não está habilitada nesta versão.")
    regras = Regras(destino, origem, arquivo_regras, ajustes, estrito)
    dd = Dados()
    aviso("Lendo as folhas de origem")
    if camadas_qgis:
        for folha, nome, vl in camadas_qgis:
            dd.ler_camada(vl, folha, nome)
    dd.ler(entradas or [], aviso, origem)
    if not dd.brutas:
        raise ValueError(f"Não achei feições da EDGV na entrada. Confira se ela tem folhas vetoriais 1:{origem // 1000}.000 "
                         "(shapefiles, .zip do BDGEx ou GeoPackages).")
    dd.ordena(origem)
    t_leitura = time.time() - t0
    if correcoes is None:         # carta gerada de novo na mesma pasta: o que já foi apontado continua valendo
        correcoes = ler(saida)
    if any(map(ativa, correcoes)):
        aviso(f"Aplicando {sum(map(ativa, correcoes))} correções de {ARQUIVO}")
    m = Motor(dd, regras, aviso, progresso, cancelado, correcoes)
    m.executa()
    t1 = time.time()
    aviso("Gravando")
    prod = m.exporta(saida, formato)
    progresso(95)
    t2 = time.time()
    aviso("Conferindo o resultado")
    rel = relatorio.gera(m, prod, saida)
    m.tempos.update({"Leitura": round(t_leitura, 1), "Gravação": round(t2 - t1, 1),
                     "Conferência": round(time.time() - t2, 1)})
    rel["tempos_s"] = m.tempos
    rel["tempo_total_s"] = round(time.time() - t0, 1)
    rel["correcoes"] = {str(k): v for k, v in m.ap.feito.items()}
    empacotadas = {}
    if zips:
        aviso("Gravando os zips no padrão do BDGEx")
        antes = dirigida.zips_anteriores(saida)
        nomeadas, avisos = bdgex.nomes_das_cartas(nomes, prod)
        nomeadas = {**antes.get("nomes", {}), **nomeadas}
        empacotadas, mais = bdgex.grava_zips(saida, prod, {k: os.path.basename(v["arquivo"]) for k, v in prod.items()}, destino,
                                             nomeadas, dd.larguras())
        rel["alertas"] += avisos + mais + [
            f"o zip antigo {z} continua ao lado da pasta de saída; o novo é {empacotadas[k]}"
            for k, z in antes.get("zips", {}).items() if empacotadas.get(k, z) != z
            and os.path.exists(os.path.join(os.path.dirname(os.path.abspath(saida)), z))]
    rel["zips"] = empacotadas
    relatorio.grava(rel, saida)
    dirigida.registra(m, prod, rel, saida, entradas, camadas_qgis, arquivo_regras, ajustes, formato, correcoes,
                      empacotadas, {k: v for k, v in nomeadas.items() if k in prod} if zips else {})
    progresso(100)
    return rel
