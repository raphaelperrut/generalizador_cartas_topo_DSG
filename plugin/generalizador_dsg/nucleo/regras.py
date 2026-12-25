"""Regras de generalização: arquivo editável + mínimos da ET-ADGV 3.0."""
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


class Regras:
    def __init__(self, destino, origem=25000, arquivo=None, ajustes=None):
        """arquivo ou ajustes: só as chaves que mudam em relação ao padrão."""
        with open(PADRAO, encoding="utf-8") as fp:
            self.d = json.load(fp)
        # valores próprios da escala; o que o usuário informar prevalece
        self.d = _mescla(self.d, self.d.get("por_escala", {}).get(str(destino), {}))
        if arquivo:
            with open(arquivo, encoding="utf-8-sig") as fp:
                self.d = _mescla(self.d, json.load(fp))
        if ajustes:
            self.d = _mescla(self.d, ajustes)
        with open(os.path.join(RAIZ, "dados", "et_adgv_30_tabela1.json"), encoding="utf-8") as fp:
            self.tab = json.load(fp)["classes"]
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
