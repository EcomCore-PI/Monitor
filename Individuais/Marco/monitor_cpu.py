"""Coleta, grava e consulta o histórico detalhado de CPU e gera relatórios."""

import json
import os
import time
import urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path
from threading import Lock

import mysql.connector
import psutil

FUSO_BRASILIA = timezone(timedelta(hours=-3))
LIMITE_SLACK = 3500

# (descricao no banco, nome em tipo_componente, unidade, limite_atencao, limite_critico)
METRICAS_CPU = {
    "cpu_user": ("cpu_user", "CPU User", "%", 70, 90),
    "cpu_system": ("cpu_system", "CPU System", "%", 50, 75),
    "cpu_iowait": ("cpu_iowait", "cpu_iowait", "%", 15, 30),
    "cpu_steal": ("cpu_steal", "cpu_steal", "%", 10, 20),
    "cpu_idle": ("cpu_idle", "CPU Idle", "%", 0, 0),
    "load_1min": ("load_1min", "load_1min", "", 2.0, 4.0),
    "agente_cpu_percent": ("agente_cpu_percent", "agente_cpu_percent", "%", 5.0, 10.0),
    "ctx_switches_seg": ("ctx_switches_seg", "ctx_switches_seg", "/s", 50000, 100000),
}

_LOCK_CPU = Lock()
_ULTIMO_CTX = None
_PROCESSO_ATUAL = psutil.Process(os.getpid())
_PROCESSO_ATUAL.cpu_percent(interval=None)
psutil.cpu_times_percent(interval=None)
psutil.cpu_percent(interval=None, percpu=True)


def _obter_load_1min():
    try:
        return round(float(os.getloadavg()[0]), 2)
    except (AttributeError, OSError):
        return 0.0


def _calcular_ctx_switches_seg():
    global _ULTIMO_CTX
    agora = time.monotonic()
    try:
        ctx_atual = int(psutil.cpu_stats().ctx_switches)
    except Exception:
        return 0.0

    with _LOCK_CPU:
        anterior = _ULTIMO_CTX
        _ULTIMO_CTX = (ctx_atual, agora)
        if anterior is None or agora <= anterior[1]:
            return 0.0
        delta_ctx = max(0, ctx_atual - anterior[0])
        return round(delta_ctx / (agora - anterior[1]), 1)


def coletar_dados_cpu():
    """Coleta métricas detalhadas de CPU da instância atual."""
    tempos = psutil.cpu_times_percent(interval=None)
    por_nucleo = [round(float(v), 1) for v in psutil.cpu_percent(interval=None, percpu=True)]

    cpu_user = round(float(getattr(tempos, "user", 0.0)), 1)
    cpu_system = round(float(getattr(tempos, "system", 0.0)), 1)
    cpu_iowait = round(float(getattr(tempos, "iowait", 0.0)), 1)
    cpu_steal = round(float(getattr(tempos, "steal", 0.0)), 1)
    cpu_idle = round(float(getattr(tempos, "idle", max(0.0, 100.0 - (cpu_user + cpu_system + cpu_iowait + cpu_steal)))), 1)
    cpu_total = round(min(100.0, max(0.0, 100.0 - cpu_idle)), 1)

    nucleos_qtd = max(1, psutil.cpu_count(logical=True) or 1)
    try:
        agente_cpu = round(float(_PROCESSO_ATUAL.cpu_percent(interval=None)) / nucleos_qtd, 2)
    except Exception:
        agente_cpu = 0.0

    return {
        "cpu_user": cpu_user,
        "cpu_system": cpu_system,
        "cpu_iowait": cpu_iowait,
        "cpu_steal": cpu_steal,
        "cpu_idle": cpu_idle,
        "cpu_total": cpu_total,
        "load_1min": _obter_load_1min(),
        "ctx_switches_seg": _calcular_ctx_switches_seg(),
        "agente_cpu_percent": agente_cpu,
        "cpu_por_nucleo": por_nucleo,
    }


def preparar_especificacoes_cpu(config_banco, id_servidor):
    """Garante que tipos, componentes, métricas e especificações de CPU existam no banco."""
    conexao = mysql.connector.connect(**config_banco)
    cursor = None
    try:
        cursor = conexao.cursor(dictionary=True)
        cursor.execute("SELECT id FROM servidor WHERE id = %s", (id_servidor,))
        if cursor.fetchone() is None:
            raise ValueError(f"ID_SERVIDOR={id_servidor} não existe na tabela servidor.")

        for descricao, tipo_nome, unidade, lim_atencao, lim_critico in METRICAS_CPU.values():
            cursor.execute("SELECT id FROM tipo_componente WHERE nome = %s LIMIT 1", (tipo_nome,))
            tipo_row = cursor.fetchone()
            if tipo_row is None:
                cursor.execute(
                    "INSERT INTO tipo_componente (nome, unidade_medida) VALUES (%s, %s)",
                    (tipo_nome, unidade),
                )
                tipo_id = cursor.lastrowid
            else:
                tipo_id = tipo_row["id"]

            cursor.execute(
                "SELECT id FROM componente WHERE fk_tipo_componente = %s AND descricao = %s LIMIT 1",
                (tipo_id, descricao),
            )
            comp_row = cursor.fetchone()
            if comp_row is None:
                cursor.execute(
                    "INSERT INTO componente (descricao, fk_tipo_componente) VALUES (%s, %s)",
                    (descricao, tipo_id),
                )
                comp_id = cursor.lastrowid
            else:
                comp_id = comp_row["id"]

            cursor.execute(
                """
                SELECT id FROM especificacao_tecnica
                WHERE fk_servidor = %s AND fk_componente = %s AND ativo = 1
                LIMIT 1
                """,
                (id_servidor, comp_id),
            )
            if cursor.fetchone() is None:
                cursor.execute(
                    "INSERT INTO metrica (limite_atencao, limite_critico) VALUES (%s, %s)",
                    (lim_atencao, lim_critico),
                )
                metrica_id = cursor.lastrowid
                cursor.execute(
                    """
                    INSERT INTO especificacao_tecnica
                        (fk_servidor, fk_componente, fk_metrica, ativo)
                    VALUES (%s, %s, %s, 1)
                    """,
                    (id_servidor, comp_id, metrica_id),
                )

        conexao.commit()
    except Exception:
        conexao.rollback()
        raise
    finally:
        if cursor is not None:
            cursor.close()
        conexao.close()


def gravar_metricas_cpu(config_banco, id_servidor):
    """Coleta e persiste as métricas detalhadas de CPU na tabela captura."""
    preparar_especificacoes_cpu(config_banco, id_servidor)
    dados = coletar_dados_cpu()
    descricoes = tuple(item[0] for item in METRICAS_CPU.values())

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
            WHERE et.fk_servidor = %s
              AND et.ativo = 1
              AND c.descricao IN ({marcadores})
            """,
            (id_servidor, *descricoes),
        )
        especificacoes = {row["descricao"]: row["especificacao_id"] for row in cursor.fetchall()}

        for chave, (descricao, _, _, _, _) in METRICAS_CPU.items():
            especificacao_id = especificacoes.get(descricao)
            if especificacao_id is not None and chave in dados:
                cursor.execute(
                    "INSERT INTO captura (valor, horario, fk_especificacao_tecnica) VALUES (%s, NOW(), %s)",
                    (dados[chave], especificacao_id),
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


def buscar_metricas_cpu(config_banco, id_servidor, limite=30):
    """Consulta o histórico recente de CPU para alimentar os gráficos e KPIs."""
    descricoes = tuple(item[0] for item in METRICAS_CPU.values())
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
            WHERE et.fk_servidor = %s
              AND et.ativo = 1
              AND c.descricao IN ({marcadores})
            ORDER BY cap.horario DESC, cap.id DESC
            LIMIT %s
            """,
            (id_servidor, *descricoes, limite * len(descricoes)),
        )

        por_horario = {}
        for row in reversed(cursor.fetchall()):
            horario_dt = row["horario"].replace(tzinfo=timezone.utc).astimezone(FUSO_BRASILIA)
            hora = horario_dt.strftime("%H:%M:%S")
            registro = por_horario.setdefault(hora, {"horario": hora})
            chave = next(
                (key for key, item in METRICAS_CPU.items() if item[0] == row["descricao"]),
                None,
            )
            if chave:
                registro[chave] = float(row["valor"])

        historico = list(por_horario.values())[-limite:]
        nucleos_atuais = [round(float(v), 1) for v in psutil.cpu_percent(interval=None, percpu=True)]

        for item in historico:
            soma = (
                item.get("cpu_user", 0.0)
                + item.get("cpu_system", 0.0)
                + item.get("cpu_iowait", 0.0)
                + item.get("cpu_steal", 0.0)
            )
            item.setdefault("cpu_total", round(min(100.0, soma), 1))
            item.setdefault("cpu_idle", round(max(0.0, 100.0 - item["cpu_total"]), 1))

        if historico:
            historico[-1]["cpu_por_nucleo"] = nucleos_atuais

        return historico
    finally:
        if cursor is not None:
            cursor.close()
        conexao.close()


def gerar_e_enviar_relatorio_cpu(
    config_banco,
    id_servidor,
    webhook_url=None,
    minutos=5,
    enviar=True,
    forcar=False,
):
    """Gera relatório consolidado de CPU, salva em TXT e envia ao Slack se habilitado."""
    descricoes = tuple(item[0] for item in METRICAS_CPU.values())
    marcadores = ", ".join(["%s"] * len(descricoes))

    conexao = mysql.connector.connect(**config_banco)
    cursor = None
    try:
        cursor = conexao.cursor(dictionary=True)
        cursor.execute("SELECT NOW() AS agora")
        agora = cursor.fetchone()["agora"]

        cursor.execute(
            f"""
            SELECT c.descricao,
                   COUNT(cap.id) AS amostras,
                   MIN(cap.valor) AS minimo,
                   AVG(cap.valor) AS media,
                   MAX(cap.valor) AS maximo
            FROM especificacao_tecnica et
            JOIN componente c ON c.id = et.fk_componente
            JOIN captura cap
                 ON cap.fk_especificacao_tecnica = et.id
                AND cap.horario >= NOW() - INTERVAL %s MINUTE
            WHERE et.fk_servidor = %s
              AND et.ativo = 1
              AND c.descricao IN ({marcadores})
            GROUP BY c.descricao
            ORDER BY c.descricao
            """,
            (minutos, id_servidor, *descricoes),
        )
        metricas = cursor.fetchall()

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

    linhas = [
        f"RELATORIO DE CPU - SERVIDOR {id_servidor}",
        f"Periodo: ultimos {minutos} minutos",
        f"Data: {agora:%d/%m/%Y %H:%M}",
        "",
        "RESUMO DAS METRICAS DE CPU",
    ]

    if not metricas:
        linhas.append("Sem capturas de CPU no periodo.")
    else:
        for m in metricas:
            if not m["amostras"]:
                continue
            linhas.append(
                f"- {m['descricao']}: min={float(m['minimo']):.2f} | "
                f"media={float(m['media']):.2f} | max={float(m['maximo']):.2f} "
                f"({int(m['amostras'])} amostras)"
            )

    texto = "\n".join(linhas)
    pasta = Path(__file__).resolve().parents[2] / "relatorios"
    pasta.mkdir(parents=True, exist_ok=True)
    arquivo = pasta / f"relatorio_cpu_servidor{id_servidor}_{agora:%Y%m%d_%H%M}.txt"
    arquivo.write_text(texto + "\n", encoding="utf-8")
    print(f"[OK] Relatorio de CPU salvo em {arquivo}")

    if enviar and (slack_ativo or forcar) and webhook_url:
        payload = texto[:LIMITE_SLACK] + ("\n... (relatorio cortado)" if len(texto) > LIMITE_SLACK else "")
        try:
            pedido = urllib.request.Request(
                webhook_url,
                data=json.dumps({"text": f"```{payload}```"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            urllib.request.urlopen(pedido, timeout=10).close()
            print("[OK] Relatorio de CPU enviado ao Slack.")
        except Exception as erro:
            print(f"[ERRO] Falha ao enviar relatorio de CPU ao Slack: {erro}")

    return texto