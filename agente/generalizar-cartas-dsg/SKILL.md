---
name: generalizar-cartas-dsg
description: Generaliza cartas topográficas vetoriais da DSG (EDGV 3.0) de 1:25.000 para 1:50.000 e de 1:50.000 para 1:100.000, confere o resultado e corrige só os problemas apontados em cartas reprovadas. Use quando pedirem para generalizar folhas, gerar a 50k a partir da 25k, corrigir uma carta já generalizada (algo que devia ter unido, sumido ou ficado) ou explicar um resultado do generalizador.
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
- Além da pasta de saída, sai ao lado dela um `.zip` por carta generalizada, no padrão do BDGEx. O nome da carta vem de
  `--nomes "1644-1=PALMAS; 1644-3=LAJEADO"`; sem ele, entra o MI. Pergunte o nome, mas não invente nem atrase por isso.
  `--sem_zip` não grava os zips. Informe à pessoa o caminho de cada zip (lista `zips` na resposta).
- `corrigir` refaz o zip das cartas que mudaram. Carta editada à mão fica com o zip antigo: avise.
- `--formato SHP` grava shapefile; o padrão é GeoPackage.
- `--regras ajustes.json` muda só as chaves citadas (veja `exemplo_ajustes.json`); não altere `regras_padrao.json`.
- Oito folhas levam cerca de 20 segundos. Sem QGIS na máquina, não tente outro caminho: peça para instalar o QGIS
  ou para usar o plugin.

## Conferir (sempre, antes de dizer que terminou)

Leia `relatorio.json` na pasta de saída:

1. `alertas`: explique cada um. "Arcos se cruzam mesmo na geometria original" e "linhas que não se encontram" são
   erros dos dados de origem, marcados em `pendencias.gpkg`; peça a correção na 25k.
   "Só chegam ou só saem trechos de drenagem" e "partiu redes de drenagem" indicam rio digitalizado contra a corrente:
   mostre os pontos de `pendencias.gpkg` e peça a correção na origem, porque a poda pode ter tirado o que não devia.
   "O campo X falta em N folhas": o campo ficou vazio nelas e pode ter mudado a escolha das vias; confirme com a pessoa.
2. `folhas.*.geometrias_invalidas`, `cobertura.arestas_sem_vizinho` e `cobertura.diferenca_area_m2` devem ser 0.
   Se não forem, é falha do motor: relate com a folha e a classe, não esconda.
3. `folhas.*.parte_com_dados` menor que 1: faltou folha de origem. Avise.
4. `continuidade_entre_folhas.*.sem_continuacao` deve ser 0.
5. `classes.*`: olhe quem perdeu mais. Todo sumiço tem motivo em `motivos`. Desconfie de classe que zerou sem
   "classe não prevista na escala".
6. `etapas.simplificacao.deslocamento_max_m` deve ficar até 0,28 mm na carta (14 m em 1:50.000, 28 m em 1:100.000), limite do PEC-PCD classe A.

Linha ou área que toca a moldura fica mesmo abaixo do mínimo, porque continua na carta vizinha
(`gerais.manter_na_moldura`). O relatório conta esses casos em `abaixo_do_minimo_cortadas_pela_moldura`: não são erro.
Também não é erro o que está em `abaixo_do_minimo_em_ilha`: a vegetação de uma ilha que fica na carta é mantida.

## Corrigir cartas reprovadas

É o seu principal trabalho: a pessoa generaliza um lote no plugin, aprova a maioria e diz o que está errado nas outras.
Não generalize de novo nem mude regra geral por causa de um problema localizado. Aponte as correções; o motor refaz só
aquilo e não toca no resto das cartas, nem nas folhas vizinhas aprovadas.

Os comandos abaixo recebem a pasta de saída da generalização (0.7.0 ou mais nova, com `geracao.json`). `consultar`,
`registrar` e `sugerir` só precisam de Python; `corrigir` precisa do QGIS. No Windows com QGIS use `rodar.bat consultar ...`;
nos outros casos, `python3 generalizador_dsg/linha_de_comando.py consultar ...`.

1. **Ache a feição.** `consultar PASTA --texto "Ribeirão"`, ou `--em -48.33 -10.18 --raio_mm 5` (também E N em UTM), com
   `--classe`, `--folha 1644-1-SO` e `--retiradas` (só o que saiu). Cada resposta traz `ponto`, que serve direto na
   correção, e `situacao`: "na carta" ou "saiu:" com o motivo. Se houver mais de uma candidata, pergunte qual é.
2. **Escreva as correções** em um JSON, com as palavras da pessoa em `pedido`:

```json
[
 {"acao": "unir", "classe": "hid_massa_dagua_a", "pontos": [[-48.301, -10.205], [-48.298, -10.207]], "pedido": "o lago ficou em dois pedaços"},
 {"acao": "manter", "classe": "cbge_trecho_arruamento_l", "pontos": [[-48.3475, -10.1281]], "pedido": "essa rua devia ficar"},
 {"acao": "retirar", "classe": "veg_floresta_a", "pontos": [[-48.4994, -10.4531]], "valor": "veg_campo_a", "pedido": "tirar esta mancha"},
 {"acao": "regra", "folha": "1644-3-NE", "parametro": "edificacoes.distancia_generica_mm", "valor": 2.4, "pedido": "casinhas demais nesta folha"}
]
```

| Ação | Para quê | Lugar |
|---|---|---|
| `unir` | polígonos vizinhos da mesma classe que deviam ser um só, mesmo com nome ou atributo diferente; ficam os atributos do maior. Manchas urbanas separadas por até 4 mm têm a faixa preenchida | um ponto dentro de cada um |
| `separar` | o polígono de origem não devia ter sido unido ou absorvido | ponto dentro dele |
| `manter` | feição que saiu e devia ficar | ponto sobre ela, ou `area` com todas as da classe |
| `retirar` | feição que ficou e devia sair. Via: sai o trecho entre os dois cruzamentos. Rio: sai também o que corre para ele. Mancha: é absorvida pelo vizinho, ou pela classe dita em `valor` | ponto, ou `area` |
| `regra` | outro valor de uma regra só em uma parte da carta (`parametro` e `valor`) | `area` (dois cantos ou contorno) ou `folha` |

   Regras que aceitam valor local: `edificacoes.distancia_generica_mm`, `edificacoes.distancia_demais_mm`,
   `pontos.distancia_mm`, `viario.ponta_min_mm`, `viario.quadra_area_min_mm2`, `viario.quadra_largura_min_mm`,
   `gerais.simplificacao_mm` e, com `classe`, `minimos.area_min_mm2` e `minimos.comp_min_mm`.
3. **Aplique.**
   - Com QGIS na máquina: `corrigir PASTA --arquivo novas.json --simular`, confira se só muda o esperado, e repita sem
     `--simular`. Leva o tempo de uma generalização, porque o cálculo é refeito em memória, mas só grava o que mudou.
   - Sem QGIS: `registrar PASTA novas.json` confere tudo e grava no `correcoes.geojson`. Devolva esse arquivo e peça para a
     pessoa rodar Vetor > Generalizador DSG > Corrigir cartas generalizadas, escolhendo a pasta das cartas (e o arquivo, se
     ele não estiver nela). Diga que as cartas ainda não mudaram.
4. **Confira e conte.** Leia `correcoes` (situacao e resultado de cada uma), `cartas`, `cartas_intactas` e `alertas`.
   "sem efeito" ou "não aplicada" não é sucesso: diga por quê e proponha outro caminho. Diga em que folha mudou, quantas
   feições e que as demais cartas ficaram iguais. Se a mudança toca o limite externo do lote, avise para conferir a vizinha.

Se `corrigir` recusar com "deixaria buraco" ou "deixaria sobreposição", nada foi gravado: é falha do programa. Conte à
pessoa e proponha rodar a generalização de novo na mesma pasta, que reaplica as correções. Faça o mesmo se um alerta disser
que a carta já tinha buraco ou sobreposição (cartas corrigidas na 0.7.0 podem ter esse defeito). Antes, avise que os
ajustes feitos à mão se perdem e espere o sim.

Vale tudo ou nada: se uma correção da lista estiver errada, nenhuma é gravada. `corrigir PASTA --desfazer 3` desfaz a de
número 3. As correções ficam no `correcoes.geojson` (abre no QGIS) e são reaplicadas se a carta for gerada de novo na mesma
pasta. Ajuste feito à mão fora do lugar corrigido é preservado; se a correção cair em cima dele, o motor recusa e avisa.
Não edite o `geracao.json` nem os GeoPackages das cartas.

O que não é correção de generalização: nome, classe ou traçado errado na folha de origem (corrija na origem); posição de
nome e símbolo sobreposto (é do editor de cartas); unir classes diferentes (não se faz). Depois de corrigir a 1:50.000, a
1:100.000 feita com ela precisa ser gerada de novo.

### Quando o problema se repete

Três correções do mesmo tipo na mesma classe, ou o mesmo problema em mais de uma carta, indicam que a regra é que precisa
mudar. Ofereça sempre: "isso se repetiu N vezes; quer que eu prepare uma sugestão de mudança da regra?". **Não altere o
plugin nem o `regras_padrao.json` desta máquina**: se cada pessoa mudar o seu, as cartas deixam de ser comparáveis.

`sugerir PASTA` grava um `sugestao_de_regra_*.txt` por problema repetido. Complete com `--resumo`, `--hoje`, `--deveria`,
`--valor`, `--efeito` (só número medido) e `--motivo`, em termos gerais: sem coordenada, número de carta, nome de lugar,
pasta ou nome de pessoa. Mostre o texto e peça para a pessoa enviá-lo em particular ao responsável pelo generalizador, que
decide e distribui a versão nova. Você não envia nada.

## Ajustar a carta inteira

Só quando a pessoa quer outro resultado na carta toda, não para consertar um lugar.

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
| Vegetação de ilha | `cobertura.ilhas` | lista vazia deixa a água absorver |
| Uma classe não deve sair, ou deve | `minimos.<classe>.escalas`, `eliminar_camadas` | veja as regras |

Nome de regra que não existe é recusado, com a sugestão do nome certo: corrija o arquivo, não contorne.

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
