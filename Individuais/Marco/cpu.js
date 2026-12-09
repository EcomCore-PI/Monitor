Chart.defaults.color = '#8f98aa';
Chart.defaults.borderColor = 'rgba(255,255,255,0.06)';
Chart.defaults.font.family = "'Inter', sans-serif";
Chart.defaults.font.size = 11;

const COR_AZUL = '#005AFE';
const COR_CIANO = '#38bdf8';
const COR_ROXO = '#c084fc';
const COR_LARANJA = '#fb923c';
const COR_AMBAR = '#fbbf24';
const COR_VERMELHO = '#ef4444';

let graficoTotal = null;
let graficoNucleos = null;
let limiteAtencaoCpu = 70;
let limiteCriticoCpu = 90;

const horariosHistorico = [];
const historicoUser = [];
const historicoSystem = [];
const historicoIowait = [];
const historicoSteal = [];

function obterQueryServidor() {
  const params = new URLSearchParams(window.location.search);
  const idUrl = params.get('servidor') || params.get('id_servidor');
  const idServidor = idUrl || window.CONFIG_SERVIDOR?.id || 6;
  return `?id_servidor=${encodeURIComponent(idServidor)}`;
}

function inicializarGraficos() {
  // 1. Gráfico de Área Empilhada - Anatomia da CPU (User + System + IOWait + Steal)
  const ctxTotal = document.getElementById('graficoCpuTotal').getContext('2d');
  graficoTotal = new Chart(ctxTotal, {
    type: 'line',
    data: {
      labels: horariosHistorico,
      datasets: [
        {
          label: 'User (%)',
          data: historicoUser,
          borderColor: COR_AZUL,
          backgroundColor: COR_AZUL + '55',
          fill: true,
          stack: 'cpu',
          borderWidth: 1.5,
          tension: 0.3,
          pointRadius: 1.5
        },
        {
          label: 'System (%)',
          data: historicoSystem,
          borderColor: COR_CIANO,
          backgroundColor: COR_CIANO + '55',
          fill: true,
          stack: 'cpu',
          borderWidth: 1.5,
          tension: 0.3,
          pointRadius: 1.5
        },
        {
          label: 'IOWait (%)',
          data: historicoIowait,
          borderColor: COR_ROXO,
          backgroundColor: COR_ROXO + '55',
          fill: true,
          stack: 'cpu',
          borderWidth: 1.5,
          tension: 0.3,
          pointRadius: 1.5
        },
        {
          label: 'Steal (%)',
          data: historicoSteal,
          borderColor: COR_LARANJA,
          backgroundColor: COR_LARANJA + '55',
          fill: true,
          stack: 'cpu',
          borderWidth: 1.5,
          tension: 0.3,
          pointRadius: 1.5
        },
        {
          label: `Atenção (${limiteAtencaoCpu}%)`,
          data: [],
          borderColor: COR_AMBAR,
          borderDash: [6, 4],
          borderWidth: 1.5,
          fill: false,
          pointRadius: 0
        }
      ]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      interaction: { mode: 'index', intersect: false },
      plugins: {
        legend: {
          display: true,
          position: 'bottom',
          labels: { boxWidth: 10, padding: 10, font: { size: 10 } }
        },
        tooltip: {
          callbacks: {
            footer: (itens) => {
              const soma = itens
                .filter(i => i.dataset.stack === 'cpu')
                .reduce((acc, i) => acc + (Number(i.parsed.y) || 0), 0);
              const livre = Math.max(0, 100 - soma).toFixed(1);
              return `Total em uso: ${soma.toFixed(1)}% · Livre: ${livre}%`;
            }
          }
        }
      },
      scales: {
        x: { grid: { display: false }, ticks: { maxTicksLimit: 5 } },
        y: {
          beginAtZero: true,
          max: 100,
          stacked: true,
          ticks: { callback: v => `${v}%` }
        }
      }
    }
  });

  // 2. Gráfico de Barras - Uso por Núcleo
  const ctxNucleos = document.getElementById('graficoCpuNucleos').getContext('2d');
  graficoNucleos = new Chart(ctxNucleos, {
    type: 'bar',
    data: {
      labels: [],
      datasets: [
        {
          label: 'Uso (%)',
          data: [],
          backgroundColor: [],
          borderRadius: 4,
          maxBarThickness: 34
        }
      ]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      plugins: { legend: { display: false } },
      scales: {
        x: { grid: { display: false } },
        y: { beginAtZero: true, max: 100, ticks: { callback: v => `${v}%` } }
      }
    }
  });
}

function atualizarInterfaceCpu(dados) {
  const cpuUser = Number(dados.cpu_user ?? 0);
  const cpuSystem = Number(dados.cpu_system ?? 0);
  const cpuIowait = Number(dados.cpu_iowait ?? 0);
  const cpuSteal = Number(dados.cpu_steal ?? 0);
  const load1Min = Number(dados.load_1min ?? 0);
  const ctxSwitches = Number(dados.ctx_switches_seg ?? 0);
  const agenteCpu = Number(dados.agente_cpu_percent ?? 0);
  const nucleos = Array.isArray(dados.cpu_por_nucleo) ? dados.cpu_por_nucleo : [];

  const usoTotal = dados.cpu_total !== undefined
    ? Number(dados.cpu_total)
    : Number(Math.min(100, cpuUser + cpuSystem + cpuIowait + cpuSteal).toFixed(1));

  const cpuLivre = dados.cpu_idle !== undefined
    ? Number(dados.cpu_idle)
    : Number(Math.max(0, 100 - usoTotal).toFixed(1));

  // Atualiza KPIs
  document.getElementById('kpiCpuTotal').textContent = `${usoTotal.toFixed(1)}%`;
  document.getElementById('kpiCpuPico').textContent = `User: ${cpuUser.toFixed(1)}% · System: ${cpuSystem.toFixed(1)}%`;
  document.getElementById('kpiLoad1Min').textContent = load1Min.toFixed(2).replace('.', ',');
  document.getElementById('kpiCpuSteal').textContent = `${cpuSteal.toFixed(1)}%`;
  document.getElementById('kpiCpuIowait').textContent = `${cpuIowait.toFixed(1)}%`;
  document.getElementById('kpiQtdNucleos').textContent = `${nucleos.length} núcleos disponíveis`;

  const elCtx = document.getElementById('kpiCtxSwitches');
  if (elCtx) {
    elCtx.textContent = `Trocas de contexto: ${Math.round(ctxSwitches).toLocaleString('pt-BR')}/s`;
  }

  const elAgente = document.getElementById('kpiAgenteCpu');
  if (elAgente) {
    elAgente.textContent = `Overhead do agente: ${agenteCpu.toFixed(2)}%`;
  }

  const statusEl = document.getElementById('kpiCpuStatus');
  if (usoTotal >= limiteCriticoCpu) {
    statusEl.textContent = `Nível: Crítico · Livre: ${cpuLivre.toFixed(1)}%`;
    statusEl.style.color = '#fca5a5';
  } else if (usoTotal >= limiteAtencaoCpu) {
    statusEl.textContent = `Nível: Atenção · Livre: ${cpuLivre.toFixed(1)}%`;
    statusEl.style.color = '#fcd34d';
  } else {
    statusEl.textContent = `Nível: Normal · Livre: ${cpuLivre.toFixed(1)}%`;
    statusEl.style.color = '#6ee7b7';
  }

  // Atualiza Gráfico Empilhado
  const horarioLeitura = dados.horario || new Date().toLocaleTimeString('pt-BR', {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit'
  });

  horariosHistorico.push(horarioLeitura);
  historicoUser.push(cpuUser);
  historicoSystem.push(cpuSystem);
  historicoIowait.push(cpuIowait);
  historicoSteal.push(cpuSteal);

  if (horariosHistorico.length > 15) {
    horariosHistorico.shift();
    historicoUser.shift();
    historicoSystem.shift();
    historicoIowait.shift();
    historicoSteal.shift();
  }

  graficoTotal.data.labels = horariosHistorico;
  graficoTotal.data.datasets[0].data = historicoUser;
  graficoTotal.data.datasets[1].data = historicoSystem;
  graficoTotal.data.datasets[2].data = historicoIowait;
  graficoTotal.data.datasets[3].data = historicoSteal;
  graficoTotal.data.datasets[4].label = `Atenção (${limiteAtencaoCpu}%)`;
  graficoTotal.data.datasets[4].data = horariosHistorico.map(() => limiteAtencaoCpu);
  graficoTotal.update();

  // Atualiza Gráfico de Barras (Uso por Núcleo)
  graficoNucleos.data.labels = nucleos.map((_, idx) => `Núcleo ${idx}`);
  graficoNucleos.data.datasets[0].data = nucleos;
  graficoNucleos.data.datasets[0].backgroundColor = nucleos.map(v =>
    v > limiteCriticoCpu ? COR_VERMELHO : (v > limiteAtencaoCpu ? COR_AMBAR : COR_AZUL)
  );
  graficoNucleos.update();

  document.getElementById('statusAtualizacao').textContent =
    `Dados atualizados do banco · Última leitura: ${horarioLeitura}`;
}

async function buscarMetricasCpu() {
  const statusAtualizacao = document.getElementById('statusAtualizacao');

  try {
    const query = obterQueryServidor();
    const baseUrl = typeof API_URL !== 'undefined' ? API_URL : '';
    const resposta = await fetch(`${baseUrl}/metricas/cpu${query}`, { cache: 'no-store' });

    if (!resposta.ok) {
      throw new Error(`HTTP ${resposta.status}`);
    }

    const retorno = await resposta.json();

    if (Array.isArray(retorno) && retorno.length > 0) {
      horariosHistorico.length = 0;
      historicoUser.length = 0;
      historicoSystem.length = 0;
      historicoIowait.length = 0;
      historicoSteal.length = 0;

      retorno.slice(-15, -1).forEach(item => {
        horariosHistorico.push(item.horario || '--:--');
        historicoUser.push(Number(item.cpu_user ?? 0));
        historicoSystem.push(Number(item.cpu_system ?? 0));
        historicoIowait.push(Number(item.cpu_iowait ?? 0));
        historicoSteal.push(Number(item.cpu_steal ?? 0));
      });

      atualizarInterfaceCpu(retorno[retorno.length - 1]);
    } else if (retorno && typeof retorno === 'object' && !Array.isArray(retorno)) {
      atualizarInterfaceCpu(retorno);
    }
  } catch (erro) {
    console.error('Erro ao buscar métricas de CPU do banco:', erro);
    statusAtualizacao.textContent =
      'Aguardando conexão com o banco de dados (/metricas/cpu)...';
  }
}

async function buscarAlertasCpu() {
  const tbody = document.getElementById('tabelaAlertasCpu');
  const contador = document.getElementById('contadorAlertas');

  try {
    const query = obterQueryServidor();
    const baseUrl = typeof API_URL !== 'undefined' ? API_URL : '';
    const resposta = await fetch(`${baseUrl}/alertas${query}&recurso=CPU`, { cache: 'no-store' });

    if (!resposta.ok) {
      throw new Error(`HTTP ${resposta.status}`);
    }

    const dados = await resposta.json();
    const alertasCpu = Array.isArray(dados.alertas) ? dados.alertas : [];

    contador.textContent = alertasCpu.length;

    if (alertasCpu.length === 0) {
      tbody.innerHTML = '<tr><td colspan="3">Nenhum alerta recente de CPU.</td></tr>';
      return;
    }

    tbody.innerHTML = alertasCpu.slice(0, 15).map(alerta => {
      const nivel = String(alerta.nivel || '').toUpperCase();
      const classeNivel = nivel === 'CRITICO' ? 'alert-level--critical' : 'alert-level--warning';
      const horario = alerta.horario_captura || alerta.data || '--:--';
      const unidade = alerta.unidade || (alerta.recurso === 'load_1min' ? '' : '%');
      const valor = Number(alerta.valor_medido ?? 0).toFixed(1);

      return `
        <tr>
          <td>${horario}</td>
          <td><span class="alert-level ${classeNivel}">${nivel}</span></td>
          <td>${valor}${unidade}</td>
        </tr>
      `;
    }).join('');
  } catch (erro) {
    console.error('Erro ao buscar alertas de CPU:', erro);
  }
}

// ---------------------------------------------------------------------------
// CRUD (READ / UPDATE) da tabela metrica — Configuração de limites pelo cliente
// ---------------------------------------------------------------------------
function aplicarLimitesCpuNoGrafico(limites) {
  const metricaPrincipal = limites.find(item => item.tipo_componente === 'CPU');
  if (!metricaPrincipal) return;

  limiteAtencaoCpu = Number(metricaPrincipal.limite_atencao);
  limiteCriticoCpu = Number(metricaPrincipal.limite_critico);

  if (graficoTotal && graficoTotal.data.datasets[4]) {
    graficoTotal.data.datasets[4].label = `Atenção (${limiteAtencaoCpu}%)`;
    graficoTotal.data.datasets[4].data = horariosHistorico.map(() => limiteAtencaoCpu);
    graficoTotal.update();
  }
}

async function sincronizarLimitesCpu() {
  try {
    const query = obterQueryServidor();
    const baseUrl = typeof API_URL !== 'undefined' ? API_URL : '';
    const resp = await fetch(`${baseUrl}/metricas/limites${query}&recurso=CPU`, { cache: 'no-store' });
    if (!resp.ok) return [];
    const dados = await resp.json();
    const limites = Array.isArray(dados.limites) ? dados.limites : [];
    aplicarLimitesCpuNoGrafico(limites);
    return limites;
  } catch (erro) {
    console.error('Erro ao sincronizar limites de CPU:', erro);
    return [];
  }
}

async function carregarLimitesCpu() {
  const container = document.getElementById('listaLimitesCpu');
  if (!container) return;

  try {
    const query = obterQueryServidor();
    const baseUrl = typeof API_URL !== 'undefined' ? API_URL : '';
    const resp = await fetch(`${baseUrl}/metricas/limites${query}&recurso=CPU`, { cache: 'no-store' });
    const dados = await resp.json();

    if (!resp.ok) {
      throw new Error(dados.erro || `HTTP ${resp.status}`);
    }

    const limites = Array.isArray(dados.limites) ? dados.limites : [];
    aplicarLimitesCpuNoGrafico(limites);

    if (!limites.length) {
      container.innerHTML = '<p style="color: #94a3b8; font-size: 0.85rem;">Nenhuma métrica ativa encontrada para este servidor.</p>';
      return;
    }

    container.innerHTML = limites.map((item) => `
      <form onsubmit="salvarLimiteMetrica(event, ${item.id_metrica})"
          style="background: #0f172a; border: 1px solid #334155; border-radius: 10px; padding: 14px; display: grid; grid-template-columns: 1.4fr 1fr 1fr auto; gap: 10px; align-items: end;">
          <div>
              <div style="font-size: 0.88rem; font-weight: 600; color: #f8fafc;">${item.nome_metrica}</div>
              <div style="font-size: 0.75rem; color: #64748b;">Métrica #${item.id_metrica} (${item.unidade})</div>
          </div>
          <label style="display: flex; flex-direction: column; gap: 4px; font-size: 0.75rem; color: #facc15;">
              Atenção (${item.unidade})
              <input type="number" step="0.1" min="0" name="atencao" value="${item.limite_atencao}" required
                  style="background: #1e293b; color: #f8fafc; border: 1px solid #475569; padding: 6px 8px; border-radius: 6px; width: 100%;">
          </label>
          <label style="display: flex; flex-direction: column; gap: 4px; font-size: 0.75rem; color: #f87171;">
              Crítico (${item.unidade})
              <input type="number" step="0.1" min="0.1" name="critico" value="${item.limite_critico}" required
                  style="background: #1e293b; color: #f8fafc; border: 1px solid #475569; padding: 6px 8px; border-radius: 6px; width: 100%;">
          </label>
          <button type="submit"
              style="background: #0284c7; color: #fff; border: none; padding: 7px 12px; border-radius: 6px; font-size: 0.8rem; font-weight: 500; cursor: pointer;">
              Salvar
          </button>
      </form>
    `).join('');
  } catch (erro) {
    container.innerHTML = `<p style="color: #fca5a5; font-size: 0.85rem;">Erro ao carregar limites: ${erro.message}</p>`;
  }
}

async function salvarLimiteMetrica(event, idMetrica) {
  event.preventDefault();
  const form = event.target;
  const btn = form.querySelector("button[type='submit']");
  const limiteAtencao = parseFloat(form.atencao.value);
  const limiteCritico = parseFloat(form.critico.value);

  const textoOriginal = btn.textContent;
  btn.disabled = true;
  btn.textContent = 'Salvando...';

  try {
    const baseUrl = typeof API_URL !== 'undefined' ? API_URL : '';
    const resp = await fetch(`${baseUrl}/metricas/limites/${idMetrica}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        limite_atencao: limiteAtencao,
        limite_critico: limiteCritico
      })
    });

    const dados = await resp.json();
    if (!resp.ok) {
      alert(dados.erro || 'Não foi possível atualizar os limites.');
      return;
    }

    await sincronizarLimitesCpu();
    await buscarMetricasCpu();

    btn.style.background = '#16a34a';
    btn.textContent = 'Salvo!';
    setTimeout(() => {
      btn.style.background = '#0284c7';
      btn.textContent = textoOriginal;
    }, 1500);
  } catch (erro) {
    alert('Erro de comunicação ao atualizar métrica.');
  } finally {
    btn.disabled = false;
  }
}

function abrirModalLimitesCpu() {
  carregarLimitesCpu();
  document.getElementById('modalLimitesCpu').showModal();
}

function fecharModalLimitesCpu() {
  document.getElementById('modalLimitesCpu').close();
}

document.addEventListener('DOMContentLoaded', () => {
  const idAtual = new URLSearchParams(window.location.search).get('servidor') || window.CONFIG_SERVIDOR?.id || 6;
  const titulo = document.getElementById('tituloServidorCpu');
  if (titulo) titulo.textContent = `Monitoramento de CPU · Servidor ${idAtual}`;

  inicializarGraficos();
  sincronizarLimitesCpu().then(() => {
    buscarMetricasCpu();
  });
  buscarAlertasCpu();
  setInterval(() => {
    buscarMetricasCpu();
    buscarAlertasCpu();
  }, 3000);
});