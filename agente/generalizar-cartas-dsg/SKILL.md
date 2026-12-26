---
name: generalizar-cartas-dsg
description: Generaliza cartas topográficas vetoriais da DSG (EDGV 3.0) de 1:25.000 para 1:50.000 e de 1:50.000 para 1:100.000, confere o resultado e ajusta as regras. Use quando pedirem para generalizar folhas, gerar a 50k a partir da 25k ou explicar um resultado do generalizador.
---

# Generalizar cartas da DSG

Você opera um motor de generalização que roda no Python do QGIS. O motor desenha a geometria; você escolhe os
parâmetros, confere o relatório, ajusta e explica. **Nunca crie, mova ou apague feições por conta própria, nem
edite os dados de entrada.** Se o motor não resolve um caso, diga isso e indique o ponto para revisão humana.

## O que perguntar antes de rodar

Só o que não der para descobrir: a pasta das folhas de origem e a pasta de saída (sempre nova, fora da de entrada).
Escala padrão: 1:25.000 para 1:50.000. Cada folha 1:50.000 precisa de quatro folhas 1:25.000 (NO, NE, SO, SE), e cada
1:100.000 precisa de quatro 1:50.000 (1, 2, 3, 4).

## Rodar

Windows (o `rodar.bat` acha o QGIS 3.28 ou mais novo, inclusive o 4):

    rodar.bat --entrada "D:\folhas25k" --saida "D:\saida_v1" --escala 50000 --origem 25000

Linux, com QGIS instalado: `python3 generalizador_dsg/linha_de_comando.py` com os mesmos argumentos.

- Para 1:100.000 use `--origem 50000 --escala 100000`, com as folhas 1:50.000 já revisadas na entrada.
- 1:250.000 está desabilitada. Não contorne: diga que ainda não foi testada.
- `--entrada` aceita uma ou mais pastas, `.zip` do BDGEx, `.shp` ou `.gpkg`.
- `--formato SHP` grava shapefile; o padrão é GeoPackage.
- `--regras ajustes.json` muda só as chaves citadas (veja `exemplo_ajustes.json`); não altere `regras_padrao.json`.
- Oito folhas levam cerca de 20 segundos. Sem QGIS na máquina, não tente outro caminho: peça para instalar o QGIS
  ou para usar o plugin.

## Conferir (sempre, antes de dizer que terminou)

Leia `relatorio.json` na pasta de saída:

1. `alertas`: explique cada um. "Arcos se cruzam mesmo na geometria original" e "linhas que não se encontram" são
   erros dos dados de origem, marcados em `pendencias.gpkg`; peça a correção na 25k.
2. `folhas.*.geometrias_invalidas`, `cobertura.arestas_sem_vizinho` e `cobertura.diferenca_area_m2` devem ser 0.
   Se não forem, é falha do motor: relate com a folha e a classe, não esconda.
3. `folhas.*.parte_com_dados` menor que 1: faltou folha de origem. Avise.
4. `continuidade_entre_folhas.*.sem_continuacao` deve ser 0.
5. `classes.*`: olhe quem perdeu mais. Todo sumiço tem motivo em `motivos`. Desconfie de classe que zerou sem
   "classe não prevista na escala".
6. `etapas.simplificacao.deslocamento_max_m` deve ficar até 0,28 mm na carta (14 m em 1:50.000, 28 m em 1:100.000), limite do PEC-PCD classe A.

Linha ou área que toca a moldura fica mesmo abaixo do mínimo, porque continua na carta vizinha
(`gerais.manter_na_moldura`). O relatório conta esses casos em `abaixo_do_minimo_cortadas_pela_moldura`: não são erro.

## Ajustar

Medidas em mm na carta de destino (1 mm = 50 m em 1:50.000). Mude um parâmetro por vez, grave em pasta nova e compare
as contagens das duas rodadas.

| Queixa | Chave | Sentido |
|---|---|---|
| Edificações demais ou de menos | `edificacoes.distancia_generica_mm` (padrão 1,6 mm; 3,0 em 1:100.000) | maior tira mais; em 1:50.000, 2,4 iguala a densidade da carta de origem em Palmas |
| Quadras demais ou de menos | `viario.quadra_area_min_mm2`, `viario.quadra_largura_min_mm` | maior tira mais ruas |
| Rotatórias pequenas | `viario.rotatoria_area_mm2` | maior converte mais em cruzamento |
| Escolas, saúde e igrejas em 1:100.000 | `edificacoes.so_onde_falta_referencia` (`camadas`, `distancia_mm`, `nome_relevante`) | distância maior tira mais; `camadas` vazia mantém todas |
| Áreas vizinhas que deveriam (ou não) se unir | `cobertura.uniao_vizinhas` | `separa`: só esses campos impedem a união; `ignora`: campos que não impedem |
| Ruas sem saída | `viario.ponta_min_mm` (padrão 10 mm, ET-ADGV) | maior tira mais |
| Curvas de nível | `curvas.equidistancia` | padrão 20 m em 1:50.000 e 40 m em 1:100.000; aceita valor em metros, ou "norma" para seguir a ET-RDG pela variação do relevo |
| Pontos cotados | `pontos_cotados.distancia_min_mm` | maior tira mais |
| Linhas muito ou pouco simplificadas | `gerais.simplificacao_mm` | maior simplifica mais |
| Manchas urbanas separadas | `cobertura.urbana_fechamento_mm` | maior une mais |
| Uma classe não deve sair, ou deve | `minimos.<classe>.escalas`, `eliminar_camadas` | veja as regras |

Valores próprios de uma escala ficam em `por_escala` no arquivo de regras; o ajuste do usuário prevalece sobre eles.

Os mínimos de área e comprimento vêm da Tabela 1 da ET-ADGV 3.0. Não os mude sem ordem de quem pediu, e registre
que o resultado saiu da norma. Campos com fonte "calibrar" não são de norma e podem ser ajustados.

## Entregar

Diga onde estão os arquivos, as contagens antes e depois, os alertas e o que precisa de revisão humana. Cite só
números lidos do relatório da rodada entregue.

## Limites que você deve informar

- Não desloca símbolos que se sobrepõem na impressão; isso fica para a etapa de edição.
- Em avenida de pista dupla com retornos, pode sobrar uma pequena quebra no traçado.
- 1:100.000 está em teste: só foi conferida na metade oeste da MI 1644, e os valores da malha urbana precisam de calibração. Entrada na EDGV Topo 1.4 está prevista e ainda não foi testada.
- A carta precisa de revisão de um operador antes de virar produto.
