"""Regras de generalização: arquivo editável + mínimos da ET-ADGV 3.0."""
import difflib
import fnmatch
import json
import os
import re

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PADRAO = os.path.join(RAIZ, "regras", "regras_padrao.json")

# camadas da EDGV 3.0 Topo -> classe da ET-ADGV
TOPO = {"cobter_massa_dagua": "massa_dagua", "cobter_area_edificada": "area_densamente_edificada",
        "cobter_vegetacao": "cerrado", "elemnat_ilha": "ilha", "elemnat_curva_nivel": "curva_nivel",
        "elemnat_ponto_cotado": "ponto_cotado_altimetrico", "elemnat_trecho_drenagem": "trecho_drenagem",
        "constr_edificacao": "edificacao", "constr_deposito": "deposito_geral",
        "constr_extracao_mineral": "ext_mineral", "infra_pista_pouso": "pista_ponto_pouso",
        "infra_barragem": "barragem", "infra_vala": "vala", "infra_trecho_duto": "trecho_duto",
        "infra_ferrovia": "trecho_ferroviario", "infra_via_deslocamento": "trecho_rodoviario",
        "elemnat_terreno_sujeito_inundacao": "terreno_sujeito_inundacao"}


def _mescla(a, b):
    r = dict(a)
    for k, v in b.items():
        r[k] = _mescla(r[k], v) if isinstance(v, dict) and isinstance(r.get(k), dict) else v
    return r


# tabelas em que a chave é uma camada, uma classe ou um campo: aceitam nomes novos
LIVRES = {("minimos",), ("viario", "ponta_min_mm"), ("pontos", "distancia_mm"), ("linhas_ligadas",), ("edificacoes", "generica_se"),
          ("curvas", "valores_tipo"), ("curvas", "equidistancia_padrao_m"), ("pontos_cotados", "comprovado")}
DO_MINIMO = ("escalas", "area_min_mm2", "larg_min_mm", "comp_min_mm", "ponto", "fonte")


def confere(novo, padrao, caminho=()):
    """Problemas de um arquivo de ajustes: chave que não existe e valor de tipo trocado."""
    r = []
    if caminho in LIVRES:
        if caminho == ("minimos",):
            for k, v in novo.items():
                for q in v if isinstance(v, dict) else ():
                    if q not in DO_MINIMO and "comentario" not in q:
                        r.append(f"minimos.{k}.{q} não existe{_parecida(q, DO_MINIMO, ('minimos', k))}")
        return r
    for k, v in novo.items():
        if re.search("comentario|fonte|nota|titulo|versao", k):
            continue
        onde = ".".join((*caminho, k))
        if caminho == ("por_escala",):
            r += confere(v, {**padrao["__raiz__"]}) if isinstance(v, dict) and k.isdigit() else [f"{onde} não é uma escala"]
        elif k not in padrao:
            r.append(f"{onde} não existe{_parecida(k, padrao, caminho)}")
        elif isinstance(padrao[k], dict) != isinstance(v, dict) or isinstance(padrao[k], list) != isinstance(v, list):
            r.append(f"{onde} tem um valor de tipo diferente do padrão")
        elif isinstance(padrao[k], (int, float)) and not isinstance(v, (int, float)):
            r.append(f"{onde} precisa ser número, sem aspas" if not isinstance(padrao[k], bool) else f"{onde} precisa ser true ou false")
        elif isinstance(v, dict):
            r += confere(v, {**padrao[k], "__raiz__": padrao} if (*caminho, k) == ("por_escala",) else padrao[k], (*caminho, k))
    return r


def _parecida(k, opcoes, caminho):
    p = difflib.get_close_matches(k, [o for o in opcoes if "comentario" not in o], 1, .5)
    return f"; você quis dizer {'.'.join((*caminho, p[0]))}?" if p else ""


class Regras:
    def __init__(self, destino, origem=25000, arquivo=None, ajustes=None, estrito=True):
        """arquivo ou ajustes: só as chaves que mudam em relação ao padrão."""
        with open(PADRAO, encoding="utf-8") as fp:
            self.d = json.load(fp)
        padrao, self.avisos, novos = self.d, [], []
        if arquivo:
            with open(arquivo, encoding="utf-8-sig") as fp:
                novos.append(json.load(fp))
        if ajustes:
            novos.append(ajustes)
        ruins = [e for n in novos for e in confere(n, padrao)]
        if ruins and estrito:
            raise ValueError("Ajuste de regras recusado: " + "; ".join(ruins) + ". Nada foi gerado.")
        self.avisos += [f"ajuste de regras sem efeito: {e}" for e in ruins]
        # valores próprios da escala; o que o usuário informar prevalece
        self.d = _mescla(self.d, self.d.get("por_escala", {}).get(str(destino), {}))
        for n in novos:
            self.d = _mescla(self.d, n)
        with open(os.path.join(RAIZ, "dados", "et_adgv_30_tabela1.json"), encoding="utf-8") as fp:
            self.tab = json.load(fp)["classes"]
        for n in novos:
            for k in n.get("minimos", ()):
                if k not in self.tab and k not in padrao["minimos"]:
                    self.avisos.append(f"minimos.{k}: classe que não está na Tabela 1 da ET-ADGV{_parecida(k, self.tab, ('minimos',))}; "
                                       "confira o nome")
        for k, v in self.d["minimos"].items():
            self.tab[k] = {**self.tab.get(k, {}), **v}
        self.origem, self.destino = origem, destino
        self.mm = destino / 1000.0          # 1 mm na carta, em metros no terreno
        self.mm2 = self.mm ** 2

    def __getitem__(self, k):
        return self.d[k]

    def m(self, mm):
        return mm * self.mm

    @staticmethod
    def classe(camada):
        base = re.sub(r"_[pla]$", "", camada)
        return TOPO.get(base, base.split("_", 1)[1] if "_" in base else base)

    def minimo(self, camada):
        return self.tab.get(self.classe(camada), {})

    def prevista(self, camada):
        """A classe existe na escala de destino?"""
        e = self.minimo(camada).get("escalas")
        return e is None or e[0] <= self.destino / 1000 <= e[1]

    @staticmethod
    def casa(camada, padroes):
        return any(fnmatch.fnmatchcase(camada, p) for p in padroes)

    def por_camada(self, tabela, camada):
        if camada in tabela:
            return tabela[camada]
        for p, v in tabela.items():
            if p != "*" and fnmatch.fnmatchcase(camada, p):
                return v
        return tabela.get("*")


def equidistancia(destino, amplitude):
    """ET-RDG 2025, Tabela 1: (normal, mestra) conforme a variação do relevo na folha."""
    t = {25000: (5, 10, 20), 50000: (10, 20, 40), 100000: (20, 40, 80), 250000: (50, 100, 100)}[destino]
    i = 0 if amplitude <= 250 else 1 if amplitude <= 1200 else 2
    return t[i], t[i] * 5
