# Generalizador de cartas topográficas (EDGV 3.0)

Gera cartas vetoriais 1:50.000 a partir de folhas 1:25.000 na modelagem EDGV 3.0 e, em teste, 1:100.000 a partir das 1:50.000. Funciona como plugin do QGIS ou operado por um agente de IA. Trabalha só com vetores e nunca altera os dados de entrada.

> **Protótipo, versão 0.8.0.** O resultado precisa da revisão de um operador antes de virar produto. Este é um projeto em desenvolvimento, não um produto oficial da DSG.

| Passagem | Situação |
|---|---|
| 1:25.000 para 1:50.000 | Testada com oito folhas |
| 1:50.000 para 1:100.000 | Em teste; os valores da malha urbana precisam de calibração |
| 1:100.000 para 1:250.000 | Desabilitada |

## Requisitos

- QGIS 3.28 ou mais novo, ou QGIS 4. Testado no 3.34.4 e no 4.4.1 em Linux; o plugin também já rodou em Windows.
- Folhas vetoriais na EDGV 3.0: os `.zip` do BDGEx, sem descompactar, pastas com shapefiles ou GeoPackages.

O motor usa apenas o Python que vem com o QGIS. Não há mais nada a instalar.

## Plugin do QGIS

### Instalar

1. Baixe `generalizador_dsg.zip` na [versão mais recente](https://github.com/raphaelperrut/generalizador_cartas_topo_DSG/releases/latest). Não use o "Source code" nem o **Code > Download ZIP**, que não servem para instalar.
2. No QGIS, abra **Complementos > Gerenciar e instalar complementos > Instalar a partir do ZIP** e escolha esse arquivo.

### Usar

1. Abra **Vetor > Generalizador DSG > Generalizar cartas**, ou procure "Generalizar" na Caixa de Ferramentas.
2. Escolha as folhas: uma pasta, um ou vários arquivos `.zip` do BDGEx ou camadas já abertas no projeto.
3. Informe uma pasta de saída nova, fora da pasta de entrada. Se quiser, informe também o nome de cada carta, como em `1644-1=PALMAS; 1644-3=LAJEADO`.
4. Leia o `relatorio.md` na saída e confira os pontos de `pendencias.gpkg`.

Cada folha 1:50.000 precisa das quatro folhas 1:25.000 que a compõem (NO, NE, SO, SE). Cada 1:100.000 precisa das quatro 1:50.000.

O resultado sai de duas formas:

- **Pasta de saída:** os vetores de cada carta, o bloco contínuo, as pendências e o relatório.
- **Um `.zip` por carta generalizada, ao lado da pasta:** segue o padrão do BDGEx, com os shapefiles na raiz e o nome `SCN_Carta_Topografica_Vetorial_EDGV_3.0-NOME-INOM-50.000.zip`. Sem o nome da carta, entra o MI. Para não gerar os zips, desmarque a opção na tela.

Se você editar uma carta à mão, o zip dela não é refeito. Um arquivo de mesmo nome que não seja do generalizador não é substituído.

O relatório também avisa sobre problemas nos dados de origem, que o programa não corrige:

- Trecho de rio digitalizado contra a corrente. Os pontos ficam em `pendencias.gpkg`; corrija na origem, porque a retirada de afluentes depende do sentido.
- Campo que falta em alguma folha. Ele fica vazio nessa folha e é mantido nas outras.

## Corrigir uma carta reprovada

Se uma carta gerada saiu com problemas, não é preciso refazer o lote nem mudar a regra geral. A correção dirigida muda só o que foi apontado e deixa o resto igual, inclusive os ajustes que você já fez à mão.

1. Diga ao agente o que está errado e dê a ele a pasta de saída da generalização. Por exemplo: "os dois pedaços deste lago deviam ser um só" ou "esta rua devia ficar".
2. O agente localiza as feições, inclusive as que saíram, e grava as correções em `correcoes.geojson`, na mesma pasta.
3. No QGIS, abra **Vetor > Generalizador DSG > Corrigir cartas generalizadas** e escolha a pasta das cartas. Se o agente estiver no computador que tem o QGIS, ele mesmo pode aplicar.
4. Leia `relatorio_correcoes.md`, que mostra o que cada correção fez e quais cartas não mudaram. O `.zip` das cartas que mudaram é refeito.

As correções possíveis são unir, separar, manter, retirar e usar outro valor de uma regra em uma área ou folha. Sem o agente, desenhe os pontos ou áreas em GeoPackage ou shapefile, com as colunas `acao`, `classe`, `parametro`, `valor`, `folha` e `pedido`.

A correção só funciona em cartas geradas a partir da versão 0.7.0, e as folhas de origem precisam continuar disponíveis. Antes de gravar, o programa confere a cobertura do solo e recusa a correção que deixaria buraco ou sobreposição.

> **Se você corrigiu cartas na 0.7.0:** manter ou retirar uma mancha cercada por um só polígono, como uma ilha em lago, podia deixar buraco ou sobreposição na cobertura do solo. Instale a versão mais recente e rode **Generalizar cartas** na mesma pasta de saída: as correções são reaplicadas. Os ajustes feitos à mão se perdem.

## Agente de IA

O agente roda o motor, lê o relatório, aponta as correções que você pedir, ajusta as regras e explica o resultado. Ele não desenha nem apaga feições: toda a geometria vem do motor.

Baixe `agente_generalizar-cartas-dsg.zip` na [versão mais recente](https://github.com/raphaelperrut/generalizador_cartas_topo_DSG/releases/latest). Ele reúne as instruções e o motor. Depois:

- **Claude:** envie o zip em Configurações, na parte de habilidades (skills).
- **Codex ou outro agente:** descompacte o zip e peça para seguir o `SKILL.md`.

O agente precisa trabalhar no computador que tem o QGIS e as folhas. Exemplo de pedido:

> Generalize as folhas de D:\folhas25k para 1:50.000 e me diga o que preciso revisar.

Quando o mesmo problema se repete, o agente oferece um texto de sugestão de mudança da regra, sem dados da carta, para você enviar em particular ao responsável pelo generalizador. Ele não muda a regra padrão na sua máquina, para que todos continuem com a mesma versão.

## Linha de comando

No Windows, com o zip do agente descompactado, o `rodar.bat` encontra o QGIS sozinho (ainda não testado em Windows):

```bat
rodar.bat --entrada "D:\folhas25k" --saida "D:\saida_v1"
```

No Linux, a partir deste repositório:

```sh
python3 plugin/generalizador_dsg/linha_de_comando.py --entrada folhas25k --saida saida_v1
```

| Opção | Função | Padrão |
|---|---|---|
| `--entrada` | Uma ou mais pastas, `.zip`, `.shp` ou `.gpkg` | obrigatória |
| `--saida` | Pasta de saída | obrigatória |
| `--origem` | Escala de origem: `25000` ou `50000` | `25000` |
| `--escala` | Escala de destino: `50000` ou `100000` | `50000` |
| `--regras` | JSON com os ajustes das regras | sem ajustes |
| `--formato` | `GPKG` ou `SHP`, para a pasta de saída | `GPKG` |
| `--nomes` | Nome das cartas para o `.zip`, como em `"1644-1=PALMAS; 1644-3=LAJEADO"` | MI da carta |
| `--sem_zip` | Não grava os `.zip` no padrão do BDGEx | grava |

Para 1:100.000, use `--origem 50000 --escala 100000`.

Para a correção dirigida, os comandos são `consultar`, `registrar`, `corrigir` e `sugerir`, seguidos da pasta de saída da generalização. Acrescente `--help` a cada um para ver as opções.

## Regras

Os parâmetros ficam em [`regras_padrao.json`](plugin/generalizador_dsg/regras/regras_padrao.json), em milímetros na carta de destino. Para ajustar, não edite esse arquivo: crie um JSON só com o que muda, como em [`exemplo_ajustes.json`](agente/generalizar-cartas-dsg/exemplo_ajustes.json), e informe-o no plugin ou em `--regras`. Um nome de regra que não existe é recusado, com a sugestão do nome certo.

Os mínimos de área e comprimento vêm da Tabela 1 da ET-ADGV 3.0. Os campos marcados como "calibrar" não vêm de norma. A equidistância padrão das curvas é de 20 m em 1:50.000 e 40 m em 1:100.000.

Edificações genéricas ficam a pelo menos 80 m entre si em 1:50.000 (1,6 mm na carta) e 300 m em 1:100.000 (3 mm). Se ainda houver casas demais ou de menos, mude `edificacoes.distancia_generica_mm`: quanto maior o valor, menos edificações ficam.

Em 1:100.000, escolas, unidades de saúde e igrejas ficam só onde não há outra referência com nome a até 1 km. Hospitais, maternidades, prontos atendimentos e universidades não são retirados por essa regra. O parâmetro é `edificacoes.so_onde_falta_referencia`.

Ruas sem saída saem quando têm menos de 10 mm na carta, mínimo da ET-ADGV 3.0: 500 m em 1:50.000 e 1 km em 1:100.000. Fica a via mais próxima de cada local com nome, para não perder o acesso. O parâmetro é `viario.ponta_min_mm`.

Massas d'água vizinhas do mesmo tipo viram um polígono só, com os atributos do maior. A vegetação vizinha também se une quando a classe e os atributos são iguais, sem considerar a densidade. O parâmetro é `cobertura.uniao_vizinhas`.

A vegetação de uma ilha que fica na carta não vira água, mesmo abaixo do mínimo. O parâmetro é `cobertura.ilhas`; uma lista vazia desliga a regra.

Linhas e áreas que tocam a moldura da folha são mantidas mesmo abaixo do mínimo, porque continuam na carta vizinha. Por isso podem aparecer polígonos muito pequenos junto à borda. Para desligar, use `gerais.manter_na_moldura`.

O método de cada etapa e suas falhas conhecidas estão em [`docs/algoritmos.md`](docs/algoritmos.md).

## Limites

- Não desloca símbolos que se sobrepõem; isso fica para a edição da carta.
- Avenida de pista dupla com retornos pode ficar com uma pequena quebra no traçado.
- Não há critério de largura para faixas de vegetação.
- Trecho de rio digitalizado contra a corrente gera alerta, mas não é corrigido.
- A entrada na EDGV Topo 1.4 está prevista, mas não foi testada.

## Gerar os pacotes a partir do código

Rode `python empacotar.py` na raiz do repositório. No Windows, use o OSGeo4W Shell, instalado com o QGIS. Os dois zips saem em `dist/`.

## Organização

```
plugin/generalizador_dsg/        plugin do QGIS
  nucleo/                        motor de generalização
  regras/                        parâmetros padrão
  dados/                         mapa índice e mínimos da ET-ADGV 3.0
agente/generalizar-cartas-dsg/   instruções do agente e rodar.bat
docs/                            método de cada etapa
empacotar.py                     gera os zips em dist/
```

Dados cartográficos e resultados não entram no repositório; o `.gitignore` já exclui os formatos mais comuns.

## Licença e créditos

[GNU GPL versão 3](LICENSE) ou posterior. A tabela `dados/MI100.csv` vem do plugin [DSGTools](https://github.com/dsgoficial/DsgTools), da Diretoria de Serviço Geográfico. Os mínimos em `dados/et_adgv_30_tabela1.json` foram transcritos da ET-ADGV 3.0 (EB80-N-72.005, 2018).
