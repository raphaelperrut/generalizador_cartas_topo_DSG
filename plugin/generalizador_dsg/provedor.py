import os

from qgis.core import QgsProcessingProvider
from qgis.PyQt.QtGui import QIcon

from .algoritmo import Corrigir, Generalizar


class Provedor(QgsProcessingProvider):
    def loadAlgorithms(self):
        self.addAlgorithm(Generalizar())
        self.addAlgorithm(Corrigir())

    def id(self):
        return "generalizador_dsg"

    def name(self):
        return "Generalizador DSG"

    @staticmethod
    def caminho_icone():
        return os.path.join(os.path.dirname(__file__), "icone.svg")

    def icon(self):
        return QIcon(self.caminho_icone())
