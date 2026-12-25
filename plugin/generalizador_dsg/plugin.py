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
        self.iface, self.provedor, self.acao = iface, None, None

    def initProcessing(self):
        self.provedor = Provedor()
        QgsApplication.processingRegistry().addProvider(self.provedor)

    def initGui(self):
        self.initProcessing()
        self.acao = QAction(QIcon(self.provedor.caminho_icone()), "Generalizar cartas...", self.iface.mainWindow())
        self.acao.triggered.connect(self.abrir)
        self.iface.addPluginToVectorMenu("Generalizador DSG", self.acao)

    def abrir(self):
        from qgis import processing
        processing.execAlgorithmDialog("generalizador_dsg:generalizar")

    def unload(self):
        if self.acao:
            self.iface.removePluginVectorMenu("Generalizador DSG", self.acao)
        if self.provedor:
            QgsApplication.processingRegistry().removeProvider(self.provedor)
