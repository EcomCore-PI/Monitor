from datetime import datetime
import json
import os
import urllib.request
import mysql.connector
from datetime import datetime
from uuid import uuid4
from Individuais.Marco.monitor_cpu import enviar_relatorio_slack

def formatar_moeda(valor):
    if valor is None:
        return "Indisponivel"

    texto = f"{valor:,.2f}"

    texto = texto.replace(",", "X")
    texto = texto.replace(".", ",")
    texto = texto.replace("X", ".")

    return f"R$ {texto}"


def formatar_tempo(segundos):
    segundos = int(segundos)

    horas = segundos // 3600
    minutos = (segundos % 3600) // 60
    segundos_restantes = segundos % 60

    return (
        f"{horas}h "
        f"{minutos}min "
        f"{segundos_restantes}s"
    )


def formatar_percentual(valor):
    if valor is None:
        return "Indisponivel"

    return f"{valor:.2f}%"


def gerar_relatorio(dados):
    linhas = []

    custos = dados["custos"]
    rightsizing = dados["rightsizing"]
    componentes = dados["custosComponentes"]

    data_geracao = datetime.now().strftime(
        "%d/%m/%Y %H:%M:%S"
    )

    linhas.append("=" * 60)
    linhas.append("ECOMCORE - RELATORIO FINOPS")
    linhas.append("=" * 60)

    linhas.append(f"Gerado em: {data_geracao}")
    linhas.append(f"Servidor: {dados['idServidor']}")
    linhas.append(f"Periodo: {dados['periodo']}")
    linhas.append(f"Regiao AWS: {custos['regiao']}")
    linhas.append(f"Instancia: {custos['instancia']}")

    linhas.append("")
    linhas.append("1. INDICADORES FINANCEIROS")
    linhas.append("-" * 60)

    linhas.append(
        "Custo total por tempo capturado: "
        + formatar_moeda(dados["custoTotalCapturado"])
    )

    linhas.append(
        "Total de tempo capturado: "
        + formatar_tempo(dados["tempoCapturadoSegundos"])
    )

    linhas.append(
        "Custo mensal estimado por servidor: "
        + formatar_moeda(dados["custoEstimadoServidor"])
    )

    linhas.append(
        "Economia potencial mensal: "
        + formatar_moeda(dados["economiaPotencialMensal"])
    )

    linhas.append(
        f"Quantidade de capturas CPU: "
        f"{dados['quantidadeCapturas']}"
    )

    linhas.append("")
    linhas.append("2. COMPOSICAO DOS CUSTOS")
    linhas.append("-" * 60)

    linhas.append(
        "Custo EC2: "
        + formatar_moeda(custos["custoEC2"])
    )

    linhas.append(
        "Custo EBS: "
        + formatar_moeda(custos["custoEBS"])
    )

    linhas.append(
        "Custo total: "
        + formatar_moeda(custos["custoTotal"])
    )

    linhas.append(
        f"Horas projetadas no mes: "
        f"{custos['horasMes']}"
    )

    linhas.append("")
    linhas.append("3. RATEIO POR COMPONENTE")
    linhas.append("-" * 60)

    if componentes["status"] == "calculado":

        for componente in componentes["componentes"]:
            nome = componente["nome"]

            custo = formatar_moeda(
                componente["custo"]
            )

            linhas.append(f"{nome}: {custo}")

        linhas.append(
            "Total distribuido: "
            + formatar_moeda(componentes["custoTotal"])
        )

        linhas.append(
            "Utilizacao media CPU: "
            + formatar_percentual(componentes["mediaCPU"])
        )

        linhas.append(
            "Utilizacao media RAM: "
            + formatar_percentual(componentes["mediaRAM"])
        )

        linhas.append(
            f"Taxa media de rede: "
            f"{componentes['taxaMediaRedeMiBs']} MiB/s"
        )

    else:
        linhas.append(
            "Dados insuficientes para calcular o rateio."
        )

    linhas.append("4. ANALISE DE RIGHTSIZING")


    if rightsizing["status"] != "dados_insuficientes":

        linhas.append(
            f"Periodo analisado: {rightsizing['periodo']}"
        )

        linhas.append(
            "Tempo amostrado: "
            + formatar_tempo(
                rightsizing["tempoAmostradoSegundos"]
            )
        )

        linhas.append(
            f"Instancia atual: "
            f"{rightsizing['instanciaAtual']}"
        )

        linhas.append(
            f"Instancia alternativa: "
            f"{rightsizing['instanciaAlternativa']}"
        )

        linhas.append(
            "Custo atual: "
            + formatar_moeda(rightsizing["custoAtual"])
        )

        linhas.append(
            "Custo alternativo: "
            + formatar_moeda(rightsizing["custoAlternativo"])
        )

        linhas.append(
            "Economia potencial: "
            + formatar_moeda(
                rightsizing["economiaPotencialMensal"]
            )
        )

        linhas.append(
            "Reducao teorica: "
            + formatar_percentual(
                rightsizing["percentualEconomia"]
            )
        )

        linhas.append("")
        linhas.append("Estatisticas de CPU:")

        linhas.append(
            "Media: "
            + formatar_percentual(
                rightsizing["cpu"]["media"]
            )
        )

        linhas.append(
            "Maximo: "
            + formatar_percentual(
                rightsizing["cpu"]["maximo"]
            )
        )

        linhas.append(
            "Percentil 95: "
            + formatar_percentual(
                rightsizing["cpu"]["percentil95"]
            )
        )

        linhas.append("")
        linhas.append("Estatisticas de RAM:")

        linhas.append(
            "Media: "
            + formatar_percentual(
                rightsizing["ram"]["media"]
            )
        )

        linhas.append(
            "Maximo: "
            + formatar_percentual(
                rightsizing["ram"]["maximo"]
            )
        )

        linhas.append(
            "Percentil 95: "
            + formatar_percentual(
                rightsizing["ram"]["percentil95"]
            )
        )

        linhas.append(
            f"Demanda maxima de RAM: "
            f"{rightsizing['demandaMaximaRAM']} GiB"
        )

        linhas.append(
            f"Capacidade nominal alternativa: "
            f"{rightsizing['capacidadeAlternativaRAM']} GiB"
        )

        memoria = rightsizing["viabilidadeMemoria"]
        linhas.append(f"Demanda P95 de RAM: {rightsizing['demandaP95RAM']} GiB")
        linhas.append("Ocupacao P95 alternativa: " + formatar_percentual(memoria["ocupacaoPercentual"]))
        linhas.append(f"Margem nominal P95: {memoria['margemGiB']} GiB")
        linhas.append(f"Classificacao da memoria: {memoria['nivel']}")
        linhas.append("Faixas propostas: normal ate 70%; atencao acima de 70% ate 85%; critico acima de 85% ou pico acima da capacidade.")

        linhas.append(
            f"Status: {rightsizing['status']}"
        )

        linhas.append(
            f"Justificativa: {rightsizing['justificativa']}"
        )

    else:
        linhas.append(
            "Dados insuficientes para analisar Rightsizing."
        )

    linhas.append("")
    cobertura = rightsizing["coberturaMonitoramento"]
    economia = rightsizing["classificacaoEconomia"]
    linhas.append("DISCRETIZACAO FINANCEIRA")
    linhas.append("Cobertura estimada: " + formatar_percentual(cobertura["percentual"]))
    linhas.append("Nivel de cobertura: " + cobertura["nivel"])
    linhas.append("Classificacao da economia: " + economia["classificacao"])
    linhas.append("Nivel da economia: " + economia["nivel"])
    linhas.append("Faixas de cobertura: critico abaixo de 50%; atencao de 50% a menos de 90%; normal a partir de 90%.")
    linhas.append("Faixas de economia: sem vantagem ate 0%; baixa acima de 0% e abaixo de 5%; relevante a partir de 5%.")
    linhas.append("Cobertura nominal: capturas CPU x 15 segundos / 30 dias, limitada a 100%. Nao mede disponibilidade.")
    linhas.append("Limites propostos pela EcomCore, nao oficiais da AWS.")
    linhas.append("")
    linhas.append("5. ALERTAS FINANCEIROS")
    linhas.append("-" * 60)

    for alerta in dados["alertas"]:

        linhas.append(
            f"[{alerta['nivel']}] {alerta['titulo']}"
        )

        linhas.append(alerta["mensagem"])
        linhas.append("")

    linhas.append("6. METODOLOGIA E LIMITACOES")
    linhas.append("-" * 60)

    linhas.append(
        "Os custos sao estimativas e nao representam "
        "a fatura oficial da AWS."
    )

    linhas.append(
        "A projecao considera funcionamento continuo "
        "durante todo o mes."
    )

    linhas.append(
        "O tempo capturado e estimado pela quantidade "
        "de capturas CPU multiplicada por 15 segundos."
    )

    linhas.append(
        "O rateio de computacao utiliza pesos internos: "
        "CPU 40%, RAM 35% e Rede 25%."
    )

    linhas.append(
        "A referencia de normalizacao de rede e 1 MiB/s."
    )

    linhas.append(
        "Intervalos de rede superiores a 45 segundos "
        "e diferencas negativas sao desconsiderados."
    )

    linhas.append(
        "O custo do disco corresponde ao EBS provisionado."
    )

    linhas.append(
        "A economia de Rightsizing e preliminar e depende "
        "de validacao tecnica e financeira."
    )

    linhas.append(
        "A ausencia de capturas nao comprova que "
        "a instancia estava desligada."
    )

    linhas.append("ECOMCORE - MONITORAMENTO E FINOPS")

    return "\n".join(linhas)

LIMITE_SLACK = 3500


def verificar_slack_finops(config_banco, id_servidor):
    conexao = mysql.connector.connect(**config_banco)
    cursor = None

    try:
        cursor = conexao.cursor(dictionary=True)

        cursor.execute(
            "SELECT status FROM slack WHERE fk_servidor = %s LIMIT 1",
            (id_servidor,)
        )

        linha = cursor.fetchone()

        return linha is not None and bool(linha["status"])

    finally:
        if cursor is not None:
            cursor.close()

        conexao.close()


def enviar_relatorio_finops_slack(webhook_url, texto):
    try:
        partes = []

        while texto:
            partes.append(texto[:LIMITE_SLACK])
            texto = texto[LIMITE_SLACK:]

        for indice, parte in enumerate(partes, start=1):

            mensagem = (
                f"Relatorio Financeiro EcomCore "
                f"({indice}/{len(partes)})\n"
                f"```{parte}```"
            )

            pedido = urllib.request.Request(
                webhook_url,
                data=json.dumps({
                    "text": mensagem
                }).encode("utf-8"),
                headers={
                    "Content-Type": "application/json"
                }
            )

            with urllib.request.urlopen(
                pedido, timeout=10
            ) as resposta:

                if resposta.status != 200:
                    return False

        return True

    except Exception as erro:
        print(
            "[ERRO] Falha no envio do relatorio FinOps:",
            type(erro).__name__
        )

        return False


def gerar_e_enviar_relatorio_finops(
    config_banco,
    id_servidor,
    dados,
    webhook_url=None,
    pasta="/tmp/relatorios/finops"
):
    agora = datetime.now()

    texto = gerar_relatorio(dados)

    os.makedirs(pasta, exist_ok=True)

    nome_arquivo = (
        f"relatorio_finops_servidor{id_servidor}_"
        f"{agora:%Y%m%d_%H%M%S}_"
        f"{uuid4().hex[:8]}.txt"
    )

    arquivo = os.path.join(pasta, nome_arquivo)

    with open(arquivo, "w", encoding="utf-8") as saida:
        saida.write(texto)

    print(f"[OK] Relatorio FinOps salvo em {arquivo}")

    resultado = {
        "texto": texto,
        "nomeArquivo": nome_arquivo,
        "slackEnviado": False,
        "statusSlack": "nao_enviado"
    }

    try:
        slack_ativo = verificar_slack_finops(
            config_banco,
            id_servidor
        )

    except mysql.connector.Error:
        resultado["statusSlack"] = "erro_configuracao"
        return resultado

    if not slack_ativo:
        resultado["statusSlack"] = "desativado"
        return resultado

    if not webhook_url:
        resultado["statusSlack"] = "webhook_ausente"
        return resultado

    enviado = enviar_relatorio_finops_slack(
        webhook_url,
        texto
    )

    resultado["slackEnviado"] = enviado

    if enviado:
        resultado["statusSlack"] = "enviado"
        print("[OK] Relatorio FinOps enviado ao Slack.")

    else:
        resultado["statusSlack"] = "falha_envio"

    return resultado