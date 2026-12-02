const ID_SERVIDOR = 5;
const INTERVALO_ATUALIZACAO = 60000;

let graficoRightsizing;
let graficoComponentes;
let atualizando = false;
let gerandoRelatorio = false;

const formatadorMoeda = new Intl.NumberFormat('pt-BR', {
    style: 'currency',
    currency: 'BRL'
});

function formatarMoeda(valor) {

    if (valor === null || valor === undefined) {
        return 'Indisponível';
    }

    return formatadorMoeda.format(valor);
}

function formatarPercentual(valor) {

    if (valor === null || valor === undefined) {
        return '--';
    }

    return Number(valor).toFixed(2).replace('.', ',') + '%';
}

function formatarTempo(segundos) {

    if (segundos === null || segundos === undefined) {
        return '--';
    }

    const horas = Math.floor(segundos / 3600);

    const minutos = Math.floor(
        (segundos % 3600) / 60
    );

    const segundosRestantes = Math.floor(
        segundos % 60
    );

    if (horas > 0) {
        return `${horas}h ${minutos}min ${segundosRestantes}s`;
    }

    return `${minutos}min ${segundosRestantes}s`;
}

function definirTexto(id, valor) {
    document.getElementById(id).textContent = valor;
}

function obterBaseAPI() {

    if (typeof API_URL !== 'undefined') {
        return API_URL.replace(/\/$/, '');
    }

    return '';
}

function logout() {

    sessionStorage.clear();
    localStorage.clear();

    window.location.href =
        window.location.protocol
        + '//'
        + window.location.hostname
        + '/login.html';
}

function carregarUsuario() {

    const nome = sessionStorage.getItem('NOME_USUARIO')
        || localStorage.getItem('NOME_USUARIO');

    if (nome) {
        definirTexto('nomeAnalista', nome);
    }
}

function criarGraficos() {

    Chart.defaults.color = '#94a3b8';

    Chart.defaults.borderColor = '#334155';

    Chart.defaults.font.family = 'Inter, sans-serif';

    graficoRightsizing = new Chart(
        document.getElementById('graficoRightsizing'),
        {
            type: 'line',

            data: {
                labels: [],

                datasets: [
                    {
                        label: 'Instância atual',
                        data: [],
                        borderColor: '#38bdf8',
                        backgroundColor: '#38bdf815',
                        borderWidth: 2,
                        pointRadius: 0,
                        pointHoverRadius: 4,
                        fill: true,
                        tension: 0
                    },
                    {
                        label: 'Instância alternativa',
                        data: [],
                        borderColor: '#34d399',
                        backgroundColor: '#34d39915',
                        borderWidth: 2,
                        borderDash: [5, 4],
                        pointRadius: 0,
                        pointHoverRadius: 4,
                        fill: false,
                        tension: 0
                    }
                ]
            },

            options: {
                responsive: true,
                maintainAspectRatio: false,
                animation: false,

                interaction: {
                    mode: 'index',
                    intersect: false
                },

                plugins: {
                    legend: {
                        position: 'bottom',

                        labels: {
                            usePointStyle: true,
                            padding: 15,
                            font: {
                                size: 10
                            }
                        }
                    },

                    tooltip: {
                        callbacks: {
                            label: contexto =>
                                contexto.dataset.label
                                + ': '
                                + formatarMoeda(contexto.parsed.y)
                        }
                    }
                },

                scales: {
                    x: {
                        title: {
                            display: true,
                            text: 'Dias do mês'
                        },

                        grid: {
                            display: false
                        },

                        ticks: {
                            maxTicksLimit: 8
                        }
                    },

                    y: {
                        beginAtZero: true,

                        ticks: {
                            callback: valor => formatarMoeda(valor)
                        }
                    }
                }
            }
        }
    );

    graficoComponentes = new Chart(
        document.getElementById('graficoComponentes'),
        {
            type: 'bar',

            data: {
                labels: [],

                datasets: [
                    {
                        label: 'Custo estimado',
                        data: [],

                        backgroundColor: [
                            '#38bdf8',
                            '#818cf8',
                            '#60a5fa',
                            '#2dd4bf'
                        ],

                        borderRadius: 5,
                        maxBarThickness: 55
                    }
                ]
            },

            options: {
                responsive: true,
                maintainAspectRatio: false,
                animation: false,

                plugins: {
                    legend: {
                        display: false
                    },

                    tooltip: {
                        callbacks: {
                            label: contexto =>
                                formatarMoeda(contexto.parsed.y)
                        }
                    }
                },

                scales: {
                    x: {
                        grid: {
                            display: false
                        }
                    },

                    y: {
                        beginAtZero: true,

                        ticks: {
                            callback: valor => formatarMoeda(valor)
                        }
                    }
                }
            }
        }
    );
}

function atualizarKPIs(dados) {

    definirTexto(
        'kpiCustoCapturado',
        formatarMoeda(dados.custoTotalCapturado)
    );

    definirTexto(
        'kpiTempoCapturado',
        formatarTempo(dados.tempoCapturadoSegundos)
    );

    definirTexto(
        'kpiCustoServidor',
        formatarMoeda(dados.custoEstimadoServidor)
    );

    definirTexto(
        'kpiEconomia',
        formatarMoeda(dados.economiaPotencialMensal)
    );

    definirTexto(
        'quantidadeCapturas',
        `${dados.quantidadeCapturas} capturas de CPU`
    );

    definirTexto('periodo', dados.periodo);

    definirTexto(
        'instanciaAtual',
        dados.custos.instancia
    );

    definirTexto(
        'regiao',
        dados.custos.regiao
    );

    definirTexto(
        'identificacaoServidor',
        `Servidor App 02 · ID ${dados.idServidor}`
    );

    if (dados.economiaPotencialMensal !== null) {

        definirTexto(
            'percentualEconomia',
            formatarPercentual(
                dados.rightsizing.percentualEconomia
            ) + ' de redução teórica'
        );

    } else {

        definirTexto(
            'percentualEconomia',
            'Economia não validada'
        );
    }
}

function atualizarRightsizing(dados) {

    const projecao = dados.projecaoMensal;
    const analise = dados.rightsizing;

    graficoRightsizing.data.labels =
        projecao.map(item => item.dia);

    graficoRightsizing.data.datasets[0].data =
        projecao.map(item => item.custoAtual);

    graficoRightsizing.data.datasets[1].data =
        projecao.map(item => item.custoAlternativo);

    graficoRightsizing.data.datasets[0].label =
        dados.custos.instancia;

    graficoRightsizing.data.datasets[1].label =
        analise.instanciaAlternativa || 'Alternativa simulada';

    graficoRightsizing.update();

    const ultimoDia = projecao[projecao.length - 1];

    definirTexto(
        'custoAtual',
        formatarMoeda(ultimoDia?.custoAtual)
    );

    definirTexto(
        'custoAlternativo',
        formatarMoeda(ultimoDia?.custoAlternativo)
    );
}

function atualizarComponentes(dados) {

    const custos = dados.custosComponentes;

    if (custos.status !== 'calculado') {

        graficoComponentes.data.labels = [];

        graficoComponentes.data.datasets[0].data = [];

        graficoComponentes.update();

        definirTexto(
            'totalComponentes',
            'Dados insuficientes'
        );

        return;
    }

    graficoComponentes.data.labels =
        custos.componentes.map(item => item.nome);

    graficoComponentes.data.datasets[0].data =
        custos.componentes.map(item => item.custo);

    graficoComponentes.update();

    definirTexto(
        'totalComponentes',
        formatarMoeda(custos.custoTotal)
    );
}

function atualizarViabilidade(dados) {

    const analise = dados.rightsizing;

    const status = document.getElementById(
        'viabilidadeStatus'
    );

    const barra = document.getElementById('barraRAM');

    status.classList.remove('critico');

    if (analise.status === 'dados_insuficientes') {

        status.textContent = 'Dados insuficientes';

        definirTexto('cpuP95', '--');
        definirTexto('ramP95', '--');
        definirTexto('demandaRAM', '--');
        definirTexto('capacidadeRAM', '--');
        definirTexto('tempoAmostrado', '');
        definirTexto('justificativa', '');

        barra.hidden = true;
        definirTexto('ocupacaoRAM', '--');
        definirTexto('margemRAM', 'Margem nominal: --');
        definirTexto('nivelRAM', '--');
        document.getElementById('nivelRAM').removeAttribute('data-nivel');
        document.getElementById('escalaRAM').setAttribute('aria-label', 'Ocupação estimada indisponível');

        return;
    }

    if (analise.status === 'capacidade_insuficiente') {

        status.textContent = 'Capacidade insuficiente';

        status.classList.add('critico');

    } else if (analise.status === 'sem_economia') {

        status.textContent = 'Alternativa sem economia';

    } else {

        status.textContent =
            'Análise preliminar — validação técnica pendente';
    }

    definirTexto(
        'cpuP95',
        formatarPercentual(analise.cpu.percentil95)
    );

    definirTexto(
        'ramP95',
        formatarPercentual(analise.ram.percentil95)
    );

    definirTexto(
        'demandaRAM',
        `${analise.demandaP95RAM} GiB`
    );

    definirTexto(
        'capacidadeRAM',
        `${analise.capacidadeAlternativaRAM} GiB`
    );

    const memoria = analise.viabilidadeMemoria;
    const percentual = memoria.ocupacaoPercentual;
    const nomes = {NORMAL: 'Normal', ATENCAO: 'Atenção', CRITICO: 'Crítico'};
    barra.hidden = false;
    barra.style.left = `${Math.max(0, Math.min(percentual, 100))}%`;
    definirTexto('ocupacaoRAM', formatarPercentual(percentual));
    definirTexto('margemRAM', `Margem P95: ${memoria.margemGiB.toFixed(2).replace('.', ',')} GiB`);
    definirTexto('nivelRAM', 'Memória: ' + nomes[memoria.nivel]);
    document.getElementById('nivelRAM').dataset.nivel = memoria.nivel;
    document.getElementById('escalaRAM').setAttribute('aria-label',
        `Ocupação P95 ${formatarPercentual(percentual)}. Normal até 70%, atenção até 85%, crítico acima de 85%.`);
    barra.title = 'Demanda máxima: ' + analise.demandaMaximaRAM + ' GiB';

    definirTexto(
        'tempoAmostrado',
        'Tempo amostrado: '
        + formatarTempo(analise.tempoAmostradoSegundos)
    );

    definirTexto(
        'justificativa',
        analise.justificativa + ` Demanda máxima: ${analise.demandaMaximaRAM} GiB. Faixas P95: normal até 70%, atenção até 85%, crítico acima de 85%. Pico acima da capacidade também é crítico.`
    );
}

function atualizarAlertas(dados) {

    const lista = document.getElementById('listaAlertas');

    lista.replaceChildren();

    definirTexto('alertCount', dados.alertas.length);

    if (dados.alertas.length === 0) {

        const mensagem = document.createElement('p');

        mensagem.className = 'finops-nota';

        mensagem.textContent =
            'Nenhum alerta financeiro identificado.';

        lista.appendChild(mensagem);

        return;
    }

    for (const alerta of dados.alertas) {

        const item = document.createElement('div');

        item.className = 'finops-alerta';

        if (alerta.nivel === 'NORMAL') {
            item.classList.add('normal');
        }

        if (alerta.nivel === 'ATENCAO') {
            item.classList.add('atencao');
        }

        if (alerta.nivel === 'CRITICO') {
            item.classList.add('critico');
        }

        const titulo = document.createElement('strong');

        titulo.textContent = alerta.titulo;
        item.title = alerta.mensagem;

        const mensagem = document.createElement('p');

        mensagem.textContent = alerta.mensagem;

        item.appendChild(titulo);
        item.appendChild(mensagem);

        lista.appendChild(item);
    }
}

async function atualizarFinanceiro() {

    if (atualizando) {
        return;
    }

    atualizando = true;

    const status = document.getElementById('status');

    const botao = document.getElementById('btnRelatorio');

    try {

        const base = obterBaseAPI();

        const resposta = await fetch(
            `${base}/metricas/financeiro?id_servidor=${ID_SERVIDOR}`,
            {
                cache: 'no-store',
                credentials: 'same-origin'
            }
        );

        if (!resposta.ok) {

            throw new Error(
                `HTTP ${resposta.status}`
            );
        }
async function atualizarFinanceiro() {

    if (atualizando) {
        return;
    }

    atualizando = true;

    const status = document.getElementById('status');

    const botao = document.getElementById('btnRelatorio');

    try {

        const base = obterBaseAPI();

        const resposta = await fetch(
            `${base}/metricas/financeiro?id_servidor=${ID_SERVIDOR}`,
            {
                cache: 'no-store',
                credentials: 'same-origin'
            }
        );

        if (!resposta.ok) {

            throw new Error(
                `HTTP ${resposta.status}`
            );
        }

        const dados = await resposta.json();

        atualizarKPIs(dados);

        atualizarRightsizing(dados);

        atualizarComponentes(dados);

        atualizarViabilidade(dados);

        atualizarAlertas(dados);

        status.dataset.error = 'false';

        status.textContent =
            'Última atualização: '
            + new Date().toLocaleTimeString('pt-BR')
            + ' · Atualização a cada 60 segundos';

        botao.disabled = gerandoRelatorio;

    } catch (erro) {

        console.error(
            'Erro ao consultar a FinOps:',
            erro
        );

        status.dataset.error = 'true';

        status.textContent =
            'Não foi possível atualizar os dados financeiros. '
            + 'Os valores exibidos podem estar desatualizados.';

        botao.disabled = true;

    } finally {

        atualizando = false;
    }
}

async function baixarRelatorio() {

    if (gerandoRelatorio) {
        return;
    }

    gerandoRelatorio = true;

    const botao = document.getElementById('btnRelatorio');

    botao.disabled = true;

    botao.textContent = 'Gerando relatório...';

    try {

        const base = obterBaseAPI();

        const resposta = await fetch(
            `${base}/finops/relatorio?id_servidor=${ID_SERVIDOR}`,
            {
                method: 'POST',
                cache: 'no-store',
                credentials: 'same-origin',
                headers: {
                    'X-FinOps-Relatorio': '1'
                }
            }
        );

        if (!resposta.ok) {

            throw new Error(
                `HTTP ${resposta.status}`
            );
        }

        const resultado = await resposta.json();

        const arquivo = new Blob(
            [resultado.texto],
            {
                type: 'text/plain;charset=utf-8'
            }
        );

        const url = URL.createObjectURL(arquivo);

        const link = document.createElement('a');

        link.href = url;

        link.download =
            resultado.nomeArquivo ||
            `relatorio_finops_servidor_${ID_SERVIDOR}.txt`;

        document.body.appendChild(link);

        link.click();

        link.remove();

        setTimeout(() => {
            URL.revokeObjectURL(url);
        }, 1000);

        if (resultado.slackEnviado) {

            alert(
                'Relatório gerado e enviado ao Slack com sucesso!'
            );

        } else if (resultado.statusSlack === 'desativado') {

            alert(
                'Relatório gerado. O Slack está desativado para este servidor.'
            );

        } else if (resultado.statusSlack === 'webhook_ausente') {

            alert(
                'Relatório gerado. O webhook do Slack ainda não foi configurado.'
            );

        } else if (resultado.statusSlack === 'erro_configuracao') {

            alert(
                'Relatório gerado, mas não foi possível consultar a configuração do Slack.'
            );

        } else {

            alert(
                'Relatório gerado, mas não foi possível confirmar o envio completo ao Slack.'
            );
        }

    } catch (erro) {

        console.error(
            'Erro ao gerar relatório FinOps:',
            erro
        );

        alert(
            'Não foi possível gerar o relatório financeiro.'
        );

    } finally {

        gerandoRelatorio = false;

        botao.disabled =
            document.getElementById('status').dataset.error === 'true';

        botao.textContent = 'Gerar relatório TXT';
    }
}

document.addEventListener('DOMContentLoaded', () => {

    carregarUsuario();

    if (typeof Chart === 'undefined') {

        definirTexto(
            'status',
            'Não foi possível carregar a biblioteca de gráficos.'
        );

        return;
    }

    criarGraficos();

    atualizarFinanceiro();

    setInterval(
        atualizarFinanceiro,
        INTERVALO_ATUALIZACAO
    );
});