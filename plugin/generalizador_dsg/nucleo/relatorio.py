"""Conferência automática do resultado e relatório (JSON para o agente, Markdown e CSV para pessoas)."""
import csv
import json
import math
import os
from collections import Counter, defaultdict

from . import cobertura as cob
from . import rede
from .base import M, area_poligono, comprimento, geom


def _vertices(f):
    return 1 if f.tipo == "P" else len(f.c) if f.tipo == "L" else sum(len(a) for a in f.c)


def resumo(fs, m):
    r = {}
    for f in fs:
        d = r.setdefault(f.camada, {"feicoes": 0, "vertices": 0, "km": 0.0, "km2": 0.0})
        d["feicoes"] += 1
        d["vertices"] += _vertices(f)
        if f.tipo == "L":
            d["km"] += comprimento(f.c) / 1000
        elif f.tipo == "A":
            d["km2"] += area_poligono(f.c) / 1e6
    for d in r.values():
        d["km"], d["km2"] = round(d["km"], 2), round(d["km2"], 3)
    return r


def _entrada_por_folha(m):
    """Contagem da entrada em cada folha de destino, pelo centro da folha de origem."""
    r = {}
    rot = {}
    for folha, b in m.dd.caixas.items():
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        rot[folha] = next((d for d in m.fol_d if d[0] <= cx <= d[2] and d[1] <= cy <= d[3]), None)
    for cam, _, _, orig in m.dd.brutas:
        d = rot.get(orig.rsplit(":", 2)[0])
        r.setdefault(d, Counter())[cam] += 1
    return r


def _borda(m, folha):
    """Teste de vértice ou aresta na moldura da folha ou no limite dos dados (folha de origem que falta)."""
    a, b = m.proj.ida(folha[0], folha[1]), m.proj.ida(folha[2], folha[3])
    origem = [m.proj.ida(f[0], f[1]) + m.proj.ida(f[2], f[3]) for f in m.fol_o]

    def fora(x, y):
        return (x <= a[0] or x >= b[0] or y <= a[1] or y >= b[1]
                or not any(o[0] <= x <= o[2] and o[1] <= y <= o[3] for o in origem))

    def borda(p, q=None):
        x, y = (p[0], p[1]) if q is None else ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)
        return any(fora(x + dx, y + dy) for dx, dy in ((5, 0), (-5, 0), (0, 5), (0, -5)))

    area = sum(max(0, min(o[2], b[0]) - max(o[0], a[0])) * max(0, min(o[3], b[1]) - max(o[1], a[1])) for o in origem)
    return borda, area / M / M, area / ((b[0] - a[0]) * (b[1] - a[1]))


def _cobertura_ok(fs, folha, m):
    r, c = m.r, m.r["cobertura"]
    todas = c["agua"] + c["urbana"] + c["demais"]
    pol = [f for f in fs if f.tipo == "A" and r.casa(f.camada, todas)]
    if not pol:
        return None
    borda, com_dados, _ = _borda(m, folha)
    cont = Counter()
    for f in pol:
        for an in f.c:
            for p, q in zip(an, an[1:]):
                cont[(p, q) if p < q else (q, p)] += 1
    soltas = sum(1 for k, n in cont.items() if n == 1 and not borda(*k))
    demais = sum(1 for n in cont.values() if n > 2)
    total = sum(area_poligono(f.c) for f in pol)
    return {"arestas_sem_vizinho": soltas, "arestas_com_mais_de_dois_vizinhos": demais,
            "diferenca_area_m2": round(total - com_dados, 2), "poligonos": len(pol)}


def _abaixo_minimo(fs, folha, m):
    r = m.r
    borda = _borda(m, folha)[0]
    cnt, na_borda = Counter(), Counter()
    # a simplificação pode ter afastado um pouco da moldura quem chegava nela
    folga = int(r.m(r["gerais"]["deslocamento_max_mm"]) * 1000)
    pedidas = {**m.ap.acha("manter", fs), **m.ap.acha("separar", fs)}       # abaixo do mínimo a pedido
    c = r["cobertura"]
    ilhadas = {id(f) for f in m.em_ilha([f for f in fs if f.tipo == "A" and r.casa(f.camada, c["urbana"] + c["demais"])])}
    em_ilha = Counter()
    for f in fs:
        if f.tipo != "A" or id(f) in pedidas:
            continue
        lim = m.minimo(f, "area_min_mm2") * r.mm2
        # folga de 5% para a variação de área que a simplificação causa
        if area_poligono(f.c) < lim * .95:
            (em_ilha if id(f) in ilhadas else na_borda if m.toca_moldura(f, folga) or any(borda(v) for v in f.c[0]) else cnt)[f.camada] += 1
    return dict(cnt), dict(na_borda), dict(em_ilha)


def _continuidade(m, prod):
    """Toda linha e todo polígono cortado na divisa precisa ter continuação na folha vizinha."""
    r = {}
    ps = list(prod.items())
    for i in range(len(ps)):
        for j in range(i + 1, len(ps)):
            A, B = ps[i][1]["folha"], ps[j][1]["folha"]
            eixo, val = None, None
            if A[0] == B[0] and (A[1] == B[3] or A[3] == B[1]):
                eixo, val = 1, A[1] if A[1] == B[3] else A[3]
            elif A[1] == B[1] and (A[0] == B[2] or A[2] == B[0]):
                eixo, val = 0, A[0] if A[0] == B[2] else A[2]
            if eixo is None:
                continue
            ref = m.proj.ida(val, val)[eixo]
            lados = []
            for p in (ps[i][1], ps[j][1]):
                s = defaultdict(set)
                for f in p["feicoes"]:
                    if f.tipo == "L":
                        for v in (f.c[0], f.c[-1]):
                            if v[eixo] == ref:
                                s[f.camada].add(v[1 - eixo])
                lados.append(s)
            tot, falha = 0, []
            for cam in set(lados[0]) | set(lados[1]):
                a, b = lados[0][cam], lados[1][cam]
                tot += len(a | b)
                # 5 mm no terreno: arredondamento do corte
                for x, y in ((a, b), (b, a)):
                    falha += [(cam, v) for v in x if not any(abs(v - w) <= 5 for w in y)]
            r[f"{ps[i][0]} / {ps[j][0]}"] = {"linhas_na_divisa": tot, "sem_continuacao": len(falha),
                                            "camadas": dict(Counter(c for c, _ in falha))}
    return r


def gera(m, prod, pasta):
    r = m.r
    rel = {"versao_motor": __import__(__package__ + ".motor", fromlist=["VERSAO"]).VERSAO,
           "escala_origem": r.origem, "escala_destino": r.destino,
           "folhas_origem": len(m.fol_o), "folhas": {}, "etapas": m.info}
    ent = _entrada_por_folha(m)
    alertas = []
    linhas = []
    for rot, p in prod.items():
        fs = p["feicoes"]
        inval = [f for f in fs if f.tipo != "P" and not geom(f).isGeosValid()]
        for f in inval:
            m.nota("geometria inválida", f.camada, f.c[0] if f.tipo == "L" else f.c[0][0])
        cb = _cobertura_ok(fs, p["folha"], m)
        mn, mb, mi = _abaixo_minimo(fs, p["folha"], m)
        e = ent.get(p["folha"], Counter())
        s = Counter(f.camada for f in fs)
        rel["folhas"][rot] = {
            "inom": p["inom"], "arquivo": os.path.basename(p["arquivo"]),
            "feicoes_entrada": sum(e.values()), "feicoes_saida": sum(s.values()),
            "geometrias_invalidas": len(inval), "cobertura": cb,
            "abaixo_do_minimo": mn, "abaixo_do_minimo_cortadas_pela_moldura": mb,
            "abaixo_do_minimo_em_ilha": mi}
        for cam in sorted(set(e) | set(s)):
            linhas.append([rot, m.dd.nomes[cam], e.get(cam, 0), s.get(cam, 0)])
        parte = _borda(m, p["folha"])[2]
        rel["folhas"][rot]["parte_com_dados"] = round(parte, 3)
        if parte < .999:
            alertas.append(f"{rot}: folha incompleta, faltam folhas de origem (só {parte:.0%} da área tem dados)")
        if inval:
            alertas.append(f"{rot}: {len(inval)} geometrias inválidas")
        if cb and (cb["arestas_sem_vizinho"] or cb["arestas_com_mais_de_dois_vizinhos"] or abs(cb["diferenca_area_m2"]) > 100):
            alertas.append(f"{rot}: cobertura do solo com falha de topologia: {cb}")
        if mn:
            alertas.append(f"{rot}: polígonos abaixo do mínimo: {mn}")
    rel["continuidade_entre_folhas"] = _continuidade(m, prod)
    for k, v in rel["continuidade_entre_folhas"].items():
        if v["sem_continuacao"]:
            alertas.append(f"{k}: {v['sem_continuacao']} linhas sem continuação")
    sai = resumo(m.fs, m)
    rel["classes"] = {}
    for cam in sorted(set(m.entrada_resumo) | set(sai)):
        a, b = m.entrada_resumo.get(cam), sai.get(cam)
        rel["classes"][m.dd.nomes[cam]] = {
            "entrada": a, "saida": b,
            "motivos": {k: v for k, v in m.log[cam].items() if v and k != "entrada"}}
    ne = sum(d["feicoes"] for d in m.entrada_resumo.values())
    ns = sum(d["feicoes"] for d in sai.values())
    rel["totais"] = {"feicoes_entrada": ne, "feicoes_saida_bloco_continuo": ns,
                     "vertices_entrada": sum(d["vertices"] for d in m.entrada_resumo.values()),
                     "vertices_saida": sum(d["vertices"] for d in sai.values())}
    rel["topfer_referencia"] = round(math.sqrt(r.origem / r.destino), 3)
    s = m.info.get("simplificacao", {})
    if s.get("arcos_com_conflito_restante"):
        alertas.append(f"{s['arcos_com_conflito_restante']} arcos se cruzam mesmo na geometria original "
                       "(erro dos dados de entrada)")
    sp = m.info.get("pontas_sem_continuacao_entre_folhas") or {}
    if sp:
        alertas.append(f"linhas de folhas de origem vizinhas que não se encontram: {sp}")
    falta = (m.info.get("relevo") or {}).get("cotas_sem_curva_na_origem")
    if falta:
        alertas.append(f"faltam as curvas de {', '.join(f'{c:g}' for c in falta)} m: a origem não tem essas cotas. "
                       "Use uma equidistância múltipla da de origem")
    rel["pendencias"] = pe = dict(Counter(t for t, _, _ in m.pend))
    if pe.get("sentido da drenagem"):
        alertas.append(f"{pe['sentido da drenagem']} pontos em que só chegam ou só saem trechos de drenagem: confira o sentido na origem "
                       "(tipo \"sentido da drenagem\" em pendencias)")
    if pe.get("drenagem partida"):
        alertas.append(f"a retirada de trechos curtos partiu {pe['drenagem partida']} redes de drenagem, provavelmente por trecho invertido "
                       "na origem (tipo \"drenagem partida\" em pendencias)")
    for cam, campo, sem in m.dd.campos_que_faltam():
        alertas.append(f"{cam}: o campo {campo} falta em {len(sem)} folha(s) ({', '.join(sem[:4])}{'...' if len(sem) > 4 else ''}); "
                       "ficou vazio nelas")
    alertas += r.avisos
    rel["alertas"] = alertas
    os.makedirs(pasta, exist_ok=True)
    with open(os.path.join(pasta, "contagem_por_folha.csv"), "w", newline="", encoding="utf-8-sig") as fp:
        w = csv.writer(fp, delimiter=";")
        w.writerow(["folha", "camada", "feicoes_25k" if r.origem == 25000 else "feicoes_origem", "feicoes_destino"])
        w.writerows(linhas)
    _pendencias(m, pasta)
    _retiradas(m, pasta)
    return rel


def _pendencias(m, pasta):
    from .base import Feicao
    from .dados import grava_camada
    from qgis.core import QgsField, QgsFields
    from qgis.PyQt.QtCore import QVariant
    if not m.pend:
        return
    cs = QgsFields()
    cs.append(QgsField("tipo", QVariant.String, "", 80))
    cs.append(QgsField("descricao", QVariant.String, "", 254))
    grava_camada(os.path.join(pasta, "pendencias.gpkg"), "pendencias_p", cs,
                 [Feicao("pendencias_p", {"tipo": t, "descricao": d}, "P", p) for t, d, p in m.pend],
                 m.proj, "P", m.dd.crs, novo=True)


def _retiradas(m, pasta):
    """Um ponto por feição que saiu, com o motivo. O agente consulta esta camada para apontar o que deve voltar."""
    from .dados import grava_camada
    from qgis.core import QgsField, QgsFields
    from qgis.PyQt.QtCore import QVariant
    cs = QgsFields()
    for n, tam in (("classe", 60), ("nome", 120), ("motivo", 120)):
        cs.append(QgsField(n, QVariant.String, "", tam))
    cs.append(QgsField("medida", QVariant.Double))
    grava_camada(os.path.join(pasta, "retiradas.gpkg"), "retiradas_p", cs, m.retiradas, m.proj, "P", m.dd.crs, novo=True)


def grava(rel, pasta):
    with open(os.path.join(pasta, "relatorio.json"), "w", encoding="utf-8") as fp:
        json.dump(rel, fp, ensure_ascii=False, indent=1, default=str)
    t = rel["totais"]
    L = [f"# Relatório da generalização 1:{rel['escala_origem']} para 1:{rel['escala_destino']}", "",
         f"Entrada: {rel['folhas_origem']} folhas, {t['feicoes_entrada']} feições, {t['vertices_entrada']} vértices.  ",
         f"Saída: {t['feicoes_saida_bloco_continuo']} feições, {t['vertices_saida']} vértices.  ",
         f"Tempo total: {rel['tempo_total_s']} s.", "", "## Alertas", ""]
    L += [f"- {a}" for a in rel["alertas"]] or ["- Nenhum."]
    if rel.get("zips"):
        L += ["", "Zips no padrão do BDGEx, ao lado desta pasta:", ""] + [f"- {z}" for z in rel["zips"].values()]
    if rel["pendencias"]:
        L += ["", "Pontos a conferir (camada `pendencias.gpkg`):", ""]
        L += [f"- {k}: {v}" for k, v in rel["pendencias"].items()]
    L += ["", "## Folhas", "", "| Folha | Entrada | Saída | Inválidas | Arestas soltas | Diferença de área (m²) |",
          "|---|---|---|---|---|---|"]
    for k, v in rel["folhas"].items():
        c = v["cobertura"] or {}
        L.append(f"| {k} | {v['feicoes_entrada']} | {v['feicoes_saida']} | {v['geometrias_invalidas']} | "
                 f"{c.get('arestas_sem_vizinho', '-')} | {c.get('diferenca_area_m2', '-')} |")
    L += ["", "## Continuidade entre folhas", ""]
    L += [f"- {k}: {v['linhas_na_divisa']} linhas na divisa, {v['sem_continuacao']} sem continuação"
          for k, v in rel["continuidade_entre_folhas"].items()] or ["- Uma folha só."]
    L += ["", "## Classes", "", "| Classe | Antes | Depois | O que aconteceu |", "|---|---|---|---|"]
    for k, v in rel["classes"].items():
        a = v["entrada"]["feicoes"] if v["entrada"] else 0
        b = v["saida"]["feicoes"] if v["saida"] else 0
        L.append(f"| {k} | {a} | {b} | " + "; ".join(f"{m}: {n}" for m, n in v["motivos"].items()) + " |")
    L += ["", "## Etapas", "", "```json", json.dumps(rel["etapas"], ensure_ascii=False, indent=1, default=str), "```", ""]
    with open(os.path.join(pasta, "relatorio.md"), "w", encoding="utf-8") as fp:
        fp.write("\n".join(L))
