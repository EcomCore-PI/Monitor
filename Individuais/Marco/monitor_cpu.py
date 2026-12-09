<!DOCTYPE html>
<html lang="pt-br">

<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>EcomCore - Monitoramento de CPU</title>
    <link href="https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700&display=swap" rel="stylesheet">
    <link rel="icon" href="../../imgs/favcore1.png">
    <link rel="stylesheet" href="../../dashboard.css">
    <link rel="stylesheet" href="cpu.css">
    <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
</head>

<body>

    <aside class="sidebar">
        <div>
            <div class="brand">
                <img src="../../imgs/EcomCoresemfundo.png" alt="Logo EcomCore" class="brand-logo">
            </div>
            <div class="user-profile">
                <div class="welcome-text">Bem-vindo de volta,</div>
                <div class="user-name" id="nomeAnalista">Marco Expedito</div>
            </div>

            <ul class="nav-menu">
                <li class="nav-item" onclick="window.location.href='../../index.html'">
                    <span>Dashboard Geral</span>
                </li>
                <li class="nav-item active" onclick="window.location.href='cpu.html'">
                    <span>CPU</span>
                </li>
                <li class="nav-item" onclick="window.location.href='../JoãoMiguel/memoria.html'"><span>Memória RAM</span></li>
                <li class="nav-item" onclick="window.location.href='../Ana-Clara/disco.html'"><span>Disco</span></li>
                <li class="nav-item" onclick="window.location.href='../Matheus/rede.html'"><span>Rede</span>
                </li>
                <li class="nav-item" onclick="location.href='../Isabelle/financeiro.html'"><span>Financeiro</span></li>
            </ul>
        </div>
        <div class="sidebar-actions">
            <a class="btn-support"
                href="https://magna-sync.atlassian.net/jira/software/projects/SCRUM/form/1?atlOrigin=eyJpIjoiNmY4MzZjZTk2MTY4NDk3Zjk1YzEwZmEwZWY2NGFkNjIiLCJwIjoiaiJ9">
                <span>Suporte</span>
            </a>
            <button class="btn-logout" onclick="logout()">
                <span>Sair</span>
            </button>
        </div>
    </aside>

    <main class="main-content">
        <header class="header">
            <h2 id="tituloServidorCpu">Monitoramento de CPU · Servidor 6</h2>
            <p>Visão detalhada do processador, capacidade livre e tempos de execução</p>
        </header>

        <section class="kpi-grid" aria-label="Indicadores de CPU">
            <article class="kpi-card">
                <p class="kpi-label">Uso Total de CPU</p>
                <p class="kpi-value" id="kpiCpuTotal">--%</p>
                <p class="kpi-description" id="kpiCpuStatus">Nível: -- · Livre: --%</p>
                <p class="kpi-detail" id="kpiCpuPico">User: --% · System: --%</p>
            </article>
            <article class="kpi-card">
                <p class="kpi-label">Média de Carga (1 min)</p>
                <p class="kpi-value" id="kpiLoad1Min">--</p>
                <p class="kpi-description" id="kpiQtdNucleos">-- núcleos disponíveis</p>
                <p class="kpi-detail" id="kpiCtxSwitches">Trocas de contexto: --/s</p>
            </article>
            <article class="kpi-card">
                <p class="kpi-label">Espera do Hypervisor</p>
                <p class="kpi-value" id="kpiCpuSteal">--%</p>
                <p class="kpi-description">Tempo cedido ao host (Steal)</p>
                <p class="kpi-detail" id="kpiAgenteCpu">Overhead do agente: --%</p>
            </article>
            <article class="kpi-card">
                <p class="kpi-label">Espera de E/S (IOWait)</p>
                <p class="kpi-value" id="kpiCpuIowait">--%</p>
                <p class="kpi-description">Espera por disco e banco</p>
                <p class="kpi-detail">Gargalo de entrada/saída</p>
            </article>
        </section>

        <p class="metrics-status" id="statusAtualizacao" role="status">Aguardando primeira leitura…</p>

        <div class="monitoring-layout">
            <section class="dashboard-grid-cpu" aria-label="Gráficos de CPU">
                <article class="card chart-card">
                    <header class="chart-heading">
                        <h3>Anatomia do Uso de CPU (Empilhado)</h3>
                        <p>Composição por camada (User, System, IOWait, Steal) · Área vazia = Capacidade Livre</p>
                    </header>
                    <div class="chart-container">
                        <canvas id="graficoCpuTotal" role="img" aria-label="Gráfico empilhado de uso de CPU"></canvas>
                    </div>
                </article>

                <article class="card chart-card">
                    <header class="chart-heading">
                        <h3>Uso por núcleo</h3>
                        <p>Distribuição individual dos núcleos lógicos (evita gargalo single-thread)</p>
                    </header>
                    <div class="chart-container">
                        <canvas id="graficoCpuNucleos" role="img"
                            aria-label="Gráfico de uso por núcleo de CPU"></canvas>
                    </div>
                </article>
            </section>

            <aside class="alerts-panel" aria-labelledby="alerts-cpu-title">
                <header class="alerts-heading">
                    <div>
                        <h3 id="alerts-cpu-title">Alertas recentes</h3>
                        <p>Últimos eventos de CPU e carga</p>
                    </div>
                    <div style="display: flex; gap: 8px; align-items: center;">
                        <button type="button" onclick="registrarAlertaManual()" style="background: rgba(56, 189, 248, 0.15); border: 1px solid #38bdf8; color: #38bdf8; padding: 3px 10px; border-radius: 6px; font-size: 0.78rem; cursor: pointer;">+ Teste</button>
                        <button type="button" onclick="limparAlertasDashboard()" style="background: rgba(239, 68, 68, 0.15); border: 1px solid #ef4444; color: #fca5a5; padding: 3px 10px; border-radius: 6px; font-size: 0.78rem; cursor: pointer;">Limpar</button>
                        <span class="alerts-count" id="contadorAlertas">0</span>
                    </div>
                </header>
                <div class="alerts-table-wrapper table-spaced">
                    <table class="alerts-table">
                        <thead>
                            <tr>
                                <th scope="col">Horário</th>
                                <th scope="col">Nível</th>
                                <th scope="col">Valor</th>
                            </tr>
                        </thead>
                        <tbody id="tabelaAlertasCpu">
                            <tr>
                                <td colspan="3">Carregando alertas de CPU...</td>
                            </tr>
                        </tbody>
                    </table>
                </div>
            </aside>
        </div>
    </main>
    <script src="/config.js"></script>
    <script src="cpu.js"></script>
    <script src="../../gerenciar-alertas.js"></script>
</body>

</html>