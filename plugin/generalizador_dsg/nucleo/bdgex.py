"""Zip de cada carta generalizada no padrão do BDGEx: shapefiles na raiz do zip, sem subpastas, e o nome
SCN_Carta_Topografica_Vetorial_EDGV_3.0-<NOME>-<INOM>-<ESCALA>.zip, como nas cartas baixadas de lá."""
import os
import re
import shutil
import tempfile
import zipfile

from osgeo import gdal, ogr

from . import folhas

PREFIXO = "SCN_Carta_Topografica_Vetorial_EDGV_3.0"
SELO = b"Generalizador DSG"       # comentário do zip: diz que o arquivo é nosso e pode ser refeito
PARTES = (".cpg", ".dbf", ".prj", ".shp", ".shx")


def nome_zip(nome, inom, escala):
    limpo = "".join(c for c in str(nome or "").upper() if c.isalnum() or c == "-").strip("-")
    return f"{PREFIXO}-{limpo or inom}-{inom}-{escala // 1000}.000.zip"


def _chave(t):
    return re.sub(r"^MI[\s_-]*|\s", "", t.strip().upper())


def nomes_das_cartas(texto, cartas):
    """'1644-1=PALMAS; 1644-3=LAJEADO', ou só o nome quando há uma carta. -> ({rótulo: nome}, avisos)"""
    r, avisos = {}, []
    de = {}
    for rot, v in cartas.items():
        de[_chave(rot)] = de[_chave(v["inom"])] = rot
    for item in filter(str.strip, re.split(r"[;\n]", texto or "")):
        k, igual, nome = item.partition("=")
        if not igual and len(cartas) == 1:
            r[next(iter(cartas))] = item.strip()
        elif igual and _chave(k) in de:
            r[de[_chave(k)]] = nome.strip()
        elif igual:
            avisos.append(f"nome da carta \"{item.strip()}\" não foi usado: {k.strip()} não está entre as cartas geradas "
                          f"({', '.join(sorted(cartas))})")
        else:
            avisos.append(f"nome da carta \"{item.strip()}\" não foi usado: com mais de uma carta, escreva o MI antes, como em 1644-1=PALMAS")
    return r, avisos


def _shapefiles(fonte, pasta, larguras):
    """Converte a carta gravada em shapefiles; as camadas auxiliares ficam de fora."""
    gdal.UseExceptions()
    ds = gdal.OpenEx(fonte, gdal.OF_VECTOR)
    drv, feitas = ogr.GetDriverByName("ESRI Shapefile"), []
    for k in range(ds.GetLayerCount()):
        lyr = ds.GetLayer(k)
        nome = lyr.GetName()
        if nome.lower().startswith("aux_") or not lyr.GetFeatureCount():
            continue
        tipo = {"p": ogr.wkbMultiPoint, "l": ogr.wkbLineString, "a": ogr.wkbPolygon}[nome[-1].lower()]
        sai = drv.CreateDataSource(os.path.join(pasta, nome + ".shp"))
        para = sai.CreateLayer(nome, lyr.GetSpatialRef(), tipo, ["ENCODING=UTF-8"])
        d, larg = lyr.GetLayerDefn(), larguras.get(nome, {})
        for i in range(d.GetFieldCount()):
            c = d.GetFieldDefn(i)
            n = ogr.FieldDefn(c.GetName(), c.GetType())
            w, p = larg.get(c.GetName()) or (c.GetWidth(), c.GetPrecision())
            if c.GetType() == ogr.OFTString:
                w, p = min(w or 254, 254), 0
            n.SetWidth(w)
            n.SetPrecision(p)
            para.CreateField(n)
        dp = para.GetLayerDefn()
        for f in lyr:
            g = ogr.Feature(dp)
            for i in range(d.GetFieldCount()):       # por posição: o shapefile corta nomes com mais de 10 letras
                if f.IsFieldSetAndNotNull(i):
                    g.SetField(i, f.GetField(i))
            g.SetGeometry(f.GetGeometryRef())
            para.CreateFeature(g)
        para = sai = None
        feitas.append(nome)
    return sorted(feitas)


def empacota(fonte, destino, larguras=None):
    """Grava em `destino` o zip da carta que está em `fonte` (GeoPackage ou pasta de shapefiles)."""
    if os.path.exists(destino):
        try:
            with zipfile.ZipFile(destino) as z:
                nosso = z.comment == SELO
        except (OSError, zipfile.BadZipFile):
            nosso = False
        if not nosso:
            raise OSError("já existe um arquivo com esse nome que não foi feito pelo generalizador; mova-o e gere de novo")
    tmp = tempfile.mkdtemp(prefix="generalizador_zip_")
    novo = destino + ".novo"
    try:
        feitas = _shapefiles(fonte, tmp, larguras or {})
        with zipfile.ZipFile(novo, "w", zipfile.ZIP_DEFLATED) as z:
            z.comment = SELO
            for n in feitas:
                for ext in PARTES:
                    z.write(os.path.join(tmp, n + ext), n + ext)
        os.replace(novo, destino)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        if os.path.exists(novo):
            os.remove(novo)


def grava_zips(pasta, cartas, arquivos, escala, nomes, larguras):
    """Um zip por carta, ao lado da pasta de saída. -> ({rótulo: nome do zip}, avisos)"""
    fora = os.path.dirname(os.path.abspath(pasta))
    r, avisos = {}, []
    for rot, v in cartas.items():
        z = nome_zip(nomes.get(rot) or v["mi"], v["inom"], escala)
        try:
            empacota(os.path.join(pasta, arquivos[rot]), os.path.join(fora, z), larguras)
            r[rot] = z
        except (OSError, RuntimeError) as e:
            avisos.append(f"{rot}: o zip do BDGEx não foi gravado em {fora} ({z}): {e}")
    return r, avisos


def cartas_do_bloco(bloco, escala):
    """{rótulo: mi e inom} das cartas de um bloco, para cartas geradas antes de existir o zip."""
    r = {}
    for c in folhas.celulas(*bloco, escala):
        inom, mi = folhas.nomes((c[0] + c[2]) / 2, (c[1] + c[3]) / 2, escala)
        r[f"MI_{mi}" if mi else inom] = {"inom": inom, "mi": mi}
    return r
