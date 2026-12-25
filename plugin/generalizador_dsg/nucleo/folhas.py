"""Articulação sistemática (MI e INOM) das folhas 1:250.000 a 1:25.000."""
import csv
import os

# escala -> (largura, altura) em graus
TAMANHO = {250000: (1.5, 1.0), 100000: (0.5, 0.5), 50000: (0.25, 0.25), 25000: (0.125, 0.125)}
_MI = {}


def _tabela():
    if not _MI:
        p = os.path.join(os.path.dirname(os.path.dirname(__file__)), "dados", "MI100.csv")
        with open(p, encoding="utf-8") as fp:
            for lin in csv.DictReader(fp, delimiter=";"):
                _MI[lin["inom"]] = str(int(lin["mi"])) if lin["mi"].isdigit() else lin["mi"]
    return _MI


def _corta(x, y, dx, dy, nx, ny):
    """Índice da subdivisão a partir do canto NO e o novo canto SO."""
    i = min(int(x / dx + 1e-9), nx - 1)
    j = min(int(y / dy + 1e-9), ny - 1)
    return i, ny - 1 - j, i * dx, j * dy


def nomes(lon, lat, escala):
    """(INOM, MI) da folha que contém o ponto."""
    sul = lat < 0
    faixa = int(-lat // 4) if sul else int(lat // 4)
    y0 = -(faixa + 1) * 4 if sul else faixa * 4
    fuso = int((lon + 180) // 6) + 1
    x, y = lon - ((fuso - 1) * 6 - 180), lat - y0
    inom = f"{'S' if sul else 'N'}{chr(65 + faixa)}-{fuso}"
    for dx, dy, nx, ny, rot in ((3, 2, 2, 2, "VXYZ"), (1.5, 1, 2, 2, "ABCD")):
        i, j, ax, ay = _corta(x, y, dx, dy, nx, ny)
        inom += "-" + rot[j * nx + i]
        x, y = x - ax, y - ay
    if escala == 250000:
        return inom, None
    i, j, ax, ay = _corta(x, y, .5, .5, 3, 2)
    inom += "-" + ("I", "II", "III", "IV", "V", "VI")[j * 3 + i]
    mi = _tabela().get(inom)
    x, y = x - ax, y - ay
    if escala == 100000:
        return inom, mi
    i, j, ax, ay = _corta(x, y, .25, .25, 2, 2)
    s = f"-{j * 2 + i + 1}"
    inom, mi = inom + s, mi and mi + s
    x, y = x - ax, y - ay
    if escala == 50000:
        return inom, mi
    i, j, _, _ = _corta(x, y, .125, .125, 2, 2)
    s = "-" + ("NO", "NE", "SO", "SE")[j * 2 + i]
    return inom + s, mi and mi + s


def celulas(xmin, ymin, xmax, ymax, escala):
    """Folhas da escala cobertas (mais da metade em cada eixo) pelo retângulo: [(x0,y0,x1,y1)]."""
    dx, dy = TAMANHO[escala]
    r = []
    i = int((xmin + 180) // dx)
    while -180 + i * dx < xmax:
        x0 = -180 + i * dx
        j = int((ymin + 90) // dy)
        while -90 + j * dy < ymax:
            y0 = -90 + j * dy
            if min(xmax, x0 + dx) - max(xmin, x0) > dx / 2 and min(ymax, y0 + dy) - max(ymin, y0) > dy / 2:
                r.append((x0, y0, x0 + dx, y0 + dy))
            j += 1
        i += 1
    return r
