import argparse
import json
import os
import urllib.request

import mysql.connector

METRICAS_REDE = (
    ("rede_download_mbps", "Rede Download", "Mbps"),
    ("rede_upload_mbps", "Rede Upload", "Mbps"),
    ("rede_latencia_ms", "Rede Latencia", "ms"),
    ("rede_perda_pacotes", "Rede Perda de Pacotes", "%"),
    ("rede_erros_entrada", "Rede Erros de Entrada", "pacotes"),
    ("rede_erros_saida", "Rede Erros de Saida", "pacotes"),
    ("rede_descartes_entrada", "Rede Descartes de Entrada", "pacotes"),
    ("rede_colisoes", "Rede Colisoes", "eventos"),
    ("rede_disponibilidade", "Rede Disponibilidade", "%"),
)

METRICAS_REDE_DESCRICOES = tuple(descricao for descricao, _, _ in METRICAS_REDE)

# descricao no banco -> campo devolvido para a página
CAMPOS_REDE = {
    "rede_download_mbps": "download_mbps",
    "rede_upload_mbps": "upload_mbps",
    "rede_latencia_ms": "latencia_ms",
    "rede_perda_pacotes": "perda_pacotes",
    "rede_erros_entrada": "erros_entrada",
    "rede_erros_saida": "erros_saida",
    "rede_descartes_entrada": "descartes_entrada",
    "rede_colisoes": "colisoes",
    "rede_disponibilidade": "disponibilidade",
}


def preparar_especificacoes_rede(config_banco, id_servidor):
    """Cria (se faltarem) tipo, componente, métrica e especificação das métricas de rede."""
    conexao = mysql.connector.connect(**config_banco)
    cursor = None

    try:
        cursor = conexao.cursor(dictionary=True)

        cursor.execute("SELECT id FROM servidor WHERE id = %s", (id_servidor,))
        if cursor.fetchone() is None:
            raise ValueError(f"ID_SERVIDOR={id_servidor} não existe na tabela servidor.")
        for descricao, tipo, unidade in METRICAS_REDE:
            cursor.execute(
                "SELECT id FROM tipo_componente WHERE nome = %s LIMIT 1",
                (tipo,),
            )
            tipo_linha = cursor.fetchone()
            if tipo_linha is None:
                cursor.execute(
                    "INSERT INTO tipo_componente (nome, unidade_medida) VALUES (%s, %s)",
                    (tipo, unidade),
                )
                tipo_id = cursor.lastrowid
            else:
                tipo_id = tipo_linha["id"]

            cursor.execute(
                "SELECT id FROM componente WHERE fk_tipo_componente = %s AND descricao = %s LIMIT 1",
                (tipo_id, descricao),
            )
            componente_linha = cursor.fetchone()
            if componente_linha is None:
                cursor.execute(
                    "INSERT INTO componente (descricao, fk_tipo_componente) VALUES (%s, %s)",
                    (descricao, tipo_id),
                )
                componente_id = cursor.lastrowid
            else:
                componente_id = componente_linha["id"]

            cursor.execute(
                """
                SELECT id FROM especificacao_tecnica
                WHERE fk_servidor = %s AND fk_componente = %s AND ativo = 1
                LIMIT 1
                """,
                (id_servidor, componente_id),
            )
            if cursor.fetchone() is None:
                cursor.execute(
                    "INSERT INTO metrica (limite_atencao, limite_critico) VALUES (0, 0)"
                )
                metrica_id = cursor.lastrowid
                cursor.execute(
                    """
                    INSERT INTO especificacao_tecnica
                        (fk_servidor, fk_componente, fk_metrica, ativo)
                    VALUES (%s, %s, %s, 1)
                    """,
                    (id_servidor, componente_id, metrica_id),
                )

        conexao.commit()
        print(f"[OK] Especificações de rede prontas para o servidor {id_servidor}.")
    except Exception:
        conexao.rollback()
        raise
    finally:
        if cursor is not None:
            cursor.close()
        conexao.close()


def buscar_metricas_rede(config_banco, id_servidor, limite=60):
    """Histórico das últimas coletas de rede do servidor, no mesmo formato de buscar_metricas_cpu."""
    conexao = mysql.connector.connect(**config_banco)
    cursor = None

    try:
        cursor = conexao.cursor(dictionary=True)

        marcadores = ", ".join(["%s"] * len(METRICAS_REDE_DESCRICOES))
        cursor.execute(
            f"""
            SELECT c.descricao, cap.valor, cap.horario,
                   TIMESTAMPDIFF(SECOND, cap.horario, NOW()) AS idade_segundos
            FROM captura cap
            JOIN especificacao_tecnica et ON et.id = cap.fk_especificacao_tecnica
            JOIN componente c ON c.id = et.fk_componente
            WHERE et.fk_servidor = %s
              AND et.ativo = 1
              AND c.descricao IN ({marcadores})
            ORDER BY cap.horario DESC, cap.id DESC
            LIMIT %s
            """,
            (id_servidor, *METRICAS_REDE_DESCRICOES, limite * len(METRICAS_REDE_DESCRICOES)),
        )

        linhas = cursor.fetchall()
        if not linhas:
            return None

        # Agrupa as leituras por horário (HH:MM:SS): cada coleta grava as métricas no mesmo instante
        por_horario = {}
        for linha in reversed(linhas):
            hora_str = linha["horario"].strftime("%H:%M:%S")
            registro = por_horario.setdefault(
                hora_str,
                {
                    "id_servidor": id_servidor,
                    "horario": hora_str,
                    **{campo: None for campo in CAMPOS_REDE.values()},
                },
            )
            campo = CAMPOS_REDE.get(linha["descricao"])
            if campo is not None:
                registro[campo] = float(linha["valor"])
            registro["idade_segundos"] = int(linha["idade_segundos"])

        return list(por_horario.values())[-limite:]
    finally:
        if cursor is not None:
            cursor.close()
        conexao.close()


def gravar_metricas_rede(config_banco, id_servidor, dados):
    """Grava no banco a coleta de rede produzida pelo NetworkMonitor.java."""
    conexao = mysql.connector.connect(**config_banco)
    cursor = None
    alertas_novos = []
    try:
        cursor = conexao.cursor(dictionary=True)
        cursor.execute("SELECT id FROM servidor WHERE id = %s", (id_servidor,))
        if cursor.fetchone() is None:
            raise ValueError(f"ID_SERVIDOR={id_servidor} não existe na tabela servidor.")
        cursor.execute("SET @horario_coleta_rede = NOW()")

        valores = {
            "rede_download_mbps": dados.get("download_mbps"),
            "rede_upload_mbps": dados.get("upload_mbps"),
            "rede_latencia_ms": dados.get("latencia_ms"),
            "rede_perda_pacotes": dados.get("perda_pacotes"),
            "rede_erros_entrada": dados.get("erros_entrada"),
            "rede_erros_saida": dados.get("erros_saida"),
            "rede_descartes_entrada": dados.get("descartes_entrada"),
            "rede_colisoes": dados.get("colisoes"),
            "rede_disponibilidade": dados.get("disponibilidade"),
        }
        for descricao_chave, valor in valores.items():
            if valor is None:
                continue
            cursor.execute(
                """
                SELECT et.id, m.limite_atencao, m.limite_critico
                FROM especificacao_tecnica et
                JOIN componente c ON c.id = et.fk_componente
                JOIN metrica m ON m.id = et.fk_metrica
                WHERE et.fk_servidor = %s AND et.ativo = 1 AND c.descricao = %s
                LIMIT 1
                """,
                (id_servidor, descricao_chave),
            )
            especificacao = cursor.fetchone()
            if especificacao is None:
                continue
            cursor.execute(
                "SELECT valor FROM captura WHERE fk_especificacao_tecnica = %s ORDER BY horario DESC, id DESC LIMIT 1",
                (especificacao["id"],),
            )
            leitura_anterior = cursor.fetchone()
            limite_atencao = float(especificacao["limite_atencao"] or 0)
            limite_critico = float(especificacao["limite_critico"] or 0)

            def nivel(valor_atual):
                if limite_critico > 0 and valor_atual >= limite_critico:
                    return "CRITICO"
                if limite_atencao > 0 and valor_atual >= limite_atencao:
                    return "ATENCAO"
                return None

            nivel_anterior = nivel(float(leitura_anterior["valor"])) if leitura_anterior else None
            cursor.execute(
                "INSERT INTO captura (valor, horario, fk_especificacao_tecnica) VALUES (%s, @horario_coleta_rede, %s)",
                (float(valor), especificacao["id"]),
            )
            nivel_atual = nivel(float(valor))

            if nivel_atual is not None and nivel_atual != nivel_anterior:
                cursor.execute(
                    "INSERT INTO alerta (fk_captura, nivel, data) VALUES (%s, %s, @horario_coleta_rede)",
                    (cursor.lastrowid, nivel_atual),
                )

                alertas_novos.append({
                    "tipo": descricao_chave,
                    "nivel": nivel_atual,
                    "valor": float(valor),
                    "unidade": next(
                        unidade for descricao, _, unidade in METRICAS_REDE
                        if descricao == descricao_chave
                    ),
                    "limite": (
                        limite_critico if nivel_atual == "CRITICO"
                        else limite_atencao
                    ),
                })

        conexao.commit()
        return alertas_novos

    except Exception:
        conexao.rollback()
        raise
    finally:
        if cursor is not None:
            cursor.close()
        conexao.close()


LIMITE_SLACK = 3500


def buscar_dados_relatorio_rede(config_banco, id_servidor, minutos=5):
    marcadores = ", ".join(["%s"] * len(METRICAS_REDE_DESCRICOES))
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
              AND c.descricao IN ({marcadores})
            GROUP BY et.id, c.descricao, tc.nome, m.limite_atencao, m.limite_critico
            ORDER BY et.id
            """,
            (minutos, id_servidor, *METRICAS_REDE_DESCRICOES),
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
              AND c.descricao IN ({marcadores})
            GROUP BY c.descricao, tc.nome, a.nivel
            ORDER BY c.descricao, a.nivel
            """,
            (id_servidor, minutos, *METRICAS_REDE_DESCRICOES),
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


def formatar_relatorio_rede(id_servidor, minutos, agora, metricas, alertas):
    nomes = {
        descricao: f"{tipo} ({unidade})"
        for descricao, tipo, unidade in METRICAS_REDE
    }
    unidades = {descricao: unidade for descricao, _, unidade in METRICAS_REDE}
    linhas = [
        f"Relatorio de Rede - servidor {id_servidor} - ultimos {minutos} min ({agora:%d/%m/%Y %H:%M})",
        "",
    ]

    if not metricas:
        linhas.append("Sem capturas no periodo.")
    else:
        linhas.append(
            f"{'Metrica':<38}{'Amost.':>7}{'Min':>10}{'Media':>10}"
            f"{'Max':>10}{'%>Aten.':>9}  Nivel"
        )
        for metrica in metricas:
            amostras = int(metrica["amostras"])
            acima_atencao = int(metrica["acima_atencao"] or 0)
            acima_critico = int(metrica["acima_critico"] or 0)
            percentual = 100.0 * acima_atencao / amostras if amostras else 0.0
            nivel = "CRITICO" if acima_critico else "ATENCAO" if acima_atencao else "ok"
            casas_decimais = (
                0 if unidades.get(metrica["descricao"]) in ("pacotes", "eventos") else 2
            )
            formato_valor = f">10.{casas_decimais}f"
            nome = nomes.get(metrica["descricao"], metrica["descricao"])
            linhas.append(
                f"{nome:<38}{amostras:>7}"
                f"{float(metrica['minimo']):{formato_valor}}"
                f"{float(metrica['media']):{formato_valor}}"
                f"{float(metrica['maximo']):{formato_valor}}"
                f"{percentual:>8.1f}%  {nivel}"
            )

    linhas.append("")
    if not alertas:
        linhas.append("Alertas no periodo: nenhum.")
    else:
        linhas.append("Alertas no periodo:")
        por_metrica = {}
        for alerta in alertas:
            nome = nomes.get(alerta["descricao"], alerta["descricao"])
            por_metrica.setdefault(nome, []).append(
                f"{int(alerta['quantidade'])} {alerta['nivel']}"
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


def gerar_e_enviar_relatorio_rede(
    config_banco, id_servidor, webhook_url=None, minutos=5,
    enviar=True, forcar=False, pasta="relatorios",
):
    agora, metricas, alertas, slack_ativo = buscar_dados_relatorio_rede(
        config_banco, id_servidor, minutos
    )
    texto = formatar_relatorio_rede(id_servidor, minutos, agora, metricas, alertas)

    os.makedirs(pasta, exist_ok=True)
    arquivo = os.path.join(
        pasta, f"relatorio_rede_servidor{id_servidor}_{agora:%Y%m%d_%H%M}.txt"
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
    parser = argparse.ArgumentParser(description="Relatorio das metricas de Rede")
    parser.add_argument("--relatorio", action="store_true", help="gera o relatorio de rede")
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
            caminho for caminho in (
                os.path.join(pasta_atual, ".env.dev"),
                os.path.abspath(os.path.join(pasta_atual, "..", "..", ".env.dev")),
            )
            if os.path.exists(caminho)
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
    gerar_e_enviar_relatorio_rede(
        config_banco,
        int(env["ID_SERVIDOR"]),
        env.get("SLACK_WEBHOOK_URL"),
        minutos=args.minutos,
        enviar=not args.nao_enviar,
        forcar=args.forcar,
        pasta=args.pasta,
    )
