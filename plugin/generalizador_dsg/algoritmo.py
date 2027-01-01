"""Algoritmo do Processing: a mesma função usada pela linha de comando e pelo agente."""
import glob
import os
import re

from qgis.core import (QgsProcessing, QgsProcessingAlgorithm, QgsProcessingException, QgsProcessingOutputFile,
                       QgsProcessingOutputNumber,
                       QgsProcessingParameterBoolean, QgsProcessingParameterEnum, QgsProcessingParameterFile,
                       QgsProcessingParameterFolderDestination, QgsProcessingParameterMultipleLayers,
                       QgsProcessingParameterNumber, QgsProcessingParameterString, QgsProcessingUtils, QgsProject, QgsVectorLayer)

ESCALAS = [("1:25.000 para 1:50.000", 25000, 50000), ("1:50.000 para 1:100.000 (em teste)", 50000, 100000)]


class Generalizar(QgsProcessingAlgorithm):
    PASTA, ZIPS, CAMADAS, ESCALA, EQUID, REGRAS, FORMATO, ZIPAR, NOMES, CARREGAR, SAIDA, RELATORIO = (
        "PASTA", "ZIPS", "CAMADAS", "ESCALA", "EQUIDISTANCIA", "REGRAS", "FORMATO", "ZIPAR", "NOMES", "CARREGAR", "SAIDA", "RELATORIO")

    def name(self):
        return "generalizar"

    def displayName(self):
        return "Generalizar cartas topográficas"

    def createInstance(self):
        return Generalizar()

    def shortHelpString(self):
        return ("Une as folhas de origem, generaliza as feições e grava uma base por folha de destino, "
                "na mesma modelagem EDGV da entrada.\n\n"
                "Entrada: uma pasta com as folhas (shapefiles em subpastas, os .zip do BDGEx ou GeoPackages), "
                "os próprios arquivos .zip do BDGEx, um ou vários, ou camadas do projeto. Os dados de entrada nunca são "
                "alterados.\n\n"
                "Saída: a pasta com os vetores e, ao lado dela, um .zip por carta generalizada no padrão do BDGEx "
                "(SCN_Carta_Topografica_Vetorial_EDGV_3.0-NOME-INOM-ESCALA.zip, com os shapefiles). Quem altera a carta à mão "
                "depois precisa refazer o zip.\n\n"
                "Nome das cartas: entra no nome do zip. Com mais de uma carta, escreva 1644-1=PALMAS; 1644-3=LAJEADO. Vazio usa "
                "o MI.\n\n"
                "Equidistância: 0 usa o padrão, 20 m em 1:50.000 e 40 m em 1:100.000.\n\n"
                "Regras: arquivo JSON opcional só com o que muda em relação a regras/regras_padrao.json.\n\n"
                "Ao final, leia o relatorio.md da pasta de saída e a camada pendencias.\n\n"
                "Carta reprovada: não generalize de novo. Use \"Corrigir cartas generalizadas\", que muda só o que foi "
                "apontado. Se gerar de novo na mesma pasta, as correções já feitas são reaplicadas.")

    def initAlgorithm(self, config=None):
        pasta = getattr(QgsProcessingParameterFile, "Behavior", QgsProcessingParameterFile).Folder
        self.addParameter(QgsProcessingParameterFile(self.PASTA, "Pasta com as folhas de origem",
                                                     behavior=pasta, optional=True))
        tipos = getattr(QgsProcessing, "SourceType", QgsProcessing)
        self.addParameter(QgsProcessingParameterMultipleLayers(
            self.ZIPS, "Ou arquivos .zip das folhas, como vêm do BDGEx (um ou vários)", tipos.TypeFile, optional=True))
        self.addParameter(QgsProcessingParameterMultipleLayers(
            self.CAMADAS, "Ou camadas EDGV já abertas no projeto", tipos.TypeVectorAnyGeometry, optional=True))
        self.addParameter(QgsProcessingParameterEnum(self.ESCALA, "Escalas", [e[0] for e in ESCALAS], defaultValue=0))
        self.addParameter(QgsProcessingParameterNumber(self.EQUID, "Equidistância das curvas em metros (0 = padrão da escala)",
                                                       defaultValue=0, minValue=0))
        self.addParameter(QgsProcessingParameterFile(self.REGRAS, "Ajustes das regras (JSON)", extension="json",
                                                     optional=True))
        self.addParameter(QgsProcessingParameterEnum(self.FORMATO, "Formato de saída", ["GeoPackage", "Shapefile"],
                                                     defaultValue=0))
        self.addParameter(QgsProcessingParameterBoolean(
            self.ZIPAR, "Gerar também um .zip por carta no padrão do BDGEx, ao lado da pasta de saída", defaultValue=True))
        self.addParameter(QgsProcessingParameterString(
            self.NOMES, "Nome das cartas para o .zip (ex.: 1644-1=PALMAS; 1644-3=LAJEADO; vazio = MI)", optional=True))
        self.addParameter(QgsProcessingParameterBoolean(self.CARREGAR, "Abrir o resultado no projeto", defaultValue=True))
        self.addParameter(QgsProcessingParameterFolderDestination(self.SAIDA, "Pasta de saída"))
        self.addOutput(QgsProcessingOutputFile(self.RELATORIO, "Relatório"))

    def processAlgorithm(self, parameters, context, feedback):
        from .nucleo.motor import Cancelado, generalizar
        pasta = self.parameterAsString(parameters, self.PASTA, context)
        camadas = self.parameterAsLayerList(parameters, self.CAMADAS, context)
        zips = [z for z in self.parameterAsFileList(parameters, self.ZIPS, context) if z]
        if not pasta and not zips and not camadas:
            raise QgsProcessingException("Informe a pasta das folhas, os arquivos .zip ou as camadas do projeto.")
        for z in zips:
            if not z.lower().endswith(".zip"):
                raise QgsProcessingException(f"{z} não é um arquivo .zip.")
            if not os.path.isfile(z):
                raise QgsProcessingException(f"Não achei o arquivo {z}.")
        _, orig, dest = ESCALAS[self.parameterAsEnum(parameters, self.ESCALA, context)]
        eq = self.parameterAsInt(parameters, self.EQUID, context)
        saida = self.parameterAsString(parameters, self.SAIDA, context)
        if pasta and os.path.abspath(saida).startswith(os.path.abspath(pasta) + os.sep):
            feedback.pushInfo("Aviso: a saída fica dentro da pasta de entrada; mova-a antes de rodar de novo.")
        zipar = self.parameterAsBool(parameters, self.ZIPAR, context)
        try:
            rel = generalizar(
                ([pasta] if pasta else []) + zips, saida, dest, orig,
                self.parameterAsString(parameters, self.REGRAS, context) or None,
                {"curvas": {"equidistancia": eq}} if eq else None,
                "SHP" if self.parameterAsEnum(parameters, self.FORMATO, context) else "GPKG",
                [self._identifica(c) for c in camadas],
                feedback.pushInfo, feedback.setProgress, feedback.isCanceled,
                zips=zipar, nomes=self.parameterAsString(parameters, self.NOMES, context))
        except Cancelado:
            return {}
        except ValueError as e:
            raise QgsProcessingException(str(e))
        for a in rel["alertas"]:
            feedback.reportError(a)
        fora = os.path.dirname(os.path.abspath(saida))
        for z in rel["zips"].values():
            feedback.pushInfo(f"Zip da carta: {os.path.join(fora, z)}")
        if rel["zips"] and os.path.normcase(fora).startswith(os.path.normcase(os.path.abspath(QgsProcessingUtils.tempFolder()))):
            feedback.reportError("A pasta de saída é temporária: os vetores e os zips somem ao fechar o QGIS. Copie-os ou escolha "
                                 "uma pasta de saída.")
        self._saida = saida if self.parameterAsBool(parameters, self.CARREGAR, context) else None
        self._folhas = {k: v["arquivo"] for k, v in rel["folhas"].items()}
        return {self.SAIDA: saida, self.RELATORIO: os.path.join(saida, "relatorio.md")}

    @staticmethod
    def _identifica(vl):
        """(folha, nome da classe, camada); o nome vem da tabela ou do arquivo, não do rótulo."""
        fonte = vl.source()
        m = re.search(r'table="[^"]+"\."([^"]+)"|layername=([^|]+)|([^/\\|]+)\.shp', fonte)
        nome = next((g for g in m.groups() if g), vl.name()) if m else vl.name()
        folha = fonte.split("|")[0]
        folha = os.path.dirname(folha) if folha.lower().endswith(".shp") else folha
        return folha if m and not m.group(1) else "banco", nome, vl

    def postProcessAlgorithm(self, context, feedback):
        if not getattr(self, "_saida", None):
            return {}
        proj = context.project() or QgsProject.instance()
        ordem = {"p": 0, "l": 1, "a": 2}
        for rot, arq in self._folhas.items():
            caminho = os.path.join(self._saida, arq)
            if caminho.endswith(".gpkg"):
                vl = QgsVectorLayer(caminho, "x", "ogr")
                fontes = [(s.split("!!::!!")[1], f"{caminho}|layername={s.split('!!::!!')[1]}")
                          for s in vl.dataProvider().subLayers()]
            else:
                fontes = [(os.path.basename(c)[:-4], c) for c in glob.glob(os.path.join(caminho, "*.shp"))]
            grupo = proj.layerTreeRoot().insertGroup(0, rot)
            for nome, uri in sorted(fontes, key=lambda f: (ordem.get(f[0][-1].lower(), 3), f[0])):
                vl = QgsVectorLayer(uri, nome, "ogr")
                if vl.isValid():
                    proj.addMapLayer(vl, False)
                    grupo.addLayer(vl)
        return {}


class Corrigir(QgsProcessingAlgorithm):
    PASTA, ARQUIVO, ENTRADA, SIMULAR, RELATORIO, MUDANCAS = (
        "PASTA", "ARQUIVO", "ENTRADA", "SIMULAR", "RELATORIO", "MUDANCAS")

    def name(self):
        return "corrigir"

    def displayName(self):
        return "Corrigir cartas generalizadas"

    def createInstance(self):
        return Corrigir()

    def shortHelpString(self):
        return ("Aplica em cartas já generalizadas só as correções apontadas. O resto das cartas não é tocado.\n\n"
                "Pasta das cartas: a pasta de saída da generalização (feita na versão 0.7.0 ou mais nova).\n\n"
                "Arquivo de correções: o que o agente preparou, em GeoJSON, JSON, GeoPackage ou shapefile. Sem ele, vale o "
                "correcoes.geojson que está na própria pasta. Para desfazer uma correção, troque ativa para nao no "
                "correcoes.geojson e rode de novo.\n\n"
                "Pasta das folhas de origem: só se elas mudaram de lugar depois da generalização.\n\n"
                "Só simular: diz o que mudaria, sem gravar.\n\n"
                "Ações: unir, separar, manter, retirar e regra (valor diferente em uma área ou folha). Ao final, leia o "
                "relatorio_correcoes.md. As mudanças valem para as cartas da pasta; se a 1:100.000 já tinha sido feita a partir "
                "delas, corrija ou gere a 1:100.000 de novo.")

    def initAlgorithm(self, config=None):
        pasta = getattr(QgsProcessingParameterFile, "Behavior", QgsProcessingParameterFile).Folder
        self.addParameter(QgsProcessingParameterFile(self.PASTA, "Pasta das cartas generalizadas", behavior=pasta))
        self.addParameter(QgsProcessingParameterFile(
            self.ARQUIVO, "Arquivo de correções (vazio = correcoes.geojson da pasta)", optional=True,
            fileFilter="Correções (*.geojson *.json *.gpkg *.shp)"))
        self.addParameter(QgsProcessingParameterFile(self.ENTRADA, "Pasta das folhas de origem, se mudou de lugar",
                                                     behavior=pasta, optional=True))
        self.addParameter(QgsProcessingParameterBoolean(self.SIMULAR, "Só simular, sem gravar", defaultValue=False))
        self.addOutput(QgsProcessingOutputFile(self.RELATORIO, "Relatório das correções"))
        self.addOutput(QgsProcessingOutputNumber(self.MUDANCAS, "Feições que mudaram"))

    def processAlgorithm(self, parameters, context, feedback):
        from .nucleo.dirigida import corrigir
        from .nucleo.motor import Cancelado
        self._pasta = None
        pasta = self.parameterAsString(parameters, self.PASTA, context)
        try:
            r = corrigir(pasta, self.parameterAsString(parameters, self.ARQUIVO, context) or None, None, (),
                         self.parameterAsString(parameters, self.ENTRADA, context) or None,
                         self.parameterAsBool(parameters, self.SIMULAR, context),
                         feedback.pushInfo, feedback.setProgress, feedback.isCanceled)
        except Cancelado:
            return {}
        except ValueError as e:
            raise QgsProcessingException(str(e))
        for c in r["correcoes"]:
            feedback.pushInfo(f"{c['id']}. {c['acao']} {c.get('classe') or c.get('parametro') or ''}: "
                              f"{c.get('situacao', '')}. {c.get('resultado') or ''}")
        for k, v in r["cartas"].items():
            feedback.pushInfo(f"{k}: saíram {v['sairam']} e entraram {v['entraram']} feições")
        for a in r["alertas"]:
            feedback.reportError(a)
        for z in r.get("zips", {}).values():
            feedback.pushInfo(f"Zip refeito: {os.path.join(os.path.dirname(os.path.abspath(pasta)), z)}")
        if not r["simulacao"]:
            self._pasta = pasta
        return {self.RELATORIO: os.path.join(pasta, "relatorio_correcoes.md"), self.MUDANCAS: r["mudancas"]}

    def postProcessAlgorithm(self, context, feedback):
        """Redesenha as camadas dessas cartas que já estavam abertas."""
        if getattr(self, "_pasta", None):
            raiz = os.path.normcase(os.path.abspath(self._pasta))
            for vl in (context.project() or QgsProject.instance()).mapLayers().values():
                if os.path.normcase(os.path.abspath(vl.source().split("|")[0])).startswith(raiz + os.sep):
                    vl.dataProvider().reloadData()
                    vl.triggerRepaint()
        return {}
