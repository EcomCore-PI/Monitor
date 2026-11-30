"""Coleta, grava e consulta o histórico detalhado de memória RAM."""

import psutil
import mysql.connector
from datetime import datetime
from threading import Lock
from time import monotonic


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
