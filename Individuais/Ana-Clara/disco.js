// Dashboard de disco - inicialização segura e atualização das métricas
(function () {
    const maxPontos = 15;
    const historico = {
        labels: [],
        latRead: [],
        latWrite: [],
        readMb: [],
        writeMb: []
    };

    const fmt = (n, d = 2) => Number(n ?? 0).toLocaleString('pt-BR', {
        minimumFractionDigits: d,
        maximumFractionDigits: d
    });

    function put(id, text) {
        const el = document.getElementById(id);
        if (el) el.textContent = text;
        else console.warn(`[Disco] Elemento HTML #${id} não encontrado; atualização ignorada.`);
    }

    function valor(d, k) {
        return Number(d?.[k] ?? 0);
    }

    function criarGrafico(canvasId, series, label) {
        const canvas = document.getElementById(canvasId);

        if (!canvas) {
            console.error(`[Disco] Canvas #${canvasId} não encontrado. Gráfico não inicializado.`);
            return null;
        }

        if (typeof Chart === 'undefined') {
            console.error('[Disco] Chart.js não foi carregado. Verifique a conexão/CDN.');
            return null;
        }

        const ctx = canvas.getContext?.('2d');

        if (!ctx) {
            console.error(`[Disco] Não foi possível obter contexto 2D do canvas #${canvasId}.`);
            return null;
        }

        return new Chart(ctx, {
            type: 'line',
            data: {
                labels: historico.labels,
                datasets: series
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                animation: false,
                interaction: {
                    mode: 'index',
                    intersect: false
                },
                scales: {
                    x: {
                        ticks: {
                            maxRotation: 0
                        }
                    },
                    y: {
                        beginAtZero: true,
                        title: {
                            display: true,
                            text: label
                        }
                    }
                },
                plugins: {
                    legend: {
                        display: true
                    }
                }
            }
        });
    }

    function inicializar() {
        if (typeof Chart !== 'undefined') {
            Chart.defaults.color = '#8f98aa';
            Chart.defaults.borderColor = 'rgba(255,255,255,.06)';
            Chart.defaults.font.family = "'Inter', sans-serif";
        }

        const chartLatencia = criarGrafico('graficoLatencia', [
            {
                label: 'Leitura (ms)',
                data: historico.latRead,
                borderColor: '#005AFE',
                backgroundColor: '#005AFE22',
                tension: .25,
                pointRadius: 2
            },
            {
                label: 'Escrita (ms)',
                data: historico.latWrite,
                borderColor: '#10b981',
                backgroundColor: '#10b98122',
                tension: .25,
                pointRadius: 2
            }
        ], 'Milissegundos');

        const chartTransferencia = criarGrafico('graficoTransferencia', [
            {
                label: 'Leitura (MB/s)',
                data: historico.readMb,
                borderColor: '#005AFE',
                backgroundColor: '#005AFE22',
                fill: true,
                tension: .25,
                pointRadius: 2
            },
            {
                label: 'Escrita (MB/s)',
                data: historico.writeMb,
                borderColor: '#f59e0b',
                backgroundColor: '#f59e0b22',
                fill: true,
                tension: .25,
                pointRadius: 2
            }
        ], 'MB/s');

        async function atualizar() {
            try {
                const idServidor = window.CONFIG_SERVIDOR?.id;
                const query = idServidor ? `?id_servidor=${idServidor}` : '';

                const response = await fetch(`/metricas/disco${query}`);

                if (!response.ok) {
                    throw new Error(`HTTP ${response.status} ao consultar /metricas/disco`);
                }

                const retorno = await response.json();

                const registros = (
                    Array.isArray(retorno)
                        ? retorno
                        : retorno
                            ? [retorno]
                            : []
                ).slice(-maxPontos);

                const d = registros.at(-1);

                if (!d || d.disco_percentual === undefined) {
                    throw new Error(
                        'A API não retornou registros com disco_percentual. Confira a coleta e o banco.'
                    );
                }

                const percent = valor(d, 'disco_percentual');
                const used = valor(d, 'disco_usado_gb');
                const free = valor(d, 'disco_livre_gb');
                const total = valor(d, 'disco_total_gb');

                const io = valor(d, 'disco_io_utilizacao_percent');
                const iops = valor(d, 'disco_iops');
                const latR = valor(d, 'disco_latencia_leitura_ms');
                const latW = valor(d, 'disco_latencia_escrita_ms');
                const read = valor(d, 'disco_leitura_mb_s');
                const write = valor(d, 'disco_escrita_mb_s');

                put('usoDisco', `${fmt(used, 0)} GB de ${fmt(total, 0)} GB`);
                put('ioUtilizacao', `${fmt(io, 1)}%`);
                put('iops', fmt(iops, 0));

                put(
                    'usoDiscoDesc',
                    `${fmt(percent, 1)}% utilizado · ${fmt(free, 0)} GB livres · Nível: ${
                        percent >= 90
                            ? 'Crítico'
                            : percent >= 80
                                ? 'Atenção'
                                : 'Normal'
                    }`
                );

                historico.labels.splice(
                    0,
                    historico.labels.length,
                    ...registros.map(r => r.horario || '--:--')
                );

                historico.latRead.splice(
                    0,
                    historico.latRead.length,
                    ...registros.map(r => valor(r, 'disco_latencia_leitura_ms'))
                );

                historico.latWrite.splice(
                    0,
                    historico.latWrite.length,
                    ...registros.map(r => valor(r, 'disco_latencia_escrita_ms'))
                );

                historico.readMb.splice(
                    0,
                    historico.readMb.length,
                    ...registros.map(r => valor(r, 'disco_leitura_mb_s'))
                );

                historico.writeMb.splice(
                    0,
                    historico.writeMb.length,
                    ...registros.map(r => valor(r, 'disco_escrita_mb_s'))
                );

                if (chartLatencia) chartLatencia.update();
                if (chartTransferencia) chartTransferencia.update();

                put(
                    'status',
                    `Dados atualizados do banco · Última leitura: ${
                        d.horario || new Date().toLocaleTimeString('pt-BR')
                    }`
                );

            } catch (err) {
                put(
                    'status',
                    'Não foi possível atualizar as métricas. Verifique API, servidor e banco.'
                );

                console.error('[Disco] Erro ao buscar/atualizar métricas:', err);
            }
        }

        // ---- Previsão de esgotamento ----
        function formatarPrazo(dias) {
            if (dias > 365) return '> 1 ano';
            if (dias >= 2) return `~${fmt(dias, 0)} dias`;
            if (dias >= 1) return '~1 dia';
            return `~${fmt(dias * 24, 0)} h`;
        }

        function corPrazo(dias) {
            return dias < 7
                ? '#ef4444'
                : dias < 30
                    ? '#f59e0b'
                    : '';
        }

        async function atualizarPrevisao() {
            const valorEl = document.getElementById('previsao');

            try {
                const idServidor = window.CONFIG_SERVIDOR?.id;
                const query = idServidor
                    ? `?id_servidor=${idServidor}`
                    : '';

                const response = await fetch(
                    `/metricas/disco/previsao${query}`
                );

                // Lê o corpo da resposta mesmo quando a API retorna erro
                const corpo = await response.text();

                let p;

                try {
                    p = JSON.parse(corpo);
                } catch {
                    throw new Error(`Resposta inválida da API: ${corpo}`);
                }

                // Mostra o erro específico retornado pelo backend
                if (!response.ok) {
                    throw new Error(
                        p.detalhe ||
                        p.erro ||
                        `HTTP ${response.status}`
                    );
                }

                let texto = '--';
                let desc = '';
                let cor = '';

                if (p.status === 'ok') {
                    texto = formatarPrazo(p.dias_restantes);
                    cor = corPrazo(p.dias_restantes);

                    desc = `Crescimento: ${fmt(p.taxa_gb_dia, 2)} GB/dia · base: ${fmt(p.base_dias, 1)} dias`;

                    if (!p.confiavel) {
                        desc += ' · previsão instável';
                    }

                } else if (p.status === 'estavel') {
                    texto = 'Estável';
                    desc = 'Uso constante ou em queda no período analisado';

                } else if (p.status === 'cheio') {
                    texto = 'Cheio';
                    cor = '#ef4444';
                    desc = 'O volume atingiu a capacidade máxima';

                } else if (p.status === 'coletando') {
                    texto = 'Coletando…';
                    desc = `Histórico insuficiente (${fmt(p.base_dias ?? 0, 1)} dias de dados)`;

                } else {
                    desc = 'Sem dados de uso de disco no banco';
                }

                if (valorEl) {
                    valorEl.textContent = texto;
                    valorEl.style.color = cor;
                }

                put('previsaoDesc', desc);

            } catch (err) {
                if (valorEl) {
                    valorEl.textContent = '--';
                    valorEl.style.color = '';
                }

                // Mostra o erro na própria dashboard
                put('previsaoDesc', `Erro: ${err.message}`);

                console.error(
                    '[Disco] Erro ao buscar previsão de esgotamento:',
                    err
                );
            }
        }

        // Inicializa as atualizações
        atualizar();
        setInterval(atualizar, 5000);

        atualizarPrevisao();
        setInterval(atualizarPrevisao, 60000);
    }

    if (document.readyState === 'loading') {
        document.addEventListener(
            'DOMContentLoaded',
            inicializar,
            { once: true }
        );
    } else {
        inicializar();
    }
})();