import calendar
import math
import mysql.connector
from datetime import datetime

COTACAO_DOLAR = 5.30

INSTANCIA_ATUAL = "t3a.medium"
INSTANCIA_ALTERNATIVA = "t4g.medium"

PRECO_EC2_HORA = 0.0376
PRECO_ALTERNATIVA_HORA = 0.0336
PRECO_EBS_GIB = 0.08

ARMAZENAMENTO_GIB = 25
RAM_ATUAL = 3.8
RAM_ALTERNATIVA = 4.0

REGIAO = "us-east-1"
INTERVALO_CAPTURA = 15

COMPATIBILIDADE_ARM_VALIDADA = False
TARIFAS_VALIDADAS = False


def calcular_horas_mes():
    agora = datetime.now()

    dias_mes = calendar.monthrange(
        agora.year, agora.month
    )[1]

    return dias_mes * 24


def calcular_custos():
    horas_mes = calcular_horas_mes()

    custo_ec2 = (
        PRECO_EC2_HORA
        * horas_mes
        * COTACAO_DOLAR
    )

    custo_ebs = (
        PRECO_EBS_GIB
        * ARMAZENAMENTO_GIB
        * COTACAO_DOLAR
    )

    custo_total = custo_ec2 + custo_ebs

    return {
        "instancia": INSTANCIA_ATUAL,
        "regiao": REGIAO,
        "moeda": "BRL",
        "horasMes": horas_mes,
        "custoEC2": round(custo_ec2, 2),
        "custoEBS": round(custo_ebs, 2),
        "custoTotal": round(custo_total, 2)
    }


def calcular_tempo_capturado(quantidade_capturas, intervalo):
    return quantidade_capturas * intervalo


def calcular_custo_capturado(segundos):
    horas_mes = calcular_horas_mes()

    custo_ec2_hora = PRECO_EC2_HORA * COTACAO_DOLAR

    custo_ebs_mes = (
        PRECO_EBS_GIB
        * ARMAZENAMENTO_GIB
        * COTACAO_DOLAR
    )

    custo_ebs_hora = custo_ebs_mes / horas_mes

    horas_capturadas = segundos / 3600

    custo = (
        custo_ec2_hora + custo_ebs_hora
    ) * horas_capturadas

    return round(custo, 2)


def buscar_capturas(config_banco, id_servidor):
    conexao = mysql.connector.connect(**config_banco)
    cursor = None

    try:
        cursor = conexao.cursor(dictionary=True)

        cursor.execute(
            """
            SELECT
                tc.nome AS componente,
                et.id AS especificacao,
                cap.valor,
                cap.horario
            FROM captura cap
            JOIN especificacao_tecnica et
                ON et.id = cap.fk_especificacao_tecnica
            JOIN componente c
                ON c.id = et.fk_componente
            JOIN tipo_componente tc
                ON tc.id = c.fk_tipo_componente
            WHERE et.fk_servidor = %s
                AND et.ativo = 1
                AND tc.nome IN (
                    'CPU',
                    'RAM',
                    'Disco',
                    'Rede Enviada',
                    'Rede Recebida'
                )
                AND cap.horario >= DATE_FORMAT(
                    CURRENT_DATE(), '%Y-%m-01'
                )
                AND cap.horario <= NOW()
            ORDER BY cap.horario ASC, cap.id ASC
            """,
            (id_servidor,)
        )

        return cursor.fetchall()

    finally:
        if cursor is not None:
            cursor.close()

        conexao.close()


def buscar_historico_rightsizing(config_banco, id_servidor):
    conexao = mysql.connector.connect(**config_banco)
    cursor = None

    try:
        cursor = conexao.cursor(dictionary=True)

        cursor.execute(
            """
            SELECT
                tc.nome AS componente,
                et.id AS especificacao,
                cap.valor,
                cap.horario
            FROM captura cap
            JOIN especificacao_tecnica et
                ON et.id = cap.fk_especificacao_tecnica
            JOIN componente c
                ON c.id = et.fk_componente
            JOIN tipo_componente tc
                ON tc.id = c.fk_tipo_componente
            WHERE et.fk_servidor = %s
                AND et.ativo = 1
                AND et.id IN (37, 38)
                AND cap.horario >= NOW() - INTERVAL 30 DAY
                AND cap.horario <= NOW()
            ORDER BY cap.horario ASC, cap.id ASC
            """,
            (id_servidor,)
        )

        return cursor.fetchall()

    finally:
        if cursor is not None:
            cursor.close()

        conexao.close()


def separar_capturas(capturas):
    grupos = {
        "CPU": [],
        "RAM": [],
        "Disco": [],
        "Rede Enviada": [],
        "Rede Recebida": []
    }

    for captura in capturas:
        componente = captura["componente"]

        if componente in grupos:
            grupos[componente].append(captura)

    return grupos


def filtrar_especificacao(capturas, especificacao):
    resultado = []

    for captura in capturas:
        if captura["especificacao"] == especificacao:
            resultado.append(captura)

    return resultado


def calcular_media(valores):
    if len(valores) == 0:
        return None

    return round(sum(valores) / len(valores), 2)


def calcular_percentil95(valores):
    if len(valores) == 0:
        return None

    valores_ordenados = sorted(valores)

    posicao = math.ceil(
        len(valores_ordenados) * 0.95
    ) - 1

    return round(valores_ordenados[posicao], 2)


def calcular_estatisticas(capturas):
    valores = []

    for captura in capturas:
        valores.append(float(captura["valor"]))

    if len(valores) == 0:
        return {
            "quantidade": 0,
            "media": None,
            "minimo": None,
            "maximo": None,
            "percentil95": None
        }

    return {
        "quantidade": len(valores),
        "media": calcular_media(valores),
        "minimo": min(valores),
        "maximo": max(valores),
        "percentil95": calcular_percentil95(valores)
    }


def classificar_memoria(demanda_p95, demanda_maxima, capacidade):
    percentual = demanda_p95 / capacidade * 100
    if demanda_maxima > capacidade or percentual > 85:
        nivel = "CRITICO"
    elif percentual > 70:
        nivel = "ATENCAO"
    else:
        nivel = "NORMAL"
    return {
        "ocupacaoPercentual": round(percentual, 2),
        "margemGiB": round(capacidade - demanda_p95, 2),
        "nivel": nivel
    }


def classificar_economia(percentual):
    if percentual is None:
        return {"nivel": "ATENCAO", "classificacao": "Economia indisponivel"}
    if percentual <= 0:
        return {"nivel": "CRITICO", "classificacao": "Sem vantagem financeira"}
    if percentual < 5:
        return {"nivel": "ATENCAO", "classificacao": "Baixa economia"}
    return {"nivel": "NORMAL", "classificacao": "Economia potencial relevante"}


def classificar_cobertura(segundos):
    total = 30 * 24 * 3600
    percentual = min(100, max(0, segundos / total * 100))
    if percentual < 50:
        nivel = "CRITICO"
    elif percentual < 90:
        nivel = "ATENCAO"
    else:
        nivel = "NORMAL"
    return {"nivel": nivel, "percentual": round(percentual, 2),
            "segundosAmostrados": segundos, "segundosPeriodo": total}


def analisar_rightsizing(config_banco, id_servidor):
    if id_servidor != 5:
        raise ValueError(
            "Servidor sem configuracao de Rightsizing."
        )

    capturas = buscar_historico_rightsizing(
        config_banco, id_servidor
    )

    grupos = separar_capturas(capturas)

    cpu = calcular_estatisticas(grupos["CPU"])
    ram = calcular_estatisticas(grupos["RAM"])

    if cpu["quantidade"] == 0 or ram["quantidade"] == 0:
        return {
            "status": "dados_insuficientes",
            "economiaPotencialMensal": None,
            "classificacaoEconomia": classificar_economia(None),
            "coberturaMonitoramento": classificar_cobertura(cpu["quantidade"] * INTERVALO_CAPTURA)
        }

    demanda_media = RAM_ATUAL * ram["media"] / 100

    demanda_maxima = RAM_ATUAL * ram["maximo"] / 100

    demanda_p95 = RAM_ATUAL * ram["percentil95"] / 100

    horas_mes = calcular_horas_mes()

    custo_atual = (
        PRECO_EC2_HORA * horas_mes
        + PRECO_EBS_GIB * ARMAZENAMENTO_GIB
    ) * COTACAO_DOLAR

    custo_alternativo = (
        PRECO_ALTERNATIVA_HORA * horas_mes
        + PRECO_EBS_GIB * ARMAZENAMENTO_GIB
    ) * COTACAO_DOLAR

    economia = custo_atual - custo_alternativo

    percentual_economia = (
        economia / custo_atual
    ) * 100

    tempo_amostrado = (
        cpu["quantidade"] * INTERVALO_CAPTURA
    )

    if demanda_maxima > RAM_ALTERNATIVA:
        status = "capacidade_insuficiente"

        justificativa = (
            "A demanda maxima de memoria supera "
            "a capacidade da instancia alternativa."
        )

        economia_potencial = None

    elif economia <= 0:
        status = "sem_economia"

        justificativa = (
            "A alternativa nao apresenta reducao "
            "de custos nas tarifas configuradas."
        )

        economia_potencial = 0

    else:
        status = "analise_preliminar"

        justificativa = (
            "A alternativa possui capacidade nominal "
            "de memoria suficiente, mas depende de "
            "validacao de desempenho, arquitetura ARM, "
            "tarifas e representatividade das capturas."
        )

        economia_potencial = round(economia, 2)

    return {
        "periodo": "Ultimos 30 dias",
        "instanciaAtual": INSTANCIA_ATUAL,
        "instanciaAlternativa": INSTANCIA_ALTERNATIVA,
        "cpu": cpu,
        "ram": ram,
        "demandaMediaRAM": round(demanda_media, 2),
        "demandaMaximaRAM": round(demanda_maxima, 2),
        "demandaP95RAM": round(demanda_p95, 2),
        "capacidadeAlternativaRAM": RAM_ALTERNATIVA,
        "viabilidadeMemoria": classificar_memoria(demanda_p95, demanda_maxima, RAM_ALTERNATIVA),
        "tempoAmostradoSegundos": tempo_amostrado,
        "classificacaoEconomia": classificar_economia(percentual_economia),
        "coberturaMonitoramento": classificar_cobertura(tempo_amostrado),
        "custoAtual": round(custo_atual, 2),
        "custoAlternativo": round(custo_alternativo, 2),
        "economiaPotencialMensal": economia_potencial,
        "percentualEconomia": round(
            percentual_economia, 2
        ),
        "compatibilidadeARM": COMPATIBILIDADE_ARM_VALIDADA,
        "tarifasValidadas": TARIFAS_VALIDADAS,
        "status": status,
        "justificativa": justificativa
    }


def calcular_projecao_mensal():
    horas_mes = calcular_horas_mes()
    dias_mes = horas_mes // 24

    custo_ebs_mes = (
        PRECO_EBS_GIB
        * ARMAZENAMENTO_GIB
        * COTACAO_DOLAR
    )

    custo_ebs_dia = custo_ebs_mes / dias_mes

    custo_atual_dia = (
        PRECO_EC2_HORA * 24 * COTACAO_DOLAR
        + custo_ebs_dia
    )

    custo_alternativo_dia = (
        PRECO_ALTERNATIVA_HORA * 24 * COTACAO_DOLAR
        + custo_ebs_dia
    )

    projecao = []

    for dia in range(dias_mes + 1):
        projecao.append({
            "dia": dia,
            "custoAtual": round(
                custo_atual_dia * dia, 2
            ),
            "custoAlternativo": round(
                custo_alternativo_dia * dia, 2
            )
        })

    return projecao


def calcular_trafego_rede(capturas):
    trafego_total = 0.0
    tempo_total = 0

    capturas_ordenadas = sorted(
        capturas,
        key=lambda captura: captura["horario"]
    )

    for i in range(1, len(capturas_ordenadas)):
        anterior = capturas_ordenadas[i - 1]
        atual = capturas_ordenadas[i]

        diferenca = (
            float(atual["valor"])
            - float(anterior["valor"])
        )

        intervalo = (
            atual["horario"] - anterior["horario"]
        ).total_seconds()

        if diferenca >= 0 and 0 < intervalo <= 45:
            trafego_total += diferenca
            tempo_total += intervalo

    taxa_media = None

    if tempo_total > 0:
        taxa_media = trafego_total / tempo_total

    return {
        "trafegoMiB": round(trafego_total, 6),
        "tempoSegundos": tempo_total,
        "taxaMediaMiBs": taxa_media
    }


def calcular_custos_componentes(grupos):
    custos = calcular_custos()

    cpu = calcular_estatisticas(
        filtrar_especificacao(grupos["CPU"], 38)
    )

    ram = calcular_estatisticas(
        filtrar_especificacao(grupos["RAM"], 37)
    )

    rede_recebida = calcular_trafego_rede(
        filtrar_especificacao(
            grupos["Rede Recebida"], 40
        )
    )

    rede_enviada = calcular_trafego_rede(
        filtrar_especificacao(
            grupos["Rede Enviada"], 41
        )
    )

    if (
        cpu["media"] is None
        or ram["media"] is None
        or rede_recebida["taxaMediaMiBs"] is None
        or rede_enviada["taxaMediaMiBs"] is None
    ):
        return {
            "status": "dados_insuficientes",
            "componentes": []
        }

    taxa_rede = (
        rede_recebida["taxaMediaMiBs"]
        + rede_enviada["taxaMediaMiBs"]
    )

    trafego_total = (
        rede_recebida["trafegoMiB"]
        + rede_enviada["trafegoMiB"]
    )

    referencia_rede = 1.0

    indice_rede = (
        taxa_rede / (taxa_rede + referencia_rede)
    )

    pontuacao_cpu = 0.40 * (cpu["media"] / 100)

    pontuacao_ram = 0.35 * (ram["media"] / 100)

    pontuacao_rede = 0.25 * indice_rede

    soma_pontuacoes = (
        pontuacao_cpu
        + pontuacao_ram
        + pontuacao_rede
    )

    if soma_pontuacoes == 0:
        return {
            "status": "dados_insuficientes",
            "componentes": []
        }

    custo_ec2 = custos["custoEC2"]

    custo_cpu = round(
        custo_ec2
        * pontuacao_cpu
        / soma_pontuacoes,
        2
    )

    custo_ram = round(
        custo_ec2
        * pontuacao_ram
        / soma_pontuacoes,
        2
    )

    custo_rede = round(
        custo_ec2
        * pontuacao_rede
        / soma_pontuacoes,
        2
    )

    custo_disco = custos["custoEBS"]

    ajuste = round(
        custo_ec2
        - custo_cpu
        - custo_ram
        - custo_rede,
        2
    )

    if custo_ram >= custo_cpu and custo_ram >= custo_rede:
        custo_ram = round(custo_ram + ajuste, 2)

    elif custo_cpu >= custo_rede:
        custo_cpu = round(custo_cpu + ajuste, 2)

    else:
        custo_rede = round(custo_rede + ajuste, 2)

    return {
        "status": "calculado",
        "metodologia": "Rateio gerencial estimado",
        "custoComputacao": custo_ec2,
        "custoArmazenamento": custo_disco,
        "mediaCPU": cpu["media"],
        "mediaRAM": ram["media"],
        "trafegoTotalMiB": round(trafego_total, 6),
        "taxaMediaRedeMiBs": round(taxa_rede, 6),
        "referenciaRedeMiBs": referencia_rede,
        "componentes": [
            {
                "nome": "CPU",
                "custo": custo_cpu
            },
            {
                "nome": "RAM",
                "custo": custo_ram
            },
            {
                "nome": "Disco",
                "custo": custo_disco
            },
            {
                "nome": "Rede",
                "custo": custo_rede
            }
        ],
        "custoTotal": round(
            custo_cpu
            + custo_ram
            + custo_disco
            + custo_rede,
            2
        )
    }

def gerar_alertas(rightsizing):
    alertas = []
    cobertura = rightsizing["coberturaMonitoramento"]
    alertas.append({
        "nivel": cobertura["nivel"],
        "titulo": f"Cobertura estimada: {cobertura['percentual']:.2f}%",
        "mensagem": "Amostragem nominal de CPU nos ultimos 30 dias. Nao comprova disponibilidade nem representatividade da carga."
    })
    economia = rightsizing["classificacaoEconomia"]
    percentual = rightsizing.get("percentualEconomia")
    if percentual is not None:
        alertas.append({
            "nivel": economia["nivel"],
            "titulo": f"{economia['classificacao']}: {percentual:.2f}%",
            "mensagem": "Comparacao teorica de tarifas; nao constitui aprovacao de migracao."
        })

    if rightsizing["status"] == "dados_insuficientes":
        alertas.append({
            "nivel": "ATENCAO",
            "titulo": "Dados insuficientes",
            "mensagem": (
                "Nao existem capturas suficientes "
                "para iniciar a analise."
            )
        })

        return alertas

    if rightsizing["status"] == "capacidade_insuficiente":
        alertas.append({
            "nivel": "CRITICO",
            "titulo": "Capacidade insuficiente",
            "mensagem": (
                "A alternativa nao suporta "
                "a demanda maxima de memoria."
            )
        })

    memoria = rightsizing["viabilidadeMemoria"]
    if rightsizing["status"] != "capacidade_insuficiente":
        alertas.append({
            "nivel": memoria["nivel"],
            "titulo": f"RAM alternativa: {memoria['ocupacaoPercentual']:.2f}% ({memoria['nivel']})",
            "mensagem": f"P95 ocupa {memoria['ocupacaoPercentual']:.2f}% da capacidade nominal alternativa."
        })

    if not COMPATIBILIDADE_ARM_VALIDADA:
        alertas.append({
            "nivel": "ATENCAO",
            "titulo": "Compatibilidade ARM",
            "mensagem": (
                "A compatibilidade da EcomCore "
                "com ARM64 ainda precisa ser testada."
            )
        })

    if not TARIFAS_VALIDADAS:
        alertas.append({
            "nivel": "ATENCAO",
            "titulo": "Tarifas estimadas",
            "mensagem": (
                "Os valores financeiros utilizam "
                "tarifas configuradas manualmente."
            )
        })

    return alertas


def gerar_indicadores(config_banco, id_servidor):
    if id_servidor != 5:
        raise ValueError(
            "Servidor ainda sem configuracao financeira."
        )

    capturas = buscar_capturas(
        config_banco, id_servidor
    )

    grupos = separar_capturas(capturas)

    capturas_cpu = filtrar_especificacao(
        grupos["CPU"], 38
    )

    capturas_ram = filtrar_especificacao(
        grupos["RAM"], 37
    )

    estatisticas_cpu = calcular_estatisticas(
        capturas_cpu
    )

    estatisticas_ram = calcular_estatisticas(
        capturas_ram
    )

    quantidade = estatisticas_cpu["quantidade"]

    segundos = calcular_tempo_capturado(
        quantidade, INTERVALO_CAPTURA
    )

    custo_capturado = calcular_custo_capturado(
        segundos
    )

    custos = calcular_custos()

    rightsizing = analisar_rightsizing(
        config_banco, id_servidor
    )

    projecao = calcular_projecao_mensal()

    componentes = calcular_custos_componentes(grupos)

    alertas = gerar_alertas(rightsizing)

    return {
        "idServidor": id_servidor,
        "periodo": datetime.now().strftime("%m/%Y"),
        "moeda": "BRL",
        "quantidadeCapturas": quantidade,
        "tempoCapturadoSegundos": segundos,
        "custoTotalCapturado": custo_capturado,
        "custoEstimadoServidor": custos["custoTotal"],
        "economiaPotencialMensal": rightsizing[
            "economiaPotencialMensal"
        ],
        "custos": custos,
        "cpu": estatisticas_cpu,
        "ram": estatisticas_ram,
        "rightsizing": rightsizing,
        "projecaoMensal": projecao,
        "custosComponentes": componentes,
        "alertas": alertas
    }
