"""Leitura das folhas e gravação do resultado na mesma modelagem da entrada."""
import glob
import json
import os
import re
import zipfile

from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                       QgsCoordinateTransformContext, QgsFeature, QgsField, QgsFields, QgsGeometry,
                       QgsLineString, QgsMultiLineString, QgsMultiPoint, QgsMultiPolygon, QgsPoint,
                       QgsPolygon, QgsVectorFileWriter, QgsVectorLayer, QgsWkbTypes)

from .base import Feicao, partes, sem_repetidos
from .folhas import nomes

TIPOS = {0: "P", 1: "L", 2: "A"}
SUFIXO = {"P": "_p", "L": "_l", "A": "_a"}


def _int(e):
    return int(e.value) if hasattr(e, "value") else int(e)


def ja_gerado(pasta, origem):
    """Teste que diz se um arquivo da pasta de entrada é resultado de outra rodada, e não folha de origem.

    Cartas de outra escala ficam de fora. Na mesma escala vale a pasta de saída, e não o zip feito a partir dela.
    """
    fora, zips = [], set()
    for g in glob.glob(os.path.join(glob.escape(pasta), "**", "geracao.json"), recursive=True):
        try:
            with open(g, encoding="utf-8") as fp:
                d = json.load(fp)
            d, destino, nomes = os.path.dirname(g), d["destino"], list((d.get("zips") or {}).values())
        except (OSError, ValueError, KeyError, AttributeError):
            continue
        if destino != origem:
            fora.append(os.path.normpath(d) + os.sep)
        zips.update(os.path.normpath(os.path.join(d, "..", z)) for z in nomes)

    def testa(c):
        b, n = os.path.basename(c), os.path.normpath(c)
        m = re.search(r"-(\d+)\.000\.zip$", b.lower())
        return (b.startswith(("bloco_continuo_", "pendencias", "retiradas", "correcoes")) or n in zips
                or bool(m) and int(m.group(1)) * 1000 != origem or any(n.startswith(f) for f in fora))
    return testa


def listar_fontes(entradas, origem=25000):
    """[(rótulo da folha, nome da camada, uri)] de pastas, .shp, .gpkg e .zip."""
    r, vistos = [], set()

    def um(c, rot, da_pasta=False):
        k = os.path.normcase(os.path.abspath(c))
        if k in vistos:              # o mesmo arquivo na pasta e na lista
            return
        vistos.add(k)
        b = c.lower()
        if b.endswith(".shp"):
            r.append((rot or os.path.basename(os.path.dirname(c)), os.path.basename(c)[:-4], c))
        elif b.endswith(".gpkg"):
            vl = QgsVectorLayer(c, "x", "ogr")   # a variável mantém o provedor vivo
            for s in vl.dataProvider().subLayers():
                n = s.split("!!::!!")[1]
                if not re.search(r"_[pla]$", n.lower()):
                    continue
                r.append((rot or os.path.basename(c)[:-5], n, f"{c}|layername={n}"))
        elif b.endswith(".zip"):
            try:
                with zipfile.ZipFile(c) as z:
                    dentro = z.namelist()
            except (OSError, zipfile.BadZipFile) as e:
                raise ValueError(f"Não consegui abrir o zip {c}: {e}. Baixe ou copie o arquivo de novo.") from None
            antes = len(r)
            for n in dentro:
                if n.lower().endswith(".shp") and "__macosx" not in n.lower():
                    r.append(("/".join([os.path.basename(c)[:-4], *n.split("/")[:-1]]), os.path.basename(n)[:-4],
                              "/vsizip/" + os.path.abspath(c).replace("\\", "/") + "/" + n))
            if len(r) == antes and not da_pasta:      # na pasta podem estar outros zips, como os de cartas matriciais
                raise ValueError(f"O zip {c} não tem shapefiles. Use os .zip das cartas vetoriais, como vêm do BDGEx.")

    for e in entradas:
        if os.path.isdir(e):
            achou = sorted(set(glob.glob(os.path.join(glob.escape(e), "**", "*"), recursive=True)))
            gerado = ja_gerado(e, origem)
            for c in achou:
                if not gerado(c):
                    um(c, None, True)
        else:
            um(e, None)
    return r


def normaliza(nome):
    n = nome.lower()
    return n[5:] if n.startswith("edgv_") else n


class Dados:
    """Conjunto lido: feições em graus, esquema e nome original de cada camada."""

    def __init__(self):
        self.campos = {}     # camada -> QgsFields
        self.nomes = {}      # camada -> nome original
        self.brutas = []     # (camada, atributos, QgsGeometry em graus, origem)
        self.lidas = {}      # camada -> {folha: campos que ela traz}
        self.caixas = {}     # folha -> [xmin, ymin, xmax, ymax]
        self.crs = QgsCoordinateReferenceSystem("EPSG:4674")

    def ler_camada(self, vl, folha, nome):
        cam = normaliza(nome)
        t = TIPOS.get(_int(vl.geometryType()))
        if t is None or not cam.endswith(SUFIXO[t]) or cam.startswith("aux_"):
            return 0
        if cam not in self.campos:
            self.campos[cam] = QgsFields(vl.fields())
            self.nomes[cam] = nome
        # o esquema é a união dos esquemas das folhas: campo que falta em uma fica vazio nela
        conhecidos = {c.name().lower(): c.name() for c in self.campos[cam]}
        for c in vl.fields():
            if c.name().lower() not in conhecidos:
                self.campos[cam].append(c)
                conhecidos[c.name().lower()] = c.name()
        self.lidas.setdefault(cam, {}).setdefault(folha, set()).update(c.name().lower() for c in vl.fields())
        tr = None
        if vl.crs().isValid() and vl.crs() != self.crs:
            tr = QgsCoordinateTransform(vl.crs(), self.crs, QgsCoordinateTransformContext())
        nomes = [c.name() for c in vl.fields()]
        n = 0
        for ft in vl.getFeatures():
            g = ft.geometry()
            if g.isNull() or g.isEmpty():
                continue
            if tr:
                g.transform(tr)
            atr = {conhecidos[k.lower()]: v for k, v in zip(nomes, ft.attributes())}
            self.brutas.append((cam, atr, g, f"{folha}:{nome}:{ft.id()}"))
            b = g.boundingBox()
            c = self.caixas.setdefault(folha, [999, 999, -999, -999])
            c[0], c[1] = min(c[0], b.xMinimum()), min(c[1], b.yMinimum())
            c[2], c[3] = max(c[2], b.xMaximum()), max(c[3], b.yMaximum())
            n += 1
        return n

    def ler(self, entradas, aviso=lambda t: None, origem=25000):
        for folha, nome, uri in listar_fontes(entradas, origem):
            vl = QgsVectorLayer(uri, nome, "ogr")
            if not vl.isValid():
                aviso(f"Camada inválida, ignorada: {uri}")
                continue
            self.ler_camada(vl, folha, nome)

    def ordena(self, escala):
        """Ordem pelo INOM da folha e pela classe: o resultado não depende de como a entrada foi escolhida."""
        inom = {f: nomes((c[0] + c[2]) / 2, (c[1] + c[3]) / 2, escala)[0] for f, c in self.caixas.items()}
        do = [(inom[o.rsplit(":", 2)[0]], self.nomes[cam]) for cam, _, _, o in self.brutas]
        self.brutas = [self.brutas[i] for i in sorted(range(len(do)), key=do.__getitem__)]
        self.campos = {k: self.campos[k] for k in sorted(self.campos, key=self.nomes.get)}

    def larguras(self):
        """{camada: {campo: (tamanho, decimais)}} da origem; o GeoPackage não guarda o tamanho dos números."""
        return {self.nomes[cam]: {c.name(): (c.length(), c.precision()) for c in cs if c.length() > 0}
                for cam, cs in self.campos.items()}

    def campos_que_faltam(self):
        """[(camada, campo, folhas sem ele)] quando as folhas trazem esquemas diferentes."""
        r = []
        for cam, fo in self.lidas.items():
            for c in self.campos[cam]:
                sem = [os.path.basename(k.rstrip("/\\")) for k, cs in fo.items() if c.name().lower() not in cs]
                if sem and c.name().lower() not in ("id", "fid", "ogc_fid"):
                    r.append((self.nomes[cam], c.name(), sorted(sem)))
        return r

    def feicoes(self, proj):
        """Converte para coordenadas inteiras. Devolve (feições, quantas geometrias corrigidas)."""
        r, corr = [], 0

        def ll(pts):
            return sem_repetidos([proj.ida(p.x(), p.y()) for p in pts])

        vazios = {cam: dict.fromkeys(c.name() for c in cs) for cam, cs in self.campos.items()}
        for cam, atr, g, orig in self.brutas:
            atr = {**vazios[cam], **atr}
            t = cam[-1].upper()
            if t == "A" and not g.isGeosValid():
                g = g.makeValid()
                corr += 1
            for q in g.asGeometryCollection():
                gt = _int(QgsWkbTypes.geometryType(q.wkbType()))
                if TIPOS.get(gt) != t:
                    continue
                if t == "P":
                    pts = q.asMultiPoint() if q.isMultipart() else [q.asPoint()]
                    r += [Feicao(cam, dict(atr), "P", proj.ida(p.x(), p.y()), [orig]) for p in pts]
                elif t == "L":
                    for lin in (q.asMultiPolyline() if q.isMultipart() else [q.asPolyline()]):
                        c = ll(lin)
                        if len(c) >= 2:
                            r.append(Feicao(cam, dict(atr), "L", c, [orig]))
                else:
                    for pol in (q.asMultiPolygon() if q.isMultipart() else [q.asPolygon()]):
                        an = [a for a in (ll(x) for x in pol) if len(a) >= 4]
                        if an:
                            r.append(Feicao(cam, dict(atr), "A", an, [orig]))
        return r, corr

    def camada_gemea(self, camada, tipo):
        """Garante o esquema da camada de mesma classe com outra primitiva (ex.: _a -> _p)."""
        nova = camada[:-2] + SUFIXO[tipo]
        if nova not in self.campos:
            self.campos[nova] = QgsFields(self.campos[camada])
            n = self.nomes[camada]
            s = SUFIXO[tipo]
            self.nomes[nova] = n[:-2] + (s.upper() if n[-1].isupper() else s)
        return nova


def _wkt(f, proj):
    def v(p):
        x, y = proj.volta(p)
        return QgsPoint(x, y)
    if f.tipo == "P":
        m = QgsMultiPoint()
        m.addGeometry(v(f.c))
    elif f.tipo == "L":
        m = QgsMultiLineString()
        m.addGeometry(QgsLineString([v(p) for p in f.c]))
    else:
        m = QgsMultiPolygon()
        pol = QgsPolygon()
        pol.setExteriorRing(QgsLineString([v(p) for p in f.c[0]]))
        for h in f.c[1:]:
            pol.addInteriorRing(QgsLineString([v(p) for p in h]))
        m.addGeometry(pol)
    return QgsGeometry(m)


def _tipo_multi(t):
    w = getattr(QgsWkbTypes, "Type", QgsWkbTypes)
    return {"P": w.MultiPoint, "L": w.MultiLineString, "A": w.MultiPolygon}[t]


def grava_camada(caminho, nome, campos, feicoes, proj, tipo, crs, formato="GPKG", novo=False):
    """Grava uma camada; atributos fora do esquema são ignorados e ID é renumerado."""
    op = QgsVectorFileWriter.SaveVectorOptions()
    if formato == "GPKG":
        op.driverName, op.layerName = "GPKG", nome
        op.layerOptions = ["GEOMETRY_NAME=geom", "FID=fid"]
        acao = getattr(QgsVectorFileWriter, "ActionOnExistingFile", QgsVectorFileWriter)
        op.actionOnExistingFile = acao.CreateOrOverwriteFile if novo else acao.CreateOrOverwriteLayer
        destino = caminho
        campos = QgsFields(campos)
        k = campos.lookupField("fid")
        if k >= 0:
            campos.remove(k)
    else:
        op.driverName, op.fileEncoding = "ESRI Shapefile", "UTF-8"
        destino = os.path.join(caminho, nome + ".shp")
    w = QgsVectorFileWriter.create(destino, campos, _tipo_multi(tipo), crs,
                                   QgsCoordinateTransformContext(), op)
    erro = getattr(QgsVectorFileWriter, "WriterError", QgsVectorFileWriter)
    if w.hasError() != erro.NoError:
        raise RuntimeError(f"{destino} ({nome}): {w.errorMessage()}")
    nomes = [c.name() for c in campos]
    for i, f in enumerate(feicoes, 1):
        ft = QgsFeature(campos)
        baixo = {k.lower(): v for k, v in f.atr.items()}
        vals = [baixo.get(n.lower()) for n in nomes]
        for k, n in enumerate(nomes):
            if n.lower() == "id" and campos[k].isNumeric():
                vals[k] = i
        ft.setAttributes(vals)
        ft.setGeometry(_wkt(f, proj))
        if not w.addFeature(ft):
            raise RuntimeError(f"{nome}: {w.errorMessage()}")
    del w
