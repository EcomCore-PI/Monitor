import argparse
import json
import os
import urllib.request

import psutil
import mysql.connector

METRICAS_CPU_DESCRICOES = (
    "cpu_user",
    "cpu_system",
    "cpu_iowait",
    "cpu_steal",
    "load_1min",
    "cpu_nucleo_0",
    "cpu_nucleo_1",
    "cpu_nucleo_2",
    "cpu_nucleo_3",
)


def coletar_metricas_detalhadas_cpu():
    times = psutil.cpu_times_percent(interval=1)
    nucleos = psutil.cpu_percent(percpu=True)

    dados = {
        "cpu_user": float(times.user),
        "cpu_system": float(times.system),
        "cpu_iowait": float(getattr(times, "iowait", 0.0)),
        "cpu_steal": float(getattr(times, "steal", 0.0)),
        "load_1min": float(os.getloadavg()[0]) if hasattr(os, "getloadavg") else 0.0,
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
        cursor.execute(
            """
            SELECT et.id AS especificacao_id, c.descricao
            FROM especificacao_tecnica et
            JOIN componente c ON c.id = et.fk_componente
            WHERE et.fk_servidor = %s
              AND et.ativo = 1
              AND c.descricao IN (%s, %s, %s, %s, %s, %s, %s, %s, %s)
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

        # Busca as últimas leituras de cada métrica detalhada de CPU
        cursor.execute(
            """
            SELECT c.descricao, cap.valor, cap.horario
            FROM captura cap
            JOIN especificacao_tecnica et ON et.id = cap.fk_especificacao_tecnica
            JOIN componente c ON c.id = et.fk_componente
            WHERE et.fk_servidor = %s
              AND et.ativo = 1
              AND c.descricao IN (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ORDER BY cap.horario DESC, cap.id DESC
            LIMIT %s
            """,
            (id_servidor, *METRICAS_CPU_DESCRICOES, limite * len(METRICAS_CPU_DESCRICOES)),
        )

        linhas = cursor.fetchall()
        if not linhas:
            return None

        # Agrupa as leituras por horário (HH:MM:SS) para montar o histórico do gráfico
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
                    "load_1min": 0.0,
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

        historico = []
        for hora_str, item in por_horario.items():
            nucleos_ordenados = [
                item["nucleos_map"][k] for k in sorted(item["nucleos_map"].keys())
            ]
            historico.append({
                "horario": item["horario"],
                "cpu_user": item["cpu_user"],
                "cpu_system": item["cpu_system"],
                "cpu_iowait": item["cpu_iowait"],
                "cpu_steal": item["cpu_steal"],
                "load_1min": item["load_1min"],
                "cpu_por_nucleo": nucleos_ordenados,
            })

        return historico[-limite:]
    finally:
        if cursor is not None:
            cursor.close()
        conexao.close()


# ---------------------------------------------------------------------------
# Relatório das métricas de CPU com envio ao Slack
#
# Usa a mesma regra de identificação do código acima (componente.descricao) e os
# limites da tabela metrica, e respeita o interruptor da tabela slack.
# ---------------------------------------------------------------------------
LIMITE_SLACK = 3500  # caracteres; acima disso a mensagem fica ilegível no canal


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

        # Mesma regra do servidor.py: sem linha na tabela slack, envia.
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
        f"Relatorio de CPU - servidor {id_servidor} - ultimos {minutos} min ({agora:%d/%m/%Y %H:%M})",
        "",
    ]

    def nome_da_metrica(descricao):
        return descricao if descricao in METRICAS_CPU_DESCRICOES else "CPU (%)"

    if not metricas:
        linhas.append("Sem capturas no periodo.")
    else:
        linhas.append(
            f"{'Metrica':<14}{'Amost.':>7}{'Min':>8}{'Media':>8}{'Max':>8}{'%>Aten.':>9}  Nivel"
        )
        for m in metricas:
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
                f"{nome_da_metrica(m['descricao']):<14}{amostras:>7}"
                f"{float(m['minimo']):>8.1f}{float(m['media']):>8.1f}"
                f"{float(m['maximo']):>8.1f}{pct:>8.1f}%  {nivel}"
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
            linhas.append(f"  {nome}: {', '.join(itens)}")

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
    """Monta o relatório, salva em .txt e (se permitido) envia ao Slack. Devolve o texto."""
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
    # Uso (a partir da raiz do projeto):
    #   python Individuais/Marco/monitor_cpu.py --relatorio
    #   python Individuais/Marco/monitor_cpu.py --relatorio --horas 6 --nao-enviar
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