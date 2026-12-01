"""Coleta, grava e consulta o histórico detalhado de memória RAM."""

import psutil
import mysql.connector
from datetime import datetime
from threading import Lock
from time import monotonic
import os
import json
import urllib.request


METRICAS_MEMORIA = {
    "ram_percentual": ("Uso de RAM (%)", 80, 90),
    "ram_usada_gb": ("RAM usada (GB)", 0, 0),
    "ram_disponivel_gb": ("RAM disponível (GB)", 0, 0),
    "ram_total_gb": ("RAM total (GB)", 0, 0),
}

# Faixas iniciais ajustáveis; devem ser calibradas conforme a carga do servidor.
LIMITES_PRESSAO_RAM = {
    "ram_baixa_max_pct": 59,
    "ram_moderada_max_pct": 79,
    "ram_alta_max_pct": 89,
    "disponivel_baixa_min_pct": 25,
    "disponivel_moderada_min_pct": 15,
    "disponivel_alta_min_pct": 8,
    "paginacao_ativa_mb_s": 1.0,
}
_LOCK_PAGINACAO = Lock()
_ULTIMA_PAGINACAO = None


def coletar_dados_memoria():
    memoria = psutil.virtual_memory()
    gb = 1024 ** 3
    return {
        "ram_percentual": float(memoria.percent),
        "ram_usada_gb": round(memoria.used / gb, 2),
        "ram_disponivel_gb": round(memoria.available / gb, 2),
        "ram_total_gb": round(memoria.total / gb, 2),
    }


def coletar_pressao_memoria(dados_ram=None):
    """Calcula a pressão usando a mesma captura RAM exibida no histórico, se fornecida."""
    global _ULTIMA_PAGINACAO
    memoria = psutil.virtual_memory()
    try:
        swap = psutil.swap_memory()
    except (psutil.Error, OSError):
        swap = None
    gb = 1024 ** 3
    mb = 1024 ** 2
    agora = monotonic()
    swap_in = getattr(swap, "sin", None) if swap is not None else None
    swap_out = getattr(swap, "sout", None) if swap is not None else None
    paging_in_mb_s = None
    paging_out_mb_s = None

    if swap_in is not None and swap_out is not None:
        with _LOCK_PAGINACAO:
            anterior = _ULTIMA_PAGINACAO
            atual = (int(swap_in), int(swap_out), agora)
            if anterior is not None and agora > anterior[2]:
                intervalo = agora - anterior[2]
                if atual[0] >= anterior[0] and atual[1] >= anterior[1]:
                    paging_in_mb_s = round((atual[0] - anterior[0]) / intervalo / mb, 2)
                    paging_out_mb_s = round((atual[1] - anterior[1]) / intervalo / mb, 2)
            _ULTIMA_PAGINACAO = atual

    if dados_ram:
        uso_pct = float(dados_ram.get("ram_percentual", memoria.percent))
        total_gb = float(dados_ram.get("ram_total_gb", memoria.total / gb))
        disponivel_pct = max(0.0, min(100.0, 100.0 - uso_pct))
        disponivel_gb = total_gb * disponivel_pct / 100
    else:
        uso_pct = float(memoria.percent)
        disponivel_gb = memoria.available / gb
        total_gb = memoria.total / gb
        disponivel_pct = memoria.available / memoria.total * 100 if memoria.total else 0
    limites = LIMITES_PRESSAO_RAM

    if uso_pct <= limites["ram_baixa_max_pct"]:
        nivel_uso = 0
    elif uso_pct <= limites["ram_moderada_max_pct"]:
        nivel_uso = 1
    elif uso_pct <= limites["ram_alta_max_pct"]:
        nivel_uso = 2
    else:
        nivel_uso = 3

    if disponivel_pct >= limites["disponivel_baixa_min_pct"]:
        nivel_disponibilidade = 0
    elif disponivel_pct >= limites["disponivel_moderada_min_pct"]:
        nivel_disponibilidade = 1
    elif disponivel_pct >= limites["disponivel_alta_min_pct"]:
        nivel_disponibilidade = 2
    else:
        nivel_disponibilidade = 3

    nivel = max(nivel_uso, nivel_disponibilidade)
    paginacao_mb_s = (paging_in_mb_s or 0) + (paging_out_mb_s or 0)
    paginacao_ativa = (
        (paging_in_mb_s is not None or paging_out_mb_s is not None)
        and paginacao_mb_s >= limites["paginacao_ativa_mb_s"]
        and (uso_pct >= 60 or disponivel_pct < limites["disponivel_baixa_min_pct"])
    )
    if paginacao_ativa:
        nivel = min(3, nivel + 1)

    niveis = ("Baixa", "Moderada", "Alta", "Crítica")
    descricoes = (
        "A memória apresenta disponibilidade confortável.",
        f"Consumo moderado; {disponivel_gb:.1f} GB disponíveis.",
        f"Memória disponível reduzida: {disponivel_gb:.1f} GB." if disponivel_pct < 25
        else f"Uso elevado de RAM ({uso_pct:.1f}%); {disponivel_gb:.1f} GB disponíveis.",
        f"Memória próxima da saturação; {disponivel_gb:.1f} GB disponíveis.",
    )

    total_swap = int(swap.total or 0) if swap is not None else 0
    usada_swap = int(swap.used or 0) if swap is not None else 0
    return {
        "nivel": niveis[nivel],
        "nivel_codigo": ("baixa", "moderada", "alta", "critica")[nivel],
        "descricao": descricoes[nivel] + (" Paginação ativa." if paginacao_ativa else ""),
        "ram_percentual": round(uso_pct, 1),
        "ram_disponivel_gb": round(disponivel_gb, 2),
        "ram_disponivel_percentual": round(disponivel_pct, 1),
        "ram_total_gb": round(total_gb, 2),
        "swap_percentual": round(usada_swap / total_swap * 100, 1) if total_swap else None,
        "swap_usada_gb": round(usada_swap / gb, 2),
        "swap_total_gb": round(total_swap / gb, 2),
        "paginacao_in_mb_s": paging_in_mb_s,
        "paginacao_out_mb_s": paging_out_mb_s,
        "paginacao_ativa": paginacao_ativa,
        "limites_referencia_pct": {
            "baixa_max": limites["ram_baixa_max_pct"],
            "moderada_max": limites["ram_moderada_max_pct"],
            "alta_max": limites["ram_alta_max_pct"],
        },
    }


def coletar_processos_memoria(limite=10):
    """Lista os processos com maior RSS, ignorando os que encerram durante a leitura."""
    total = psutil.virtual_memory().total
    processos = []
    for processo in psutil.process_iter(["pid", "name", "memory_info"]):
        try:
            info = processo.info
            rss = info["memory_info"].rss
            if rss <= 0:
                continue
            processos.append({
                "pid": info["pid"],
                "nome": info.get("name") or "Processo sem nome",
                "ram_mb": round(rss / (1024 ** 2), 1),
                "ram_gb": round(rss / (1024 ** 3), 2),
                "percentual_total": round(rss / total * 100, 2) if total else 0,
            })
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, AttributeError, TypeError):
            continue
    processos.sort(key=lambda item: item["ram_mb"], reverse=True)
    return processos[:max(1, min(int(limite), 10))]


def preparar_especificacoes_memoria(config_banco, id_servidor):
    """Cria componentes/especificações detalhadas se ainda não existirem."""
    conexao = mysql.connector.connect(**config_banco)
    cursor = None
    try:
        cursor = conexao.cursor(dictionary=True)
        cursor.execute(
            "SELECT id FROM tipo_componente WHERE nome = %s LIMIT 1", ("RAM",)
        )
        tipo = cursor.fetchone()
        if tipo is None:
            raise ValueError("O tipo de componente 'RAM' não está cadastrado.")

        for descricao, limite_atencao, limite_critico in METRICAS_MEMORIA.values():
            cursor.execute(
                "SELECT id FROM componente WHERE fk_tipo_componente = %s AND descricao = %s LIMIT 1",
                (tipo["id"], descricao),
            )
            componente = cursor.fetchone()
            if componente is None:
                cursor.execute(
                    "INSERT INTO componente (descricao, fk_tipo_componente) VALUES (%s, %s)",
                    (descricao, tipo["id"]),
                )
                componente_id = cursor.lastrowid
            else:
                componente_id = componente["id"]

            cursor.execute(
                "SELECT id FROM especificacao_tecnica WHERE fk_servidor = %s AND fk_componente = %s AND ativo = 1 LIMIT 1",
                (id_servidor, componente_id),
            )
            if cursor.fetchone() is not None:
                continue

            cursor.execute(
                "INSERT INTO metrica (limite_atencao, limite_critico) VALUES (%s, %s)",
                (limite_atencao, limite_critico),
            )
            metrica_id = cursor.lastrowid
            cursor.execute(
                "INSERT INTO especificacao_tecnica (fk_servidor, fk_componente, fk_metrica, ativo) VALUES (%s, %s, %s, 1)",
                (id_servidor, componente_id, metrica_id),
            )

        conexao.commit()
    except Exception:
        conexao.rollback()
        raise
    finally:
        if cursor is not None:
            cursor.close()
        conexao.close()


def gravar_metricas_memoria(config_banco, id_servidor):
    dados = coletar_dados_memoria()
    horario_coleta = datetime.now()
    descricoes = tuple(item[0] for item in METRICAS_MEMORIA.values())
    conexao = mysql.connector.connect(**config_banco)
    cursor = None
    try:
        cursor = conexao.cursor(dictionary=True)
        marcadores = ", ".join(["%s"] * len(descricoes))
        cursor.execute(
            f"""
            SELECT et.id AS especificacao_id, c.descricao
            FROM especificacao_tecnica et
            JOIN componente c ON c.id = et.fk_componente
            WHERE et.fk_servidor = %s AND et.ativo = 1
              AND c.descricao IN ({marcadores})
            """,
            (id_servidor, *descricoes),
        )
        especificacoes = {row["descricao"]: row["especificacao_id"] for row in cursor.fetchall()}
        for chave, (descricao, _, _) in METRICAS_MEMORIA.items():
            especificacao_id = especificacoes.get(descricao)
            if especificacao_id is not None:
                cursor.execute(
                    "INSERT INTO captura (valor, horario, fk_especificacao_tecnica) VALUES (%s, %s, %s)",
                    (dados[chave], horario_coleta, especificacao_id),
                )
        conexao.commit()
        return dados
    except Exception:
        conexao.rollback()
        raise
    finally:
        if cursor is not None:
            cursor.close()
        conexao.close()


def buscar_metricas_memoria(config_banco, id_servidor, limite=30):
    descricoes = tuple(item[0] for item in METRICAS_MEMORIA.values())
    conexao = mysql.connector.connect(**config_banco)
    cursor = None
    try:
        cursor = conexao.cursor(dictionary=True)
        marcadores = ", ".join(["%s"] * len(descricoes))
        cursor.execute(
            f"""
            SELECT c.descricao, cap.valor, cap.horario
            FROM captura cap
            JOIN especificacao_tecnica et ON et.id = cap.fk_especificacao_tecnica
            JOIN componente c ON c.id = et.fk_componente
            WHERE et.fk_servidor = %s AND et.ativo = 1
              AND c.descricao IN ({marcadores})
            ORDER BY cap.horario DESC, cap.id DESC
            LIMIT %s
            """,
            (id_servidor, *descricoes, limite * len(descricoes)),
        )
        por_horario = {}
        for row in reversed(cursor.fetchall()):
            hora = row["horario"].strftime("%H:%M:%S")
            registro = por_horario.setdefault(hora, {"horario": hora})
            chave = next((key for key, item in METRICAS_MEMORIA.items() if item[0] == row["descricao"]), None)
            if chave:
                registro[chave] = float(row["valor"])
        return list(por_horario.values())[-limite:]
    finally:
        if cursor is not None:
            cursor.close()
        conexao.close()


def buscar_comparativo_memoria_por_hora(config_banco, id_servidor):
    """Retorna médias de RAM usada/disponível agrupadas pela hora do dia."""
    descricoes = tuple(item[0] for item in METRICAS_MEMORIA.values())
    conexao = mysql.connector.connect(**config_banco)
    cursor = None
    try:
        cursor = conexao.cursor(dictionary=True)
        marcadores = ", ".join(["%s"] * len(descricoes))
        cursor.execute(
            f"""
            SELECT
                HOUR(cap.horario) AS hora,
                AVG(CASE WHEN c.descricao = %s THEN cap.valor END) AS ram_usada_gb,
                AVG(CASE WHEN c.descricao = %s THEN cap.valor END) AS ram_disponivel_gb,
                AVG(CASE WHEN c.descricao = %s THEN cap.valor END) AS ram_percentual,
                COUNT(DISTINCT DATE(cap.horario)) AS dias_amostrados
            FROM captura cap
            JOIN especificacao_tecnica et ON et.id = cap.fk_especificacao_tecnica
            JOIN componente c ON c.id = et.fk_componente
            WHERE et.fk_servidor = %s AND et.ativo = 1
              AND c.descricao IN ({marcadores})
            GROUP BY HOUR(cap.horario)
            ORDER BY hora
            """,
            (METRICAS_MEMORIA["ram_usada_gb"][0],
             METRICAS_MEMORIA["ram_disponivel_gb"][0],
             METRICAS_MEMORIA["ram_percentual"][0],
             id_servidor, *descricoes),
        )
        return [
            {
                "hora": int(row["hora"]),
                "ram_usada_gb": round(float(row["ram_usada_gb"] or 0), 2),
                "ram_disponivel_gb": round(float(row["ram_disponivel_gb"] or 0), 2),
                "ram_percentual": round(float(row["ram_percentual"] or 0), 1),
                "dias_amostrados": int(row["dias_amostrados"] or 0),
            }
            for row in cursor.fetchall()
        ]
    finally:
        if cursor is not None:
            cursor.close()
        conexao.close()



# ---------------------------------------------------------------------------
# Relatório das métricas de memória RAM com envio ao Slack
# ---------------------------------------------------------------------------

LIMITE_SLACK = 3500


def buscar_dados_relatorio_memoria(config_banco, id_servidor, minutos=5):
    """Busca métricas históricas, alertas e situação atual da memória RAM."""

    descricoes = tuple(item[0] for item in METRICAS_MEMORIA.values())
    marcadores = ", ".join(["%s"] * len(descricoes))

    conexao = mysql.connector.connect(**config_banco)
    cursor = None

    try:
        cursor = conexao.cursor(dictionary=True)

        cursor.execute("SELECT NOW() AS agora")
        agora = cursor.fetchone()["agora"]

        # Métricas históricas de RAM
        cursor.execute(
            f"""
            SELECT c.descricao,
                   COUNT(cap.id) AS amostras,
                   MIN(cap.valor) AS minimo,
                   AVG(cap.valor) AS media,
                   MAX(cap.valor) AS maximo,
                   SUM(m.limite_atencao > 0
                       AND cap.valor >= m.limite_atencao) AS acima_atencao,
                   SUM(m.limite_critico > 0
                       AND cap.valor >= m.limite_critico) AS acima_critico
            FROM especificacao_tecnica et
            JOIN componente c ON c.id = et.fk_componente
            JOIN metrica m ON m.id = et.fk_metrica
            JOIN captura cap
                 ON cap.fk_especificacao_tecnica = et.id
                AND cap.horario >= NOW() - INTERVAL %s MINUTE
            WHERE et.fk_servidor = %s
              AND et.ativo = 1
              AND c.descricao IN ({marcadores})
            GROUP BY et.id, c.descricao,
                     m.limite_atencao, m.limite_critico
            ORDER BY et.id
            """,
            (minutos, id_servidor, *descricoes),
        )
        metricas = cursor.fetchall()

        # Alertas registrados no período
        cursor.execute(
            f"""
            SELECT c.descricao,
                   a.nivel,
                   COUNT(*) AS quantidade
            FROM alerta a
            JOIN captura cap ON cap.id = a.fk_captura
            JOIN especificacao_tecnica et
                 ON et.id = cap.fk_especificacao_tecnica
            JOIN componente c ON c.id = et.fk_componente
            WHERE et.fk_servidor = %s
              AND a.data >= NOW() - INTERVAL %s MINUTE
              AND c.descricao IN ({marcadores})
            GROUP BY c.descricao, a.nivel
            ORDER BY c.descricao, a.nivel
            """,
            (id_servidor, minutos, *descricoes),
        )
        alertas = cursor.fetchall()

        # Verifica se o envio ao Slack está habilitado
        try:
            cursor.execute(
                "SELECT status FROM slack WHERE fk_servidor = %s LIMIT 1",
                (id_servidor,),
            )
            linha = cursor.fetchone()
            slack_ativo = True if linha is None else bool(linha["status"])
        except mysql.connector.Error:
            slack_ativo = True

    finally:
        if cursor is not None:
            cursor.close()
        conexao.close()

    # Dados atuais de RAM, pressão e processos
    dados_ram = coletar_dados_memoria()
    pressao = coletar_pressao_memoria(dados_ram)
    processos = coletar_processos_memoria(limite=5)

    return agora, metricas, alertas, pressao, processos, slack_ativo


def formatar_relatorio_memoria(
    id_servidor, minutos, agora, metricas, alertas, pressao, processos
):
    """Formata o relatório de memória RAM em texto."""

    linhas = [
        f"RELATORIO DE MEMORIA RAM - SERVIDOR {id_servidor}",
        f"Periodo: ultimos {minutos} minutos",
        f"Data: {agora:%d/%m/%Y %H:%M}",
        "",
        "=" * 55,
        "1. RESUMO DAS METRICAS DE RAM",
        "=" * 55,
    ]

    if not metricas:
        linhas.append("Sem capturas de memoria no periodo.")
    else:
        for m in metricas:
            amostras = int(m["amostras"] or 0)

            if not amostras:
                continue

            descricao = m["descricao"]
            minimo = float(m["minimo"])
            media = float(m["media"])
            maximo = float(m["maximo"])

            acima_atencao = int(m["acima_atencao"] or 0)
            acima_critico = int(m["acima_critico"] or 0)

            percentual_atencao = (
                100 * acima_atencao / amostras if amostras else 0
            )

            if acima_critico:
                nivel = "CRITICO"
            elif acima_atencao:
                nivel = "ATENCAO"
            else:
                nivel = "OK"

            linhas.append(
                f"\n{descricao}"
                f"\n  Amostras: {amostras}"
                f"\n  Minimo: {minimo:.2f}"
                f"\n  Media: {media:.2f}"
                f"\n  Maximo: {maximo:.2f}"
                f"\n  Acima da atencao: {percentual_atencao:.1f}%"
                f"\n  Nivel: {nivel}"
            )

    # Pressão atual da RAM
    linhas.extend([
        "",
        "=" * 55,
        "2. PRESSAO ATUAL DA RAM",
        "=" * 55,
        f"Nivel: {pressao['nivel']}",
        f"Descricao: {pressao['descricao']}",
        f"Uso de RAM: {pressao['ram_percentual']:.1f}%",
        f"RAM disponivel: {pressao['ram_disponivel_gb']:.2f} GB",
        f"RAM total: {pressao['ram_total_gb']:.2f} GB",
    ])

    if pressao["swap_percentual"] is not None:
        linhas.append(
            f"Swap utilizada: {pressao['swap_percentual']:.1f}%"
        )
    else:
        linhas.append("Swap utilizada: indisponivel")

    linhas.append(
        "Paginacao ativa: "
        + ("Sim" if pressao["paginacao_ativa"] else "Nao")
    )

    if pressao["paginacao_in_mb_s"] is not None:
        linhas.append(
            f"Leitura de paginacao: {pressao['paginacao_in_mb_s']:.2f} MB/s"
        )

    if pressao["paginacao_out_mb_s"] is not None:
        linhas.append(
            f"Gravacao de paginacao: {pressao['paginacao_out_mb_s']:.2f} MB/s"
        )

    # Aplicativos que mais consomem RAM
    linhas.extend([
        "",
        "=" * 55,
        "3. APLICATIVOS QUE MAIS CONSOMEM RAM",
        "=" * 55,
    ])

    if not processos:
        linhas.append("Nenhum processo encontrado.")
    else:
        for i, processo in enumerate(processos, start=1):
            linhas.append(
                f"{i}. {processo['nome']} (PID {processo['pid']})"
                f" - {processo['ram_mb']:.1f} MB"
                f" ({processo['percentual_total']:.2f}% da RAM total)"
            )

    # Alertas do período
    linhas.extend([
        "",
        "=" * 55,
        "4. ALERTAS DO PERIODO",
        "=" * 55,
    ])

    if not alertas:
        linhas.append("Nenhum alerta registrado no periodo.")
    else:
        por_metrica = {}

        for alerta in alertas:
            por_metrica.setdefault(alerta["descricao"], []).append(
                f"{int(alerta['quantidade'])} {alerta['nivel']}"
            )

        for nome, itens in por_metrica.items():
            linhas.append(f"{nome}: {', '.join(itens)}")

    linhas.extend([
        "",
        "=" * 55,
        "FIM DO RELATORIO",
        "=" * 55,
    ])

    return "\n".join(linhas)


def enviar_relatorio_slack(webhook_url, texto):
    """Envia o relatório ao Slack, respeitando o limite de caracteres."""

    if len(texto) > LIMITE_SLACK:
        texto = texto[:LIMITE_SLACK] + "\n... (relatorio cortado)"

    try:
        pedido = urllib.request.Request(
            webhook_url,
            data=json.dumps({"text": f"```{texto}```"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )

        urllib.request.urlopen(pedido, timeout=10).close()
        return True

    except Exception as erro:
        print(f"[ERRO] Falha ao enviar relatorio ao Slack: {erro}")
        return False


def gerar_e_enviar_relatorio_memoria(
    config_banco,
    id_servidor,
    webhook_url=None,
    minutos=5,
    enviar=True,
    forcar=False,
    pasta="relatorios",
):
    """Gera o relatório, salva em TXT e, se permitido, envia ao Slack."""

    (
        agora,
        metricas,
        alertas,
        pressao,
        processos,
        slack_ativo,
    ) = buscar_dados_relatorio_memoria(
        config_banco, id_servidor, minutos
    )

    texto = formatar_relatorio_memoria(
        id_servidor,
        minutos,
        agora,
        metricas,
        alertas,
        pressao,
        processos,
    )

    os.makedirs(pasta, exist_ok=True)

    arquivo = os.path.join(
        pasta,
        f"relatorio_memoria_servidor{id_servidor}_{agora:%Y%m%d_%H%M}.txt",
    )

    with open(arquivo, "w", encoding="utf-8") as saida:
        saida.write(texto + "\n")

    print(f"[OK] Relatorio de memoria salvo em {arquivo}")

    if not enviar:
        return texto

    if not slack_ativo and not forcar:
        print(
            "[AVISO] slack.status = 0 para este servidor; "
            "relatorio nao enviado (use forcar=True)."
        )
        return texto

    if not webhook_url:
        print("[AVISO] SLACK_WEBHOOK_URL ausente; relatorio nao enviado.")
        return texto

    if enviar_relatorio_slack(webhook_url, texto):
        print("[OK] Relatorio de memoria enviado ao Slack.")

    return texto
