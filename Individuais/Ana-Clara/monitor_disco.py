"""Captura métricas de armazenamento e grava no banco do projeto EcomCore.

A coleta de capacidade usa psutil. Métricas de desempenho são calculadas a partir
dos contadores cumulativos de I/O do disco físico; latência é estimada pelo tempo
médio por operação, e a utilização (%) usa contador de tempo ocupado quando o
Windows fornece esse contador, caso contrário fica como estimativa baseada em IOPS.
"""

import os
import time
import subprocess
import re
import argparse
import json
import urllib.request

import psutil
import mysql.connector


METRICAS_DISCO = {
    "disco_percentual": ("Uso de disco (%)", 80, 90),
    "disco_usado_gb": ("Disco usado (GB)", 0, 0),
    "disco_livre_gb": ("Disco livre (GB)", 0, 0),
    "disco_total_gb": ("Disco total (GB)", 0, 0),
    "disco_io_utilizacao_percent": ("Utilização I/O (%)", 80, 90),
    "disco_iops": ("IOPS", 0, 0),
    "disco_latencia_leitura_ms": ("Latência leitura (ms)", 0, 0),
    "disco_latencia_escrita_ms": ("Latência escrita (ms)", 0, 0),
    "disco_leitura_mb_s": ("Leitura (MB/s)", 0, 0),
    "disco_escrita_mb_s": ("Escrita (MB/s)", 0, 0),
}

_ultima_captura = None
_ultimo_io = None

# Parâmetros da previsão de esgotamento
LIMITE_PREVISAO = 1.0
MIN_PONTOS_PREVISAO = 6
MIN_HORAS_PREVISAO = 6

# Limite de caracteres da mensagem enviada ao Slack
LIMITE_SLACK = 3500


def _counter_busy_percent():
    """Tenta consultar % Disk Time via Windows Performance Counter."""
    if os.name != "nt":
        return None

    try:
        cmd = [
            "powershell",
            "-NoProfile",
            "-Command",
            r"(Get-Counter '\PhysicalDisk(_Total)\% Disk Time' -ErrorAction Stop).CounterSamples[0].CookedValue"
        ]

        output = subprocess.check_output(
            cmd,
            stderr=subprocess.DEVNULL,
            timeout=3,
            text=True
        ).strip()

        value = float(output.replace(",", "."))
        return max(0.0, min(100.0, value))

    except Exception:
        return None


def coletar_dados_disco(caminho=None):
    global _ultima_captura, _ultimo_io

    if caminho is None:
        caminho = (
            os.environ.get("DISCO_MONITORADO")
            or (
                os.path.abspath(os.sep)
                if os.name != "nt"
                else os.environ.get("SystemDrive", "C:") + "\\"
            )
        )

    uso = psutil.disk_usage(caminho)
    counters = psutil.disk_io_counters(perdisk=False)

    now = time.monotonic()
    gb = 1024 ** 3
    mb = 1024 ** 2

    read_mb_s = 0.0
    write_mb_s = 0.0
    iops = 0.0
    lat_read = 0.0
    lat_write = 0.0

    if (
        counters
        and _ultimo_io is not None
        and _ultima_captura is not None
    ):
        dt = max(now - _ultima_captura, 0.001)

        dr = max(counters.read_bytes - _ultimo_io.read_bytes, 0)
        dw = max(counters.write_bytes - _ultimo_io.write_bytes, 0)

        nr = max(counters.read_count - _ultimo_io.read_count, 0)
        nw = max(counters.write_count - _ultimo_io.write_count, 0)

        read_mb_s = dr / mb / dt
        write_mb_s = dw / mb / dt
        iops = (nr + nw) / dt

        lat_read = (
            (counters.read_time - _ultimo_io.read_time) / max(nr, 1)
            if nr else 0.0
        )

        lat_write = (
            (counters.write_time - _ultimo_io.write_time) / max(nw, 1)
            if nw else 0.0
        )

        lat_read = max(float(lat_read), 0.0)
        lat_write = max(float(lat_write), 0.0)

    _ultima_captura = now
    _ultimo_io = counters

    busy = _counter_busy_percent()

    # Indicador aproximado quando o contador nativo não está disponível.
    io_percent = busy if busy is not None else min(iops, 100.0)

    return {
        "disco_percentual": float(uso.percent),
        "disco_usado_gb": round(uso.used / gb, 2),
        "disco_livre_gb": round(uso.free / gb, 2),
        "disco_total_gb": round(uso.total / gb, 2),
        "disco_io_utilizacao_percent": round(float(io_percent), 2),
        "disco_iops": round(float(iops), 2),
        "disco_latencia_leitura_ms": round(float(lat_read), 3),
        "disco_latencia_escrita_ms": round(float(lat_write), 3),
        "disco_leitura_mb_s": round(float(read_mb_s), 3),
        "disco_escrita_mb_s": round(float(write_mb_s), 3),
    }


def preparar_especificacoes_disco(config_banco, id_servidor):
    conexao = mysql.connector.connect(**config_banco)
    cursor = None

    try:
        cursor = conexao.cursor(dictionary=True)

        cursor.execute(
            "SELECT id FROM tipo_componente WHERE nome=%s LIMIT 1",
            ("Disco",)
        )

        tipo = cursor.fetchone()

        if tipo is None:
            raise ValueError("Tipo de componente 'Disco' não cadastrado.")

        for descricao, attention, critical in METRICAS_DISCO.values():

            cursor.execute(
                """
                SELECT id
                FROM componente
                WHERE fk_tipo_componente=%s
                  AND descricao=%s
                LIMIT 1
                """,
                (tipo["id"], descricao)
            )

            comp = cursor.fetchone()

            if comp is None:
                cursor.execute(
                    """
                    INSERT INTO componente
                        (descricao, fk_tipo_componente)
                    VALUES (%s, %s)
                    """,
                    (descricao, tipo["id"])
                )

                component_id = cursor.lastrowid

            else:
                component_id = comp["id"]

            cursor.execute(
                """
                SELECT id
                FROM especificacao_tecnica
                WHERE fk_servidor=%s
                  AND fk_componente=%s
                  AND ativo=1
                LIMIT 1
                """,
                (id_servidor, component_id)
            )

            if cursor.fetchone():
                continue

            cursor.execute(
                """
                INSERT INTO metrica
                    (limite_atencao, limite_critico)
                VALUES (%s, %s)
                """,
                (attention, critical)
            )

            metric_id = cursor.lastrowid

            cursor.execute(
                """
                INSERT INTO especificacao_tecnica
                    (fk_servidor, fk_componente, fk_metrica, ativo)
                VALUES (%s, %s, %s, 1)
                """,
                (id_servidor, component_id, metric_id)
            )

        conexao.commit()

    except Exception:
        conexao.rollback()
        raise

    finally:
        if cursor:
            cursor.close()

        conexao.close()


def gravar_metricas_disco(config_banco, id_servidor):
    dados = coletar_dados_disco()

    descricoes = tuple(
        item[0] for item in METRICAS_DISCO.values()
    )

    conexao = mysql.connector.connect(**config_banco)
    cursor = None

    try:
        cursor = conexao.cursor(dictionary=True)

        marks = ", ".join(["%s"] * len(descricoes))

        cursor.execute(
            f"""
            SELECT
                et.id AS especificacao_id,
                c.descricao
            FROM especificacao_tecnica et
            JOIN componente c
                ON c.id=et.fk_componente
            WHERE et.fk_servidor=%s
              AND et.ativo=1
              AND c.descricao IN ({marks})
            """,
            (id_servidor, *descricoes)
        )

        specs = {
            r["descricao"]: r["especificacao_id"]
            for r in cursor.fetchall()
        }

        for key, (desc, _, _) in METRICAS_DISCO.items():

            spec = specs.get(desc)

            if spec is not None:
                cursor.execute(
                    """
                    INSERT INTO captura
                        (valor, horario, fk_especificacao_tecnica)
                    VALUES (%s, NOW(), %s)
                    """,
                    (dados[key], spec)
                )

        conexao.commit()
        return dados

    except Exception:
        conexao.rollback()
        raise

    finally:
        if cursor:
            cursor.close()

        conexao.close()


def buscar_metricas_disco(config_banco, id_servidor, limite=30):
    descricoes = tuple(
        item[0] for item in METRICAS_DISCO.values()
    )

    conexao = mysql.connector.connect(**config_banco)
    cursor = None

    try:
        cursor = conexao.cursor(dictionary=True)

        marks = ", ".join(["%s"] * len(descricoes))

        cursor.execute(
            f"""
            SELECT
                c.descricao,
                cap.valor,
                cap.horario
            FROM captura cap
            JOIN especificacao_tecnica et
                ON et.id=cap.fk_especificacao_tecnica
            JOIN componente c
                ON c.id=et.fk_componente
            WHERE et.fk_servidor=%s
              AND et.ativo=1
              AND c.descricao IN ({marks})
            ORDER BY cap.horario DESC, cap.id DESC
            LIMIT %s
            """,
            (
                id_servidor,
                *descricoes,
                limite * len(descricoes)
            )
        )

        grouped = {}

        for row in reversed(cursor.fetchall()):

            timestamp = row["horario"].strftime(
                "%Y-%m-%d %H:%M:%S"
            )

            entry = grouped.setdefault(
                timestamp,
                {
                    "horario": row["horario"].strftime("%H:%M:%S")
                }
            )

            key = next(
                (
                    k for k, v in METRICAS_DISCO.items()
                    if v[0] == row["descricao"]
                ),
                None
            )

            if key:
                entry[key] = float(row["valor"])

        return list(grouped.values())[-limite:]

    finally:
        if cursor:
            cursor.close()

        conexao.close()


def _regressao_linear(xs, ys):
    """Mínimos quadrados simples. Retorna inclinação, intercepto e r2."""
    n = len(xs)

    mx = sum(xs) / n
    my = sum(ys) / n

    sxx = sum((x - mx) ** 2 for x in xs)

    if sxx == 0:
        return 0.0, my, 0.0

    sxy = sum(
        (x - mx) * (y - my)
        for x, y in zip(xs, ys)
    )

    slope = sxy / sxx
    intercept = my - slope * mx

    sst = sum((y - my) ** 2 for y in ys)

    sse = sum(
        (y - (slope * x + intercept)) ** 2
        for x, y in zip(xs, ys)
    )

    r2 = 1.0 - sse / sst if sst > 0 else 1.0

    return slope, intercept, max(0.0, min(1.0, r2))


def _prever_janela(
    pontos,
    usado_atual,
    total_gb,
    limite_gb,
    dias_janela
):
    """Recebe pontos de horário e armazenamento usado."""
    if len(pontos) < MIN_PONTOS_PREVISAO:
        return None

    t0 = pontos[0][0]

    xs = [
        (t - t0) / 86400.0
        for t, _ in pontos
    ]

    ys = [
        u for _, u in pontos
    ]

    if xs[-1] < MIN_HORAS_PREVISAO / 24.0:
        return None

    taxa, _, r2 = _regressao_linear(xs, ys)

    resultado = {
        "janela_dias": dias_janela,
        "taxa_gb_dia": round(taxa, 3),
        "r2": round(r2, 3),
        "base_dias": round(xs[-1], 2)
    }

    resultado["dias_restantes"] = (
        None
        if taxa <= 0
        else max((limite_gb - usado_atual) / taxa, 0.0)
    )

    return resultado


def buscar_previsao_disco(config_banco, id_servidor):
    """Prevê o esgotamento do disco utilizando regressão linear."""

    conexao = mysql.connector.connect(**config_banco)
    cursor = None

    try:
        cursor = conexao.cursor(dictionary=True)

        # 1. Busca a capacidade total do disco
        cursor.execute(
            """
            SELECT cap.valor
            FROM captura cap
            JOIN especificacao_tecnica et
                ON et.id = cap.fk_especificacao_tecnica
            JOIN componente c
                ON c.id = et.fk_componente
            WHERE et.fk_servidor = %s
              AND et.ativo = 1
              AND c.descricao = %s
            ORDER BY cap.horario DESC, cap.id DESC
            LIMIT 1
            """,
            (id_servidor, "Disco total (GB)")
        )

        linha_total = cursor.fetchone()

        if not linha_total or float(linha_total["valor"]) <= 0:
            return {"status": "sem_dados"}

        total_gb = float(linha_total["valor"])
        limite_gb = total_gb * LIMITE_PREVISAO

        # 2. Busca histórico de utilização dos últimos 30 dias
        cursor.execute(
            """
            SELECT cap.valor, cap.horario
            FROM captura cap
            JOIN especificacao_tecnica et
                ON et.id = cap.fk_especificacao_tecnica
            JOIN componente c
                ON c.id = et.fk_componente
            WHERE et.fk_servidor = %s
              AND et.ativo = 1
              AND c.descricao = %s
              AND cap.horario >= DATE_SUB(NOW(), INTERVAL 30 DAY)
            ORDER BY cap.horario ASC, cap.id ASC
            """,
            (id_servidor, "Disco usado (GB)")
        )

        registros = cursor.fetchall()

        if not registros:
            return {"status": "sem_dados"}

        # 3. Agrupa por hora
        agrupados = {}

        for registro in registros:

            horario = registro["horario"]
            usado = float(registro["valor"])

            hora = horario.replace(
                minute=0,
                second=0,
                microsecond=0
            )

            if hora not in agrupados:
                agrupados[hora] = usado
            else:
                agrupados[hora] = min(
                    agrupados[hora],
                    usado
                )

        pontos = sorted(
            [
                (hora.timestamp(), usado)
                for hora, usado in agrupados.items()
            ],
            key=lambda p: p[0]
        )

        if not pontos:
            return {"status": "sem_dados"}

        usado_atual = float(registros[-1]["valor"])

        base = {
            "usado_gb": round(usado_atual, 2),
            "total_gb": round(total_gb, 2),
            "percentual": round(
                usado_atual / total_gb * 100,
                1
            )
        }

        fim = pontos[-1][0]
        candidatos = []

        # 4. Calcula previsões para as janelas de 7 e 30 dias
        for dias in (7, 30):

            pontos_janela = [
                p for p in pontos
                if p[0] >= fim - dias * 86400
            ]

            resultado = _prever_janela(
                pontos_janela,
                usado_atual,
                total_gb,
                limite_gb,
                dias
            )

            if resultado:
                candidatos.append(resultado)

        # 5. Histórico insuficiente
        if not candidatos:
            return {
                **base,
                "status": "coletando",
                "base_dias": round(
                    (fim - pontos[0][0]) / 86400.0,
                    2
                )
            }

        # 6. Disco já atingiu capacidade
        if usado_atual >= limite_gb:
            return {
                **base,
                "status": "cheio",
                "dias_restantes": 0.0
            }

        # 7. Se não existe crescimento, considera estável
        crescentes = [
            c for c in candidatos
            if c["dias_restantes"] is not None
        ]

        if not crescentes:
            return {
                **base,
                **candidatos[0],
                "status": "estavel",
                "dias_restantes": None
            }

        # 8. Seleciona a previsão mais pessimista
        escolhido = min(
            crescentes,
            key=lambda c: c["dias_restantes"]
        )

        escolhido["dias_restantes"] = round(
            escolhido["dias_restantes"],
            1
        )

        confiavel = (
            escolhido["r2"] >= 0.5
            and escolhido["base_dias"] >= 3
        )

        return {
            **base,
            **escolhido,
            "status": "ok",
            "confiavel": confiavel
        }

    finally:
        if cursor:
            cursor.close()

        conexao.close()


# ---------------------------------------------------------------------
# RELATÓRIO DAS MÉTRICAS DE DISCO COM ENVIO AO SLACK
# ---------------------------------------------------------------------


def buscar_dados_relatorio_disco(
    config_banco,
    id_servidor,
    minutos=5
):
    """Busca estatísticas de armazenamento e alertas do período."""

    conexao = mysql.connector.connect(**config_banco)
    cursor = None

    try:
        cursor = conexao.cursor(dictionary=True)

        cursor.execute("SELECT NOW() AS agora")
        agora = cursor.fetchone()["agora"]

        descricoes = [
            dados[0]
            for dados in METRICAS_DISCO.values()
        ]

        marcadores = ", ".join(
            ["%s"] * len(descricoes)
        )

        # Busca estatísticas das métricas de disco
        cursor.execute(
            f"""
            SELECT
                c.descricao,
                COUNT(cap.id) AS amostras,
                MIN(cap.valor) AS minimo,
                AVG(cap.valor) AS media,
                MAX(cap.valor) AS maximo
            FROM especificacao_tecnica et
            JOIN componente c
                ON c.id = et.fk_componente
            JOIN captura cap
                ON cap.fk_especificacao_tecnica = et.id
            WHERE et.fk_servidor = %s
              AND et.ativo = 1
              AND c.descricao IN ({marcadores})
              AND cap.horario >= NOW() - INTERVAL %s MINUTE
            GROUP BY c.descricao
            ORDER BY c.descricao
            """,
            (id_servidor, *descricoes, minutos)
        )

        metricas = cursor.fetchall()

        # Busca alertas relacionados às métricas de disco
        cursor.execute(
            f"""
            SELECT
                c.descricao,
                a.nivel,
                COUNT(*) AS quantidade
            FROM alerta a
            JOIN captura cap
                ON cap.id = a.fk_captura
            JOIN especificacao_tecnica et
                ON et.id = cap.fk_especificacao_tecnica
            JOIN componente c
                ON c.id = et.fk_componente
            WHERE et.fk_servidor = %s
              AND et.ativo = 1
              AND c.descricao IN ({marcadores})
              AND a.data >= NOW() - INTERVAL %s MINUTE
            GROUP BY c.descricao, a.nivel
            ORDER BY c.descricao, a.nivel
            """,
            (id_servidor, *descricoes, minutos)
        )

        alertas = cursor.fetchall()

        # Verifica se o envio pelo Slack está habilitado
        try:
            cursor.execute(
                """
                SELECT status
                FROM slack
                WHERE fk_servidor = %s
                LIMIT 1
                """,
                (id_servidor,)
            )

            linha = cursor.fetchone()

            slack_ativo = (
                True
                if linha is None
                else bool(linha["status"])
            )

        except mysql.connector.Error:
            slack_ativo = True

        return agora, metricas, alertas, slack_ativo

    finally:
        if cursor is not None:
            cursor.close()

        conexao.close()


def formatar_relatorio_disco(
    id_servidor,
    minutos,
    agora,
    metricas,
    alertas,
    previsao=None
):
    """Monta relatório textual focado em capacidade e desempenho."""

    linhas = [
        f"RELATORIO DE DISCO - SERVIDOR {id_servidor}",
        f"Periodo analisado: ultimos {minutos} minutos",
        f"Gerado em: {agora:%d/%m/%Y %H:%M:%S}",
        "",
        "1. INDICADORES DE ARMAZENAMENTO E DESEMPENHO",
    ]

    nomes = {
        "Uso de disco (%)": "Ocupacao do disco (%)",
        "Disco usado (GB)": "Espaco utilizado (GB)",
        "Disco livre (GB)": "Espaco disponivel (GB)",
        "Disco total (GB)": "Capacidade total (GB)",
        "Utilização I/O (%)": "Utilizacao de I/O (%)",
        "IOPS": "Operacoes de I/O por segundo",
        "Latência leitura (ms)": "Latencia de leitura (ms)",
        "Latência escrita (ms)": "Latencia de escrita (ms)",
        "Leitura (MB/s)": "Taxa de leitura (MB/s)",
        "Escrita (MB/s)": "Taxa de escrita (MB/s)",
    }

    if not metricas:
        linhas.append(
            "Sem capturas de disco no periodo analisado."
        )

    else:
        for m in metricas:

            desc = m["descricao"]
            nome = nomes.get(desc, desc)

            unidade = (
                " GB" if "(GB)" in desc
                else "%" if "(%)" in desc
                else " ms" if "(ms)" in desc
                else " MB/s" if "(MB/s)" in desc
                else ""
            )

            linhas.append(
                f"- {nome}: "
                f"minimo {float(m['minimo']):.2f}{unidade}; "
                f"media {float(m['media']):.2f}{unidade}; "
                f"maximo {float(m['maximo']):.2f}{unidade}; "
                f"{int(m['amostras'])} amostras"
            )

    # Previsão de esgotamento
    linhas.extend([
        "",
        "2. PREVISAO DE ESGOTAMENTO"
    ])

    previsao = previsao or {}
    status = previsao.get("status", "indisponivel")

    if status == "ok":

        linhas.append(
            "Tempo estimado ate atingir a capacidade: "
            f"{previsao.get('dias_restantes', '--')} dias."
        )

        linhas.append(
            f"Uso atual: {previsao.get('usado_gb', '--')} GB de "
            f"{previsao.get('total_gb', '--')} GB "
            f"({previsao.get('percentual', '--')}%)."
        )

        linhas.append(
            "Crescimento estimado: "
            f"{previsao.get('taxa_gb_dia', '--')} GB/dia."
        )

        linhas.append(
            "Confiabilidade: "
            + (
                "alta/moderada"
                if previsao.get("confiavel")
                else "baixa; interpretar com cautela"
            )
        )

    elif status == "coletando":

        linhas.append(
            "Ainda nao ha historico suficiente para estimar "
            "a data de esgotamento."
        )

        linhas.append(
            f"Uso atual: {previsao.get('usado_gb', '--')} GB."
        )

    elif status == "estavel":

        linhas.append(
            "O uso do armazenamento esta estavel ou em queda."
        )

    elif status == "cheio":

        linhas.append(
            "ATENCAO CRITICA: o disco atingiu a capacidade configurada."
        )

    else:

        linhas.append(
            "Previsao indisponivel por falta de dados."
        )

    # Alertas
    linhas.extend([
        "",
        "3. ALERTAS DO PERIODO"
    ])

    if not alertas:

        linhas.append(
            "Nenhum alerta de disco registrado no periodo."
        )

    else:
        for alerta in alertas:

            linhas.append(
                f"- {nomes.get(alerta['descricao'], alerta['descricao'])}: "
                f"{int(alerta['quantidade'])} alerta(s) - "
                f"{alerta['nivel']}."
            )

    # Recomendações
    linhas.extend([
        "",
        "4. ANALISE E RECOMENDACOES",
        "- Acompanhar a ocupacao e o espaco livre para evitar indisponibilidade por falta de armazenamento.",
        "- Investigar picos de latencia ou de utilizacao de I/O, que podem afetar a leitura e gravacao de dados.",
        "- Se a previsao indicar esgotamento proximo, planejar limpeza, expansao ou redistribuicao do armazenamento.",
        "- Interpretar taxas de transferencia e IOPS considerando o horario e a carga de trabalho do servidor.",
    ])

    return "\n".join(linhas)


def enviar_relatorio_slack(webhook_url, texto):
    """Envia o relatório formatado para o Slack."""

    if len(texto) > LIMITE_SLACK:
        texto = (
            texto[:LIMITE_SLACK]
            + "\n... (relatorio cortado)"
        )

    try:
        pedido = urllib.request.Request(
            webhook_url,
            data=json.dumps({
                "text": f"```{texto}```"
            }).encode("utf-8"),
            headers={
                "Content-Type": "application/json"
            }
        )

        urllib.request.urlopen(
            pedido,
            timeout=10
        ).close()

        return True

    except Exception as erro:

        print(
            f"[ERRO] Falha ao enviar relatorio de disco ao Slack: {erro}"
        )

        return False


def gerar_e_enviar_relatorio_disco(
    config_banco,
    id_servidor,
    webhook_url=None,
    minutos=5,
    enviar=True,
    forcar=False,
    pasta="relatorios"
):
    """Gera o relatório de disco, salva em arquivo e envia ao Slack."""

    agora, metricas, alertas, slack_ativo = (
        buscar_dados_relatorio_disco(
            config_banco,
            id_servidor,
            minutos
        )
    )

    # Tenta incluir a previsão de esgotamento
    try:
        previsao = buscar_previsao_disco(
            config_banco,
            id_servidor
        )

    except Exception as erro:

        print(
            "[AVISO] Nao foi possivel incluir previsao no relatorio: "
            f"{erro}"
        )

        previsao = {
            "status": "indisponivel"
        }

    texto = formatar_relatorio_disco(
        id_servidor,
        minutos,
        agora,
        metricas,
        alertas,
        previsao
    )

    # Cria a pasta e salva o relatório
    os.makedirs(
        pasta,
        exist_ok=True
    )

    arquivo = os.path.join(
        pasta,
        (
            f"relatorio_disco_servidor{id_servidor}_"
            f"{agora:%Y%m%d_%H%M}.txt"
        )
    )

    with open(
        arquivo,
        "w",
        encoding="utf-8"
    ) as saida:

        saida.write(texto + "\n")

    print(
        f"[OK] Relatorio de disco salvo em {arquivo}"
    )

    if not enviar:
        return texto

    if not slack_ativo and not forcar:

        print(
            "[AVISO] slack.status = 0 para este servidor; "
            "relatorio nao enviado (use forcar=True)."
        )

        return texto

    if not webhook_url:

        print(
            "[AVISO] SLACK_WEBHOOK_URL ausente; "
            "relatorio nao enviado."
        )

        return texto

    if enviar_relatorio_slack(webhook_url, texto):

        print(
            "[OK] Relatorio de disco enviado ao Slack."
        )

    return texto


def _carregar_env(caminho):
    """Carrega variáveis de ambiente de um arquivo .env."""

    variaveis = {}

    with open(
        caminho,
        encoding="utf-8"
    ) as arquivo:

        for linha in arquivo:

            linha = linha.strip()

            if (
                not linha
                or linha.startswith("#")
                or "=" not in linha
            ):
                continue

            chave, valor = linha.split("=", 1)

            variaveis[chave.strip()] = (
                valor.strip().strip("\"'")
            )

    return variaveis


# ---------------------------------------------------------------------
# EXECUÇÃO DIRETA DO RELATÓRIO
# ---------------------------------------------------------------------

if __name__ == "__main__":

    parser = argparse.ArgumentParser(
        description="Relatorio das metricas de disco"
    )

    parser.add_argument(
        "--relatorio",
        action="store_true",
        help="gera o relatorio de disco"
    )

    parser.add_argument(
        "--minutos",
        type=int,
        default=5,
        help="periodo em minutos (padrao 5 min)"
    )

    parser.add_argument(
        "--nao-enviar",
        action="store_true",
        help="nao envia ao Slack"
    )

    parser.add_argument(
        "--forcar",
        action="store_true",
        help="envia mesmo com slack.status = 0"
    )

    parser.add_argument(
        "--pasta",
        default="relatorios",
        help="pasta do .txt"
    )

    args = parser.parse_args()

    if not args.relatorio:
        parser.print_help()
        raise SystemExit(0)

    pasta_atual = os.path.dirname(
        os.path.abspath(__file__)
    )

    caminho_env = os.environ.get("ENV_PATH") or next(
        (
            c for c in (
                os.path.join(
                    pasta_atual,
                    ".env.dev"
                ),
                os.path.abspath(
                    os.path.join(
                        pasta_atual,
                        "..",
                        "..",
                        ".env.dev"
                    )
                ),
            )
            if os.path.exists(c)
        ),
        os.path.join(
            pasta_atual,
            ".env.dev"
        )
    )

    env = _carregar_env(caminho_env)

    config_banco = {
        "host": env.get("DB_HOST"),
        "user": env.get("DB_USER"),
        "password": env.get("DB_PASSWORD"),
        "database": env.get("DB_DATABASE"),
        "port": int(env.get("DB_PORT", 3306)),
        "connection_timeout": 10,
    }

    gerar_e_enviar_relatorio_disco(
        config_banco,
        int(env["ID_SERVIDOR"]),
        env.get("SLACK_WEBHOOK_URL"),
        minutos=args.minutos,
        enviar=not args.nao_enviar,
        forcar=args.forcar,
        pasta=args.pasta
    )