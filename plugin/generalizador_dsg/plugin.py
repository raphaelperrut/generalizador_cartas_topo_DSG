"""Registra o provedor de Processing e o item de menu."""
from qgis.core import QgsApplication
from qgis.PyQt.QtGui import QIcon

try:                                   # Qt 6 (QGIS 4)
    from qgis.PyQt.QtGui import QAction
except ImportError:                    # Qt 5 (QGIS 3)
    from qgis.PyQt.QtWidgets import QAction

from .provedor import Provedor


class PluginGeneralizador:
    def __init__(self, iface):
        self.iface, self.provedor, self.acoes = iface, None, []

    def initProcessing(self):
        self.provedor = Provedor()
        QgsApplication.processingRegistry().addProvider(self.provedor)

    def initGui(self):
        self.initProcessing()
        for texto, alg in (("Generalizar cartas...", "generalizar"), ("Corrigir cartas generalizadas...", "corrigir")):
            a = QAction(QIcon(self.provedor.caminho_icone()), texto, self.iface.mainWindow())
            a.triggered.connect(lambda _=False, alg=alg: self.abrir(alg))
            self.iface.addPluginToVectorMenu("Generalizador DSG", a)
            self.acoes.append(a)

    def abrir(self, alg):
        from qgis import processing
        processing.execAlgorithmDialog("generalizador_dsg:" + alg)

    def unload(self):
        for a in self.acoes:
            self.iface.removePluginVectorMenu("Generalizador DSG", a)
        if self.provedor:
            QgsApplication.processingRegistry().removeProvider(self.provedor)
