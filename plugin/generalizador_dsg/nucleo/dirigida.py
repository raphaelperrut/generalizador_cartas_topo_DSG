"""Correção dirigida: aplica só o que foi apontado em cartas já generalizadas.

O motor roda de novo em memória com as correções e o resultado é comparado, feição a feição, com o que ele tinha
gravado antes. Só entram nas cartas as mudanças ligadas aos lugares apontados; todo o resto do arquivo não é tocado,
inclusive ajustes feitos à mão pelo operador.
"""
import fnmatch
import hashlib
import json
import math
import os
import re
import shutil
import tempfile
from collections import Counter, defaultdict

from osgeo import gdal, ogr
from qgis.core import Qgis

from . import bdgex, folhas
from . import correcoes as co
from .dados import ja_gerado

CEL = 100.0             # m: mudanças a menos disso umas das outras são tratadas juntas
ALCANCE_MM = 10         # mm na carta: até onde uma mudança ainda é efeito da correção
FOLGA_M2 = 100          # variação aceita na soma das áreas da cobertura
FORA = {"id", "fid", "ogc_fid"}


# ---------------------------------------------------------------- registro da geração
def _digital(entradas, origem):
    """Impressão digital dos arquivos de entrada, para avisar se mudaram."""
    h = hashlib.sha1()
    for e in entradas:
        arqs = [e] if os.path.isfile(e) else sorted(os.path.join(d, a) for d, _, fs in os.walk(e) for a in fs)
        gerado = ja_gerado(e, origem) if os.path.isdir(e) else lambda a: False
        for a in arqs:
            if a.lower().endswith((".shp", ".dbf", ".gpkg", ".zip")) and not gerado(a):
                with open(a, "rb") as fp:
                    for b in iter(lambda: fp.read(1 << 20), b""):
                        h.update(b)
    return h.hexdigest()[:16]


def _abre(caminho, gravar=False):
    gdal.UseExceptions()
    try:
        return gdal.OpenEx(caminho, gdal.OF_VECTOR | (gdal.OF_UPDATE if gravar else 0))
    except RuntimeError as e:
        raise co.ErroDeCorrecao(f"não consegui abrir {caminho}: {e}") from None


def _marca(f, nomes):
    g = f.GetGeometryRef()
    h = hashlib.sha1(bytes(g.ExportToIsoWkb()) if g is not None else b"")
    h.update("|".join(str(f.GetField(i)) for i in nomes).encode())
    return h.hexdigest()[:14]


def _campos(lyr):
    d = lyr.GetLayerDefn()
    return [i for i in range(d.GetFieldCount()) if d.GetFieldDefn(i).GetName().lower() not in FORA]


def estado(caminho, com_fid=False):
    """{camada: Counter das marcas} ou {camada: {marca: [fid]}}."""
    ds, r = _abre(caminho), {}
    for k in range(ds.GetLayerCount()):
        lyr = ds.GetLayer(k)
        if lyr.GetName().lower() == "aux_moldura_a":
            continue
        ns = _campos(lyr)
        d = r[lyr.GetName()] = defaultdict(list) if com_fid else Counter()
        for f in lyr:
            if com_fid:
                d[_marca(f, ns)].append(f.GetFID())
            else:
                d[_marca(f, ns)] += 1
    return r


def zips_anteriores(pasta):
    """O que uma rodada anterior na mesma pasta registrou sobre os zips."""
    try:
        return co.geracao(pasta)
    except (co.ErroDeCorrecao, OSError, ValueError):
        return {}


def registra(m, prod, rel, saida, entradas, camadas_qgis, arquivo_regras, ajustes, formato, correcoes, zips, nomes):
    """Grava geracao.json: o que é preciso para corrigir estas cartas depois."""
    regras = {}
    if arquivo_regras:
        with open(arquivo_regras, encoding="utf-8-sig") as fp:
            regras = json.load(fp)
    from .regras import _mescla
    cams = []
    for folha, nome, vl in camadas_qgis or ():
        if vl.providerType() == "ogr":
            cams.append([folha, nome, vl.source()])
        else:                      # endereço de banco pode ter senha: não vai para o arquivo
            cams = None
            break
    arqs = {k: os.path.basename(v["arquivo"]) for k, v in prod.items()}
    if len(prod) > 1:
        ext = ".gpkg" if formato == "GPKG" else ""
        arqs["bloco"] = f"bloco_continuo_{m.r.destino // 1000}k{ext}"
    d = {"versao": rel["versao_motor"], "qgis": Qgis.QGIS_VERSION.split("-")[0], "origem": m.r.origem, "destino": m.r.destino, "formato": formato,
         "bloco": list(m.bloco), "entradas": [os.path.abspath(e) for e in entradas or []], "camadas": cams,
         "digital": _digital(entradas or [], m.r.origem), "ajustes": _mescla(regras, ajustes or {}),
         "valores": {k: m.r.d[k] for k in ("gerais", "minimos", "cobertura", "viario", "edificacoes", "pontos",
                                           "pontos_cotados", "curvas")},
         "folhas": {k: v for k, v in arqs.items() if k != "bloco"}, "arquivos": arqs,
         "zips": zips, "nomes": nomes, "larguras": m.dd.larguras(),
         "classes": sorted(m.dd.campos), "aplicadas": [c for c in correcoes if co.ativa(c)],
         "estado": {k: {c: sorted(n.elements()) for c, n in estado(os.path.join(saida, a)).items()} for k, a in arqs.items()}}
    _grava_geracao(saida, d)
    # depois de uma geração inteira, tudo o que está ativo foi considerado
    if correcoes or not os.path.exists(os.path.join(saida, co.ARQUIVO)):
        for c in correcoes:
            _anota(c, m.ap.feito.get(c["id"], []))
        co.grava(saida, correcoes)


def _grava_geracao(saida, d):
    arq = os.path.join(saida, co.GERACAO)
    with open(arq + ".novo", "w", encoding="utf-8") as fp:
        json.dump(d, fp, ensure_ascii=False, separators=(",", ":"))
    os.replace(arq + ".novo", arq)


def _anota(c, feito, extra=()):
    if not co.ativa(c):
        c["situacao"], c["resultado"] = "desfeita", ""
        return
    falhou = [t for t in feito if t.startswith("não ")]
    c["situacao"] = "sem efeito" if not feito else "não aplicada" if len(falhou) == len(feito) else "aplicada"
    c["resultado"] = "; ".join([*(feito or ["nenhuma feição desta classe no lugar marcado"]), *extra])


# ---------------------------------------------------------------- leitura de arquivos de correções
def ler_arquivo(arq):
    """JSON, GeoJSON, GeoPackage ou shapefile com os campos do correcoes.geojson."""
    if arq.lower().endswith((".json", ".geojson")):
        try:
            return co.ler_geojson(arq)
        except (ValueError, AttributeError) as e:
            raise co.ErroDeCorrecao(f"{arq} não é um arquivo de correções válido ({e})") from None
    ds, r = _abre(arq), []
    from osgeo import osr
    geo = osr.SpatialReference()
    geo.ImportFromEPSG(4674)
    geo.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    for k in range(ds.GetLayerCount()):
        lyr = ds.GetLayer(k)
        nomes = {lyr.GetLayerDefn().GetFieldDefn(i).GetName().lower() for i in range(lyr.GetLayerDefn().GetFieldCount())}
        if "acao" not in nomes:
            continue
        srs, tr = lyr.GetSpatialRef(), None
        if srs is not None:
            srs = srs.Clone()
            srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
            tr = None if srs.IsSame(geo) else osr.CoordinateTransformation(srs, geo)
        for f in lyr:
            c = {k.lower(): v for k, v in f.items().items() if v not in (None, "")}
            g = f.GetGeometryRef()
            if g is not None:
                g = g.Clone()
                g.FlattenTo2D()
                if tr:
                    g.Transform(tr)
                c["geometria"] = json.loads(g.ExportToJson())
            r.append(c)
    if not r:
        raise co.ErroDeCorrecao(f"{arq} não tem nenhuma correção (falta a coluna acao ou está vazio)")
    return r


# ---------------------------------------------------------------- comparação
class _Plano:
    """Coordenadas em metros, só para medir distâncias e agrupar."""

    def __init__(self, bloco):
        self.x0, self.y0 = bloco[0], bloco[1]
        self.ky = 110600.0
        self.kx = 111320.0 * math.cos(math.radians((bloco[1] + bloco[3]) / 2))

    def __call__(self, p):
        return (p[0] - self.x0) * self.kx, (p[1] - self.y0) * self.ky


def _segmentos(g):
    if g.GetGeometryCount():
        for i in range(g.GetGeometryCount()):
            yield from _segmentos(g.GetGeometryRef(i))
        return
    ps = g.GetPoints(2) or []
    if len(ps) == 1:
        yield ps[0], ps[0]
    for a, b in zip(ps, ps[1:]):
        yield (a, b) if a < b else (b, a)


def _celulas(segs, plano):
    r = set()
    for a, b in segs:
        (x0, y0), (x1, y1) = plano(a), plano(b)
        n = int(max(abs(x1 - x0), abs(y1 - y0)) / (CEL / 2)) + 1
        r.update((math.floor((x0 + (x1 - x0) * k / n) / CEL), math.floor((y0 + (y1 - y0) * k / n) / CEL)) for k in range(n + 1))
    return r


def _feicoes(caminho, faltam):
    """Feições do arquivo com as marcas pedidas: [(camada, marca, fid, segmentos)]."""
    ds, r = _abre(caminho), []
    for cam, q in faltam.items():
        lyr = ds.GetLayerByName(cam)
        if lyr is None:
            continue
        ns, q = _campos(lyr), Counter(q)
        for f in lyr:
            k = _marca(f, ns)
            if q[k] > 0:
                q[k] -= 1
                r.append((cam, k, f.GetFID(), list(_segmentos(f.GetGeometryRef()))))
    return r


def _grupos(saem, entram, plano):
    """Junta em grupos o que sai e o que entra perto um do outro; conta só o pedaço que mudou.

    saem e entram: [(arquivo, feição)]. As cartas entram juntas, para a rua que cruza a divisa mudar dos dois lados.
    """
    cont = Counter()
    for lado, fs in ((1, saem), (-1, entram)):
        for rot, (cam, _, _, segs) in fs:
            for s in segs:
                cont[rot, cam, s] += lado
    tudo = [("sai", f) for f in saem] + [("entra", f) for f in entram]
    pai = list(range(len(tudo)))

    def raiz(i):
        while pai[i] != i:
            pai[i] = pai[pai[i]]
            i = pai[i]
        return i
    dono, cels, pts = {}, [], []
    for i, (_, (rot, (cam, _, _, segs))) in enumerate(tudo):
        mud = [s for s in segs if cont[rot, cam, s]]
        cs = _celulas(mud or [segs[0], segs[-1]], plano)        # só mudou de divisão: valem as pontas
        pts.append({((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) for a, b in mud})
        cels.append(cs)
        for x, y in cs:
            for v in ((x + a, y + b) for a in (-1, 0, 1) for b in (-1, 0, 1)):
                if v in dono:
                    pai[raiz(i)] = raiz(dono[v])
            dono[x, y] = i
    # Polígono que sai e polígono que entra com lado comum são a mesma mancha modificada e vão sempre juntos. A que só ganhou
    # ou perdeu um furo não tem lado próprio alterado: sem isto, metade da troca ficava de fora.
    par = {}
    for i, (_, (rot, (cam, _, _, segs))) in enumerate(tudo):
        for s in segs if cam[-1:].lower() == "a" else ():
            if (rot, cam, s) in par:
                pai[raiz(i)] = raiz(par[rot, cam, s])
            par[rot, cam, s] = i
    r = defaultdict(lambda: {"sai": [], "entra": [], "cel": set(), "pts": set()})
    for i, (lado, f) in enumerate(tudo):
        g = r[raiz(i)]
        g[lado].append(f)
        g["cel"] |= cels[i]
        g["pts"] |= pts[i]
    return list(r.values())


def _zona(c, ger, plano):
    """Teste: a célula fica a até ALCANCE_MM do lugar apontado."""
    g = c.get("geometria")
    if not g:
        x0, y0, x1, y1 = co.caixa_da_folha(c["folha"], ger["bloco"], (ger["origem"], ger["destino"]))
        g = {"type": "Polygon", "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]}
    if g["type"] == "MultiPoint":
        g = {"type": "MultiPoint", "coordinates": [plano(p) for p in g["coordinates"]]}
    elif g["type"] == "Polygon":
        g = {"type": "Polygon", "coordinates": [[plano(p) for p in a] for a in g["coordinates"]]}
    else:
        g = {"type": "MultiPolygon", "coordinates": [[[plano(p) for p in a] for a in q] for q in g["coordinates"]]}
    o = ogr.CreateGeometryFromJson(json.dumps(g))
    raio = ALCANCE_MM * ger["destino"] / 1000
    env = o.GetEnvelope()

    def testa(cel):
        x, y = (cel[0] + .5) * CEL, (cel[1] + .5) * CEL
        if not (env[0] - raio <= x <= env[1] + raio and env[2] - raio <= y <= env[3] + raio):
            return False
        p = ogr.Geometry(ogr.wkbPoint)
        p.AddPoint_2D(x, y)
        return o.Distance(p) <= raio
    return testa


# ---------------------------------------------------------------- gravação
def _area_cobertura(ds, ger, plano):
    """Soma das áreas da cobertura do solo, em m². Só muda se surgir buraco ou sobreposição."""
    c, total = ger["valores"]["cobertura"], 0.0
    padroes = c["agua"] + c["urbana"] + c["demais"]
    for k in range(ds.GetLayerCount()):
        lyr = ds.GetLayer(k)
        if any(fnmatch.fnmatchcase(re.sub("^edgv_", "", lyr.GetName().lower()), p) for p in padroes):
            lyr.ResetReading()
            total += sum(f.GetGeometryRef().GetArea() for f in lyr if f.GetGeometryRef() is not None)
    return total * plano.kx * plano.ky


def _troca(destino, fonte, saem, entram, ger, plano):
    """Tira e põe feições em um arquivo, sem tocar nas demais. Em GeoPackage é uma transação: tudo ou nada."""
    ds, novo = _abre(destino, True), _abre(fonte)
    antes = _area_cobertura(ds, ger, plano)
    transacao = ds.TestCapability(ogr.ODsCTransactions)
    if transacao:
        ds.StartTransaction()
    try:
        mexidas = set()
        for cam, _, fid, _ in saem:
            ds.GetLayerByName(cam).DeleteFeature(fid)
            mexidas.add(cam)
        porcam = defaultdict(list)
        for cam, _, fid, _ in entram:
            porcam[cam].append(fid)
        for cam, fids in porcam.items():
            de, para = novo.GetLayerByName(cam), ds.GetLayerByName(cam)
            if para is None:
                op = ["GEOMETRY_NAME=geom", "FID=fid"] if transacao else ["ENCODING=UTF-8"]
                para = ds.CreateLayer(cam, de.GetSpatialRef(), de.GetGeomType(), op)
                for i in range(de.GetLayerDefn().GetFieldCount()):
                    para.CreateField(de.GetLayerDefn().GetFieldDefn(i))
            d = para.GetLayerDefn()
            kid = next((i for i in range(d.GetFieldCount()) if d.GetFieldDefn(i).GetName().lower() == "id"
                        and d.GetFieldDefn(i).GetType() in (ogr.OFTInteger, ogr.OFTInteger64, ogr.OFTReal)), None)
            prox = 0
            if kid is not None:
                prox = max((f.GetField(kid) or 0 for f in para), default=0)
            for fid in fids:
                f = ogr.Feature(d)
                f.SetFrom(de.GetFeature(fid))
                f.SetFID(-1)
                if kid is not None:
                    prox += 1
                    f.SetField(kid, prox)
                para.CreateFeature(f)
            mexidas.add(cam)
        dif = _area_cobertura(ds, ger, plano) - antes
        if abs(dif) > FOLGA_M2:
            raise co.ErroDeCorrecao(
                f"a correção deixaria {'sobreposição' if dif > 0 else 'buraco'} de {abs(dif) / 1e6:.3f} km² na cobertura do solo de "
                f"{os.path.basename(destino)}. Nada foi gravado: é falha do programa, avise quem o mantém. Para seguir, rode Generalizar "
                "na mesma pasta, que reaplica as correções")
        if transacao:
            ds.CommitTransaction()
    except BaseException:
        if transacao:
            ds.RollbackTransaction()
        raise
    if not transacao:
        for cam in mexidas:
            try:
                ds.ExecuteSQL(f'REPACK "{cam}"')
            except RuntimeError:
                pass            # aberto no QGIS: a feição apagada já não aparece, só o arquivo não encolhe
    ds = novo = None


# ---------------------------------------------------------------- ponto de entrada
def corrigir(pasta, arquivo=None, novas=None, desfazer=(), entradas=None, simular=False, aviso=print,
             progresso=lambda p: None, cancelado=lambda: False):
    """Aplica nas cartas de `pasta` as correções que ainda não foram aplicadas, e desfaz as desativadas.

    arquivo: correções vindas de fora; sem ele vale o correcoes.geojson da pasta.
    simular: diz o que mudaria e não grava nada.
    """
    from qgis.core import QgsVectorLayer
    from .motor import VERSAO, generalizar
    ger = co.geracao(pasta)
    atuais = [{**co.normaliza(c, ger), "id": c.get("id")} for c in co.ler(pasta)]
    # feição desenhada no próprio correcoes.geojson, ainda sem número
    lista = co.junta([c for c in atuais if str(c["id"] or "").isdigit()], [c for c in atuais if not str(c["id"] or "").isdigit()], ger)
    interno = arquivo and os.path.exists(os.path.join(pasta, co.ARQUIVO)) and os.path.samefile(arquivo, os.path.join(pasta, co.ARQUIVO))
    if arquivo and not interno:
        lista = co.junta(lista, ler_arquivo(arquivo), ger)
    if novas:
        lista = co.junta(lista, novas, ger)
    for i in desfazer:
        c = next((c for c in lista if int(c["id"]) == int(i)), None)
        if c is None:
            raise co.ErroDeCorrecao(f"não há correção de número {i}")
        c["ativa"] = "nao"
    antes = {co.marca(c): c for c in ger["aplicadas"]}
    agora = {co.marca(c): c for c in lista if co.ativa(c)}
    mudou = [c for k, c in agora.items() if k not in antes] + [c for k, c in antes.items() if k not in agora]
    if not mudou:
        aviso("Nenhuma correção nova: as cartas já estão com tudo o que está no arquivo.")
        return {"mudancas": 0, "correcoes": lista, "alertas": [], "cartas": {}, "simulacao": simular}
    alertas = []
    camadas = None
    entradas = [entradas] if isinstance(entradas, str) else entradas
    if not entradas:
        entradas = ger["entradas"]
        if not entradas:
            if not ger["camadas"]:
                raise co.ErroDeCorrecao("as cartas vieram de camadas de um banco de dados: informe a pasta com as folhas de origem")
            camadas = [(f, n, QgsVectorLayer(s, n, "ogr")) for f, n, s in ger["camadas"]]
    faltam = [e for e in entradas if not os.path.exists(e)] + [n for _, n, v in camadas or () if not v.isValid()]
    if faltam:
        raise co.ErroDeCorrecao(f"não achei as folhas de origem ({faltam[0]}). Informe a pasta onde elas estão agora")
    if not camadas and _digital(entradas, ger["origem"]) != ger["digital"]:
        alertas.append("as folhas de origem mudaram depois da generalização; só entrou o que está perto das correções")
    if ger["versao"] != VERSAO:
        alertas.append(f"cartas feitas na versão {ger['versao']} e corrigidas na {VERSAO}; só entrou o que está perto das correções")
    if ger.get("qgis") != Qgis.QGIS_VERSION.split("-")[0]:
        alertas.append(f"cartas feitas no QGIS {ger.get('qgis')} e corrigidas no {Qgis.QGIS_VERSION.split('-')[0]}: algumas linhas perto das "
                       "correções podem mudar milímetros. Use o mesmo QGIS para evitar")
    tmp = tempfile.mkdtemp(prefix="generalizador_")
    try:
        aviso(f"Recalculando com {len(agora)} correções ({len(mudou)} novas, trocadas ou desfeitas)")
        rel = generalizar(entradas, tmp, ger["destino"], ger["origem"], None, ger["ajustes"], ger["formato"], camadas,
                          aviso, lambda p: progresso(p * .85), cancelado, list(agora.values()), estrito=False, zips=False)
        novo = co.geracao(tmp)
        plano = _Plano(ger["bloco"])
        zonas = [(c, _zona(c, ger, plano)) for c in mudou]
        aviso("Comparando com as cartas aprovadas")
        trocas, cartas, longe, efeito = {}, {}, 0, defaultdict(Counter)
        lugares, em_cartas = defaultdict(set), defaultdict(set)
        saem, entram, perdidas = [], [], {}
        for rot, arq in ger["arquivos"].items():
            velho, atual = ger["estado"][rot], novo["estado"].get(rot, {})
            cams = set(velho) | set(atual)
            sai = {c: Counter(velho.get(c, ())) - Counter(atual.get(c, ())) for c in cams}
            entra = {c: Counter(atual.get(c, ())) - Counter(velho.get(c, ())) for c in cams}
            sai, entra = ({c: n for c, n in d.items() if n} for d in (sai, entra))
            fs = _feicoes(os.path.join(pasta, arq), sai)
            saem += [(rot, f) for f in fs]
            entram += [(rot, f) for f in _feicoes(os.path.join(tmp, novo["arquivos"][rot]), entra)]
            for cam, n in sai.items():
                falta = n - Counter(f[1] for f in fs if f[0] == cam)
                if falta:
                    perdidas.setdefault(rot, set()).add(cam)
        s, e = defaultdict(list), defaultdict(list)
        t = folhas.TAMANHO[ger["origem"]][0]
        dentro = lambda p: all(1e-7 < v % t < t - 1e-7 for v in p)       # ponto sobre a divisa não diz a folha
        for g in _grupos(saem, entram, plano):
            donas = [co.marca(c) for c, z in zonas if any(map(z, g["cel"]))]
            if not donas:
                longe += len(g["entra"]) + len(g["sai"])
                continue
            for lado, d in (("sai", s), ("entra", e)):
                for rot, f in g[lado]:
                    d[rot].append(f)
                    if rot != "bloco":
                        for c in donas:
                            efeito[c][f[0], lado] += 1
                            em_cartas[c].add(rot)
            for c in donas:
                lugares[c].update(folhas.nomes(*p, ger["origem"]) for p in g["pts"] if dentro(p))
        for rot, arq in ger["arquivos"].items():
            # o que sairia não está mais no arquivo: foi mexido à mão. Trocar assim deixaria sobreposição.
            tocadas = {f[0] for f in e[rot]} & perdidas.get(rot, set())
            if tocadas:
                raise co.ErroDeCorrecao(
                    f"em {arq}, feições de {', '.join(sorted(tocadas))} que a correção trocaria foram alteradas à mão depois da "
                    "generalização. Nada foi gravado: termine esse ajuste à mão ou generalize de novo em outra pasta")
            if s[rot] or e[rot]:
                trocas[rot] = (os.path.join(pasta, arq), os.path.join(tmp, novo["arquivos"][rot]), s[rot], e[rot])
                if rot != "bloco":
                    cartas[rot] = {"sairam": len(s[rot]), "entraram": len(e[rot]),
                                   "classes": sorted({f[0] for f in s[rot] + e[rot]})}
        if longe:
            alertas.append(f"{longe} diferenças longe dos lugares apontados não foram levadas para as cartas")
        feito = {int(k): v for k, v in rel["correcoes"].items()}
        for c in lista:
            k = co.marca(c)
            if not co.ativa(c):
                _anota(c, ())
                continue
            if k in antes and not any(k == co.marca(x) for x in mudou):
                velha = next((x for x in co.ler(pasta) if co.marca(x) == k), {})
                c.update({q: velha.get(q) for q in ("situacao", "resultado")})
                continue
            extra = []
            if feito.get(c["id"]) and not efeito[k]:
                extra.append("a carta não mudou: já estava assim")
            if lugares[k]:
                fo = sorted({mi or inom for inom, mi in lugares[k]})
                extra.append("mudança em " + ", ".join(fo))
            if c["acao"] == "manter":
                m = _motivo(pasta, c)
                if m:
                    extra.append(f"saía por: {m}")
            _anota(c, feito.get(c["id"], []), extra)
            c["mudancas"] = {f"{cam} {lado}": n for (cam, lado), n in sorted(efeito[k].items())}
        alertas += _alerta_moldura(trocas, ger, plano)
        for c in mudou:
            if len(em_cartas[co.marca(c)]) > 1:
                alertas.append(f"a correção {c['id']} mudou mais de uma carta: " + ", ".join(sorted(em_cartas[co.marca(c)])))
        res = {"simulacao": simular, "mudancas": sum(v["sairam"] + v["entraram"] for v in cartas.values()),
               "cartas": cartas, "cartas_intactas": sorted(set(ger["folhas"]) - set(cartas)),
               "correcoes": [{k: v for k, v in c.items() if k != "geometria"} for c in lista], "alertas": alertas}
        for rot, arq in ger["arquivos"].items():
            alvo, fonte = os.path.join(pasta, arq), os.path.join(tmp, novo["arquivos"][rot])
            dif = _area_cobertura(_abre(alvo), ger, plano) - _area_cobertura(_abre(fonte), ger, plano)
            if abs(dif) > FOLGA_M2:
                alertas.append(f"{os.path.basename(alvo)} já tinha {'sobreposição' if dif > 0 else 'buraco'} de {abs(dif) / 1e6:.3f} km² "
                               "na cobertura do solo antes desta correção (defeito da versão 0.7.0 ou edição à mão). Rode Generalizar na mesma "
                               "pasta para refazer a carta com todas as correções; ajustes à mão se perdem")
        if simular:
            return res
        aviso("Gravando só o que mudou")
        copia = {}
        try:
            for rot, (alvo, fonte, fs, fe) in trocas.items():
                copia[alvo] = os.path.join(tmp, "antes_" + os.path.basename(alvo))
                (shutil.copytree if os.path.isdir(alvo) else shutil.copy2)(alvo, copia[alvo])
                _troca(alvo, fonte, fs, fe, ger, plano)
                for c in {f[0] for f in fs + fe}:
                    n = Counter(ger["estado"][rot].get(c, ()))
                    n.subtract(Counter(f[1] for f in fs if f[0] == c))
                    n.update(f[1] for f in fe if f[0] == c)
                    ger["estado"][rot][c] = sorted((+n).elements())
        except Exception as e:
            for alvo, c in copia.items():
                try:
                    (lambda a, b: shutil.copytree(a, b, dirs_exist_ok=True) if os.path.isdir(a) else shutil.copy2(a, b))(c, alvo)
                except OSError:
                    raise co.ErroDeCorrecao(f"a gravação parou no meio em {alvo} e não consegui voltar atrás ({e}). Feche o arquivo no "
                                            "QGIS e generalize de novo") from None
            if isinstance(e, co.ErroDeCorrecao):
                raise
            raise co.ErroDeCorrecao(f"não consegui gravar as cartas ({e}). Nada mudou. Se elas estiverem abertas no QGIS, "
                                    "remova-as do projeto e tente de novo") from None
        ger["aplicadas"] = list(agora.values())
        # o zip sai da carta gravada, com os ajustes feitos à mão; carta anterior à 0.8.0 ainda não tinha zip
        refaz = set(ger["folhas"]) if ger.get("zips") is None else set(ger["zips"]) & set(trocas)
        quais = {k: v for k, v in bdgex.cartas_do_bloco(ger["bloco"], ger["destino"]).items() if k in refaz}
        if quais:
            aviso("Refazendo os zips no padrão do BDGEx")
        res["zips"], mais = bdgex.grava_zips(pasta, quais, ger["folhas"], ger["destino"], ger.get("nomes") or {},
                                             ger.get("larguras") or novo["larguras"])
        alertas += mais
        ger["zips"] = {**(ger.get("zips") or {}), **res["zips"]}
        _grava_geracao(pasta, ger)
        co.grava(pasta, lista)
        for a in ("relatorio.json", "relatorio.md", "contagem_por_folha.csv", "pendencias.gpkg", co.RETIRADAS):
            try:
                if os.path.exists(os.path.join(tmp, a)):
                    shutil.copy2(os.path.join(tmp, a), os.path.join(pasta, a))
            except OSError:
                alertas.append(f"{a} não foi atualizado porque está aberto em outro programa")
        _relatorio(pasta, res)
        progresso(100)
        return res
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _motivo(pasta, c):
    """Por que a feição apontada tinha saído."""
    g = c.get("geometria")
    if not g or g["type"] != "MultiPoint" or not os.path.exists(os.path.join(pasta, co.RETIRADAS)):
        return ""
    try:
        r, _ = co.consultar(pasta, em=g["coordinates"][0], raio_mm=1, classe=c["classe"], so_retiradas=True, maximo=1)
    except co.ErroDeCorrecao:
        return ""
    return r[0]["situacao"][6:] if r else ""


def _alerta_moldura(trocas, ger, plano):
    """Mudança encostada no limite das cartas geradas: a vizinha não está aqui para ser corrigida junto."""
    b = ger["bloco"]
    x, y = set(), set()
    for rot, (_, _, s, e) in trocas.items():
        if rot == "bloco" and len(trocas) > 1:
            continue
        c = Counter()
        for lado, fs in ((1, s), (-1, e)):
            for f in fs:
                for sg in f[3]:
                    for p in sg:
                        if min(abs(p[0] - b[0]), abs(p[0] - b[2]), abs(p[1] - b[1]), abs(p[1] - b[3])) < 1e-7:
                            c[f[0], p] += lado
        (x if any(c.values()) else y).add(rot)
    return [f"a mudança toca o limite externo de {', '.join(sorted(x))}: confira a continuação na carta vizinha, que não faz parte "
            "deste lote"] if x else []


def _relatorio(pasta, res):
    L = ["# Correção dirigida", ""]
    for k, v in res["cartas"].items():
        L.append(f"- {k}: saíram {v['sairam']} e entraram {v['entraram']} feições ({', '.join(v['classes'])})")
    for k in res["cartas_intactas"]:
        L.append(f"- {k}: não mudou")
    if res.get("zips"):
        L += ["", "Zips refeitos, ao lado desta pasta:", ""] + [f"- {z}" for z in res["zips"].values()]
    L += ["", "| Nº | Ação | Classe | Pedido | Situação | Resultado |", "|---|---|---|---|---|---|"]
    for c in res["correcoes"]:
        L.append("| " + " | ".join(str(c.get(k) or "").replace("|", "/") for k in ("id", "acao", "classe", "pedido", "situacao", "resultado")) + " |")
    if res["alertas"]:
        L += ["", "## Atenção", ""] + [f"- {a}" for a in res["alertas"]]
    with open(os.path.join(pasta, "relatorio_correcoes.md"), "w", encoding="utf-8") as fp:
        fp.write("\n".join(L) + "\n")
