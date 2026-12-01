import argparse
import json
import os
import time
import urllib.request

import psutil
import mysql.connector

METRICAS_CPU_DESCRICOES = (
    "cpu_user",
    "cpu_system",
    "cpu_iowait",
    "cpu_steal",
    "cpu_idle",
    "load_1min",
    "ctx_switches_seg",
    "agente_cpu_percent",
    "cpu_nucleo_0",
    "cpu_nucleo_1",
    "cpu_nucleo_2",
    "cpu_nucleo_3",
)

NOMES_AMIGAVEIS_CPU = {
    "cpu_user": "CPU User (%)",
    "cpu_system": "CPU System (%)",
    "cpu_iowait": "Espera I/O (%)",
    "cpu_steal": "Steal Hypervisor (%)",
    "cpu_idle": "Cap. Livre (%)",
    "load_1min": "Media Carga (1m)",
    "ctx_switches_seg": "Trocas Contexto/s",
    "agente_cpu_percent": "Overhead Agente (%)",
    "cpu_nucleo_0": "Nucleo 0 (%)",
    "cpu_nucleo_1": "Nucleo 1 (%)",
    "cpu_nucleo_2": "Nucleo 2 (%)",
    "cpu_nucleo_3": "Nucleo 3 (%)",
}

# Estado em memória para calcular taxa por segundo e overhead do próprio agente (RNF13)
_PROCESSO_ATUAL = psutil.Process(os.getpid())
_PROCESSO_ATUAL.cpu_percent(interval=None)
_ULTIMO_CTX = None
_ULTIMO_TEMPO = None


def _coletar_overhead_e_contexto():
    global _ULTIMO_CTX, _ULTIMO_TEMPO
    agora = time.monotonic()
    ctx_atual = psutil.cpu_stats().ctx_switches
    qtd_nucleos = psutil.cpu_count(logical=True) or 1

    # Normaliza o uso do processo Python pelo total de núcleos da máquina
    uso_agente = round(_PROCESSO_ATUAL.cpu_percent(interval=None) / qtd_nucleos, 2)

    if _ULTIMO_CTX is not None and _ULTIMO_TEMPO is not None and agora > _ULTIMO_TEMPO:
        taxa_ctx = round((ctx_atual - _ULTIMO_CTX) / (agora - _ULTIMO_TEMPO), 1)
    else:
        taxa_ctx = 0.0

    _ULTIMO_CTX = ctx_atual
    _ULTIMO_TEMPO = agora
    return max(0.0, taxa_ctx), max(0.0, uso_agente)


def coletar_metricas_detalhadas_cpu():
    times = psutil.cpu_times_percent(interval=1)
    nucleos = psutil.cpu_percent(percpu=True)
    taxa_ctx, uso_agente = _coletar_overhead_e_contexto()

    user = float(times.user)
    system = float(times.system)
    iowait = float(getattr(times, "iowait", 0.0))
    steal = float(getattr(times, "steal", 0.0))
    idle = float(getattr(times, "idle", max(0.0, 100.0 - (user + system + iowait + steal))))

    dados = {
        "cpu_user": user,
        "cpu_system": system,
        "cpu_iowait": iowait,
        "cpu_steal": steal,
        "cpu_idle": idle,
        "load_1min": float(os.getloadavg()[0]) if hasattr(os, "getloadavg") else 0.0,
        "ctx_switches_seg": taxa_ctx,
        "agente_cpu_percent": uso_agente,
    }

    for idx, valor_nucleo in enumerate(nucleos):
        dados[f"cpu_nucleo_{idx}"] = float(valor_nucleo)

    return dados


def gravar_metricas_cpu(config_banco, id_servidor):
    dados = coletar_metricas_detalhadas_cpu()
    conexao = mysql.connector.connect(**config_banco)
    cursor = None

    try:
        cursor = conexao.cursor(dictionary=True)
        marcadores = ", ".join(["%s"] * len(METRICAS_CPU_DESCRICOES))
        cursor.execute(
            f"""
            SELECT et.id AS especificacao_id, c.descricao
            FROM especificacao_tecnica et
            JOIN componente c ON c.id = et.fk_componente
            WHERE et.fk_servidor = %s
              AND et.ativo = 1
              AND c.descricao IN ({marcadores})
            """,
            (id_servidor, *METRICAS_CPU_DESCRICOES),
        )

        mapa_especificacoes = {
            linha["descricao"]: linha["especificacao_id"]
            for linha in cursor.fetchall()
        }

        for descricao, valor in dados.items():
            especificacao_id = mapa_especificacoes.get(descricao)
            if especificacao_id is None:
                continue

            cursor.execute(
                """
                INSERT INTO captura (valor, horario, fk_especificacao_tecnica)
                VALUES (%s, NOW(), %s)
                """,
                (valor, especificacao_id),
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


def buscar_metricas_cpu(config_banco, id_servidor, limite=15):
    conexao = mysql.connector.connect(**config_banco)
    cursor = None

    try:
        cursor = conexao.cursor(dictionary=True)
        marcadores = ", ".join(["%s"] * len(METRICAS_CPU_DESCRICOES))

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
            (id_servidor, *METRICAS_CPU_DESCRICOES, limite * len(METRICAS_CPU_DESCRICOES)),
        )

        linhas = cursor.fetchall()
        if not linhas:
            return None

        por_horario = {}
        for linha in reversed(linhas):
            hora_str = linha["horario"].strftime("%H:%M:%S")
            registro = por_horario.setdefault(
                hora_str,
                {
                    "horario": hora_str,
                    "cpu_user": 0.0,
                    "cpu_system": 0.0,
                    "cpu_iowait": 0.0,
                    "cpu_steal": 0.0,
                    "cpu_idle": None,
                    "load_1min": 0.0,
                    "ctx_switches_seg": None,
                    "agente_cpu_percent": None,
                    "nucleos_map": {},
                },
            )
            desc = linha["descricao"]
            val = float(linha["valor"])

            if desc.startswith("cpu_nucleo_"):
                idx = int(desc.split("_")[-1])
                registro["nucleos_map"][idx] = val
            else:
                registro[desc] = val

        # Valores ao vivo como fallback caso ctx_switches_seg / agente_cpu_percent não estejam no banco
        taxa_ctx_live, uso_agente_live = _coletar_overhead_e_contexto()

        historico = []
        for _, item in por_horario.items():
            nucleos_ordenados = [
                item["nucleos_map"][k] for k in sorted(item["nucleos_map"].keys())
            ]
            soma_uso = item["cpu_user"] + item["cpu_system"] + item["cpu_iowait"] + item["cpu_steal"]
            idle_calculado = (
                item["cpu_idle"]
                if item["cpu_idle"] is not None
                else round(max(0.0, 100.0 - soma_uso), 1)
            )

            historico.append({
                "horario": item["horario"],
                "cpu_user": item["cpu_user"],
                "cpu_system": item["cpu_system"],
                "cpu_iowait": item["cpu_iowait"],
                "cpu_steal": item["cpu_steal"],
                "cpu_idle": idle_calculado,
                "load_1min": item["load_1min"],
                "ctx_switches_seg": item["ctx_switches_seg"] if item["ctx_switches_seg"] is not None else taxa_ctx_live,
                "agente_cpu_percent": item["agente_cpu_percent"] if item["agente_cpu_percent"] is not None else uso_agente_live,
                "cpu_por_nucleo": nucleos_ordenados,
            })

        return historico[-limite:]
    finally:
        if cursor is not None:
            cursor.close()
        conexao.close()


# ---------------------------------------------------------------------------
# Relatório das métricas de CPU com envio ao Slack
# ---------------------------------------------------------------------------
LIMITE_SLACK = 3500


def _filtro_cpu():
    """Métricas detalhadas (por descrição) + o CPU % (tipo CPU, sem descrição detalhada)."""
    marcadores = ", ".join(["%s"] * len(METRICAS_CPU_DESCRICOES))
    sql = (
        f"(c.descricao IN ({marcadores}) "
        f"OR (tc.nome = 'CPU' AND c.descricao NOT IN ({marcadores})))"
    )
    return sql, METRICAS_CPU_DESCRICOES * 2


def buscar_dados_relatorio_cpu(config_banco, id_servidor, minutos=5):
    filtro, parametros_filtro = _filtro_cpu()
    conexao = mysql.connector.connect(**config_banco)
    cursor = None

    try:
        cursor = conexao.cursor(dictionary=True)
        cursor.execute("SELECT NOW() AS agora")
        agora = cursor.fetchone()["agora"]

        cursor.execute(
            f"""
            SELECT c.descricao, tc.nome AS tipo,
                   COUNT(cap.id) AS amostras,
                   MIN(cap.valor) AS minimo,
                   AVG(cap.valor) AS media,
                   MAX(cap.valor) AS maximo,
                   SUM(m.limite_atencao > 0 AND cap.valor >= m.limite_atencao) AS acima_atencao,
                   SUM(m.limite_critico > 0 AND cap.valor >= m.limite_critico) AS acima_critico
            FROM especificacao_tecnica et
            JOIN componente c ON c.id = et.fk_componente
            JOIN tipo_componente tc ON tc.id = c.fk_tipo_componente
            JOIN metrica m ON m.id = et.fk_metrica
            JOIN captura cap ON cap.fk_especificacao_tecnica = et.id
                 AND cap.horario >= NOW() - INTERVAL %s MINUTE
            WHERE et.fk_servidor = %s
              AND et.ativo = 1
              AND {filtro}
            GROUP BY et.id, c.descricao, tc.nome, m.limite_atencao, m.limite_critico
            ORDER BY et.id
            """,
            (minutos, id_servidor, *parametros_filtro),
        )
        metricas = cursor.fetchall()

        cursor.execute(
            f"""
            SELECT c.descricao, tc.nome AS tipo, a.nivel, COUNT(*) AS quantidade
            FROM alerta a
            JOIN captura cap ON cap.id = a.fk_captura
            JOIN especificacao_tecnica et ON et.id = cap.fk_especificacao_tecnica
            JOIN componente c ON c.id = et.fk_componente
            JOIN tipo_componente tc ON tc.id = c.fk_tipo_componente
            WHERE et.fk_servidor = %s
              AND a.data >= NOW() - INTERVAL %s MINUTE
              AND {filtro}
            GROUP BY c.descricao, tc.nome, a.nivel
            ORDER BY c.descricao, a.nivel
            """,
            (id_servidor, minutos, *parametros_filtro),
        )
        alertas = cursor.fetchall()

        try:
            cursor.execute(
                "SELECT status FROM slack WHERE fk_servidor = %s LIMIT 1", (id_servidor,)
            )
            linha = cursor.fetchone()
            slack_ativo = True if linha is None else bool(linha["status"])
        except mysql.connector.Error:
            slack_ativo = True

        return agora, metricas, alertas, slack_ativo
    finally:
        if cursor is not None:
            cursor.close()
        conexao.close()


def formatar_relatorio_cpu(id_servidor, minutos, agora, metricas, alertas):
    linhas = [
        f"Relatorio de CPU - Servidor {id_servidor} - Ultimos {minutos} min ({agora:%d/%m/%Y %H:%M})",
        "",
    ]

    def nome_da_metrica(descricao):
        return NOMES_AMIGAVEIS_CPU.get(descricao, "CPU Total (%)")

    def formatar_valor(descricao, valor):
        val = float(valor)
        if descricao == "ctx_switches_seg":
            return f"{val:>8.0f}"
        if descricao == "agente_cpu_percent":
            return f"{val:>8.2f}"
        return f"{val:>8.1f}"

    if not metricas:
        linhas.append("Sem capturas no periodo.")
    else:
        linhas.append(
            f"{'Metrica':<21}{'Amost.':>7}{'Min':>8}{'Media':>8}{'Max':>8}{'%>Aten.':>9}  Nivel"
        )
        for m in metricas:
            desc = m["descricao"]
            amostras = int(m["amostras"])
            acima_atencao = int(m["acima_atencao"] or 0)
            acima_critico = int(m["acima_critico"] or 0)
            pct = 100.0 * acima_atencao / amostras if amostras else 0.0
            if acima_critico:
                nivel = "CRITICO"
            elif acima_atencao:
                nivel = "ATENCAO"
            else:
                nivel = "ok"

            linhas.append(
                f"{nome_da_metrica(desc):<21}{amostras:>7}"
                f"{formatar_valor(desc, m['minimo'])}"
                f"{formatar_valor(desc, m['media'])}"
                f"{formatar_valor(desc, m['maximo'])}"
                f"{pct:>8.1f}%  {nivel}"
            )

    linhas.append("")
    if not alertas:
        linhas.append("Alertas no periodo: nenhum.")
    else:
        linhas.append("Alertas no periodo:")
        por_metrica = {}
        for a in alertas:
            por_metrica.setdefault(nome_da_metrica(a["descricao"]), []).append(
                f"{int(a['quantidade'])} {a['nivel']}"
            )
        for nome, itens in por_metrica.items():
            linhas.append(f"  - {nome}: {', '.join(itens)}")

    return "\n".join(linhas)


def enviar_relatorio_slack(webhook_url, texto):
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


def gerar_e_enviar_relatorio_cpu(
    config_banco, id_servidor, webhook_url=None, minutos=5,
    enviar=True, forcar=False, pasta="relatorios",
):
    agora, metricas, alertas, slack_ativo = buscar_dados_relatorio_cpu(
        config_banco, id_servidor, minutos
    )
    texto = formatar_relatorio_cpu(id_servidor, minutos, agora, metricas, alertas)

    os.makedirs(pasta, exist_ok=True)
    arquivo = os.path.join(
        pasta, f"relatorio_cpu_servidor{id_servidor}_{agora:%Y%m%d_%H%M}.txt"
    )
    with open(arquivo, "w", encoding="utf-8") as saida:
        saida.write(texto + "\n")
    print(f"[OK] Relatorio salvo em {arquivo}")

    if not enviar:
        return texto
    if not slack_ativo and not forcar:
        print("[AVISO] slack.status = 0 para este servidor; relatorio nao enviado (use --forcar).")
        return texto
    if not webhook_url:
        print("[AVISO] SLACK_WEBHOOK_URL ausente; relatorio nao enviado.")
        return texto
    if enviar_relatorio_slack(webhook_url, texto):
        print("[OK] Relatorio enviado ao Slack.")
    return texto


def _carregar_env(caminho):
    variaveis = {}
    with open(caminho, encoding="utf-8") as arquivo:
        for linha in arquivo:
            linha = linha.strip()
            if not linha or linha.startswith("#") or "=" not in linha:
                continue
            chave, valor = linha.split("=", 1)
            variaveis[chave.strip()] = valor.strip().strip("\"'")
    return variaveis


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Relatorio das metricas de CPU")
    parser.add_argument("--relatorio", action="store_true", help="gera o relatorio de CPU")
    parser.add_argument("--minutos", type=int, default=5, help="periodo em minutos (padrao 5 min)")
    parser.add_argument("--nao-enviar", action="store_true", help="nao envia ao Slack")
    parser.add_argument("--forcar", action="store_true", help="envia mesmo com slack.status = 0")
    parser.add_argument("--pasta", default="relatorios", help="pasta do .txt")
    args = parser.parse_args()

    if not args.relatorio:
        parser.print_help()
        raise SystemExit(0)

    pasta_atual = os.path.dirname(os.path.abspath(__file__))
    caminho_env = os.environ.get("ENV_PATH") or next(
        (
            c for c in (
                os.path.join(pasta_atual, ".env.dev"),
                os.path.abspath(os.path.join(pasta_atual, "..", "..", ".env.dev")),
            )
            if os.path.exists(c)
        ),
        os.path.join(pasta_atual, ".env.dev"),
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
    gerar_e_enviar_relatorio_cpu(
        config_banco,
        int(env["ID_SERVIDOR"]),
        env.get("SLACK_WEBHOOK_URL"),
        minutos=args.minutos,
        enviar=not args.nao_enviar,
        forcar=args.forcar,
        pasta=args.pasta,
    )