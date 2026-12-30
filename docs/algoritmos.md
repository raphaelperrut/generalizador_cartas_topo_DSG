# O que cada etapa faz e onde falha

| Etapa | Método | Falha conhecida |
|---|---|---|
| Seleção por classe | Coluna de escalas da Tabela 1 da ET-ADGV 3.0 decide quais classes saem | Classe ausente da tabela é mantida |
| União das folhas | Emenda linhas e polígonos na divisa das folhas de origem, com folga de 5 m | Linha que não chega à divisa na origem fica solta e vai para pendências |
| Cobertura do solo | Polígono menor que o mínimo passa ao vizinho com maior fronteira, preferindo a mesma classe; manchas urbanas próximas se unem; água vizinha do mesmo tipo e vegetação vizinha da mesma classe e atributos (menos a densidade) viram um polígono só; rio com menos de 0,8 mm na carta vira linha; a vegetação de ilha que fica na carta não passa para a água | Não há critério de largura para faixas de vegetação |
| Drenagem | Ordena os cursos pelo comprimento até a nascente (Horton) e tira afluentes sem nome com menos de 10 mm na carta | Depende de a rede estar bem conectada e no sentido da corrente; trecho invertido gera alerta e ponto em pendências, mas não é corrigido |
| Malha viária | Retira a via menos importante de cada quadra ilegível, converte rotatória pequena em cruzamento e poda pontas soltas com menos de 10 mm (500 m em 1:50.000, 1 km em 1:100.000), da mais curta para a mais longa em cada cruzamento; rodovias e o acesso mais próximo de cada local nomeado ficam; trechos seguidos da mesma ponte ou túnel, com um nome contido no outro, são unidos | Pista dupla com retornos guarda só um lado e pode deixar pequena quebra; esse deslocamento não entra no valor máximo medido. |
| Relevo | Curvas a cada 20 m em 1:50.000 e 40 m em 1:100.000 (definição do projeto; a ET-RDG varia com o relevo), mestra a cada quinta; pontos cotados a pelo menos 20 mm entre si na carta | Não redesenha curva pela drenagem simplificada |
| Edificações e pontos | Área abaixo do mínimo vira ponto; genérica dentro de área densamente edificada sai; em 1:100.000, escola, saúde e igreja ficam só onde falta outra referência com nome a até 1 km; genéricas ficam a pelo menos 1,6 mm entre si (80 m em 1:50.000) ou 3 mm (300 m em 1:100.000) e as demais a 1,0 mm, com prioridade para os nomeados | Não desloca nem agrupa; o alinhamento de casas pode se perder |
| Simplificação | Fronteiras comuns são simplificadas uma vez só (Douglas-Peucker em obras humanas, Visvalingam no que é natural), tolerância de 0,2 mm na carta (10 m em 1:50.000); onde surgiria cruzamento a tolerância cai | Cruzamentos que já existem na origem permanecem |
| Moldura | Linha ou área que chega à moldura (até 5 m dela) fica com qualquer tamanho; a regra vale em todas as etapas acima | Polígonos muito pequenos podem aparecer junto à borda. Rio mais estreito que o mínimo ainda vira linha |
| Correção dirigida | Recalcula o bloco com as correções apontadas, compara feição a feição com o que tinha gravado e troca só o que mudou perto dos lugares apontados; antes de gravar, confere se não surgiu buraco nem sobreposição | Precisa das folhas de origem e do mesmo QGIS; recusa trocar feição que alguém alterou à mão; não desloca nem redesenha feição |
| Conferência | Validade, vãos e sobreposição da cobertura, mínimos, continuidade entre folhas, contagem por classe | Não avalia legibilidade nem posição em relação à imagem |

Base: ET-EDGV 3.0, ET-ADGV 3.0 (2018) e ET-RDG (2025). Não vêm de norma, e pedem calibração: tolerância de
simplificação, tamanho de quadra e rotatória, distância entre edificações e união de manchas urbanas.
