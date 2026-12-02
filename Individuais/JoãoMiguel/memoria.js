Chart.defaults.color = '#9ba8bd';
Chart.defaults.borderColor = 'rgba(148,163,184,.12)';
Chart.defaults.font.family = "'Inter', sans-serif";

const numberFormat = new Intl.NumberFormat('pt-BR', { maximumFractionDigits: 1 });
const gigabyteFormat = new Intl.NumberFormat('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const percentFormat = new Intl.NumberFormat('pt-BR', { maximumFractionDigits: 1 });
const commonOptions = { responsive: true, maintainAspectRatio: false, animation: false };
const stabilityChart = new Chart(document.getElementById('grafico-estabilidade'), {
  type: 'line', data: { labels: [], datasets: [{ label: 'RAM utilizada', data: [], borderColor: '#648cff', backgroundColor: 'rgba(100,140,255,.13)', fill: true, tension: .38, cubicInterpolationMode: 'monotone', pointRadius: ctx => ctx.dataIndex === ctx.dataset.data.length - 1 ? 5 : 3, pointHoverRadius: 7, pointBackgroundColor: ctx => ctx.dataIndex === ctx.dataset.data.length - 1 ? '#ffffff' : '#648cff', pointBorderColor: '#648cff', pointBorderWidth: 2 }] },
  options: { ...commonOptions, animation: { duration: 650, easing: 'easeOutQuart' }, scales: { y: { min: 0, max: 100, title: { display: true, text: 'RAM utilizada (%)' }, ticks: { callback: value => `${value}%` } }, x: { grid: { display: false }, ticks: { maxTicksLimit: 10, maxRotation: 0, autoSkip: false, font: { size: 9 } } } }, plugins: { tooltip: { callbacks: { title: items => `Captura ${items[0]?.label || ''}`, label: ctx => `${ctx.dataset.label}: ${percentFormat.format(ctx.raw)}%` } } } }
});
const hourlyChart = new Chart(document.getElementById('grafico-memoria'), {
  type: 'bar', data: { labels: [], datasets: [{ label: 'RAM usada (GB)', data: [], backgroundColor: '#5685ff', borderRadius: 4 }, { label: 'RAM disponível (GB)', data: [], backgroundColor: '#35c89a', borderRadius: 4 }] },
  options: { ...commonOptions, scales: { y: { beginAtZero: true, title: { display: true, text: 'Memória (GB)' } }, x: { title: { display: true, text: 'Hora do dia' }, grid: { display: false } } }, plugins: { tooltip: { callbacks: { footer: items => `Média da hora · ${items[0]?.label || ''}` } } } }
});

function setState(id, text, state) {
  const el = document.getElementById(id); el.textContent = text; el.className = `kpi-state state-${state}`;
}
function readTrend(values) {
  if (values.length < 6) return { name: 'Coletando', state: 'neutral', detail: 'Mínimo de 6 leituras para comparar períodos' };
  const middle = Math.floor(values.length / 2);
  const avg = xs => xs.reduce((sum, n) => sum + n, 0) / xs.length;
  const first = avg(values.slice(0, middle)); const last = avg(values.slice(middle));
  const delta = last - first; const pct = first > 0 ? delta / first * 100 : 0;
  const direction = delta > 1 ? 'Aumentando' : delta < -1 ? 'Diminuindo' : 'Estável';
  return { name: direction, state: delta > 5 ? 'warning' : 'good', detail: `${delta > 0 ? '+' : ''}${numberFormat.format(pct)}% entre as duas metades do histórico`, growth: delta > 1, pct };
}
function escalaUsoRam(values) {
  if (!values.length) return { min: 0, max: 100 };
  const floor = Math.min(...values);
  const ceiling = Math.max(...values);
  const range = ceiling - floor;
  const padding = Math.max(3, range * 0.25);
  let min = Math.max(0, Math.floor(floor - padding));
  let max = Math.min(100, Math.ceil(ceiling + padding));
  if (max - min < 10) {
    const center = (floor + ceiling) / 2;
    min = Math.max(0, Math.floor(center - 5));
    max = Math.min(100, Math.ceil(center + 5));
  }
  return { min, max };
}
function nomeAplicativo(nome) {
  return String(nome || 'Aplicativo sem nome').replace(/\.exe$/i, '').replace(/[_-]+/g, ' ');
}
function renderRanking(processes) {
  const list = document.getElementById('process-ranking');
  list.replaceChildren();
  if (!processes.length) {
    const empty = document.createElement('li');
    empty.className = 'ranking-empty';
    empty.textContent = 'Nenhum processo disponível nesta leitura.';
    list.append(empty);
    return;
  }
  const highest = Math.max(...processes.map(item => Number(item.ram_mb) || 0), 1);
  for (const [index, process] of processes.slice(0, 10).entries()) {
    const item = document.createElement('li');
    item.className = `ranking-item${index === 0 ? ' ranking-item-top' : ''}`;
    const rank = document.createElement('span');
    rank.className = 'ranking-position';
    rank.textContent = String(index + 1).padStart(2, '0');
    const app = document.createElement('span');
    app.className = 'ranking-app-icon';
    app.textContent = nomeAplicativo(process.nome).slice(0, 1).toUpperCase();
    const details = document.createElement('span');
    details.className = 'ranking-details';
    const name = document.createElement('span');
    name.className = 'ranking-name';
    name.textContent = nomeAplicativo(process.nome);
    name.title = nomeAplicativo(process.nome);
    const track = document.createElement('span');
    track.className = 'ranking-track';
    const fill = document.createElement('span');
    fill.className = 'ranking-fill';
    fill.style.width = `${Math.max(3, Number(process.ram_mb) / highest * 100)}%`;
    track.append(fill);
    details.append(name, track);
    const value = document.createElement('span');
    value.className = 'ranking-value';
    const amount = document.createElement('strong');
    amount.textContent = numberFormat.format(process.ram_mb);
    const unit = document.createElement('small');
    unit.textContent = `MB · ${percentFormat.format(process.percentual_total)}%`;
    value.append(amount, unit);
    item.append(rank, app, details, value);
    list.append(item);
  }
}
async function getJson(url) { const response = await fetch(url, { cache: 'no-store' }); if (!response.ok) throw new Error(`HTTP ${response.status} ao consultar ${url}`); return response.json(); }
async function getOptionalJson(url, fallback) {
  try { return await getJson(url); }
  catch (error) { console.warn(`Métrica opcional indisponível em ${url}:`, error); return fallback; }
}
async function atualizar() {
  const idServidor = window.CONFIG_SERVIDOR?.id;
  const query = idServidor ? `?id_servidor=${encodeURIComponent(idServidor)}` : '';
  try {
    const [records, processes, hourly] = await Promise.all([
      getJson(`/metricas/memoria${query}`),
      getOptionalJson(`/metricas/memoria/processos${query}`, []),
      getOptionalJson(`/metricas/memoria/por-hora${query}`, [])
    ]);
    if (!Array.isArray(records) || !records.length) throw new Error('Ainda não há histórico de memória no banco.');
    const latest = records[records.length - 1];
    const pressure = latest.pressao || null;
    const values = records.map(item => Number(item.ram_percentual)).filter(Number.isFinite);
    const total = Number(pressure?.ram_total_gb ?? latest.ram_total_gb);
    const usoPct = Number(pressure?.ram_percentual ?? latest.ram_percentual);
    const availablePct = Number(pressure?.ram_disponivel_percentual ?? (100 - usoPct));
    const available = Number(pressure?.ram_disponivel_gb ?? (total * availablePct / 100));
    const procList = Array.isArray(processes) ? processes : [];
    const trend = readTrend(values);
    const leader = procList[0];

    document.getElementById('maior-processo').textContent = nomeAplicativo(leader?.nome) || 'Indisponível';
    document.getElementById('maior-detalhe').textContent = leader ? `${numberFormat.format(leader.ram_mb)} MB · ${numberFormat.format(leader.percentual_total)}% da RAM` : 'Nenhum processo visível';
    setState('maior-estado', '', leader ? 'good' : 'neutral');
    document.getElementById('disponivel').textContent = `${gigabyteFormat.format(available)} GB`;
    document.getElementById('disponivel-percentual').textContent = `${numberFormat.format(availablePct)}% da RAM total (${numberFormat.format(total)} GB)`;
    const memState = availablePct < 10 ? ['Crítica', 'critical'] : availablePct < 20 ? ['Atenção', 'warning'] : ['Normal', 'good'];
    setState('disponivel-estado', memState[0], memState[1]);
    const pressureCard = document.getElementById('pressao-card');
    if (pressure) {
      pressureCard.className = `kpi-card pressure-card pressure-${pressure.nivel_codigo || 'baixa'}`;
      document.getElementById('pressao-nivel').textContent = pressure.nivel || 'Indisponível';
      document.getElementById('pressao-descricao').textContent = pressure.descricao || 'Descrição indisponível para esta leitura.';
      document.getElementById('pressao-uso').textContent = `${numberFormat.format(pressure.ram_percentual)}%`;
      document.getElementById('pressao-disponivel').textContent = `${gigabyteFormat.format(pressure.ram_disponivel_gb)} GB`;
      document.getElementById('pressao-swap').textContent = pressure.swap_percentual === null || pressure.swap_percentual === undefined
        ? 'Indisponível'
        : `${numberFormat.format(pressure.swap_percentual)}%`;
    } else {
      document.getElementById('pressao-nivel').textContent = 'Indisponível';
      document.getElementById('pressao-descricao').textContent = 'Reinicie o servidor para carregar a coleta de pressão.';
      document.getElementById('pressao-uso').textContent = '--%';
      document.getElementById('pressao-disponivel').textContent = '-- GB';
      document.getElementById('pressao-swap').textContent = '--%';
    }
    document.getElementById('tendencia').textContent = trend.name;
    document.getElementById('tendencia-detalhe').textContent = trend.detail;
    setState('tendencia-estado', '', trend.state);

    renderRanking(procList);
    const graphRecords = records.slice(-10);
    const lastGraphCapture = graphRecords.at(-1);
    const graphVersion = lastGraphCapture ? `${lastGraphCapture.horario}:${lastGraphCapture.ram_percentual}` : '';
    if (graphVersion !== stabilityChart.$captureVersion) {
      stabilityChart.$captureVersion = graphVersion;
      stabilityChart.data.labels = graphRecords.map(item => item.horario || '--:--');
      const graphValues = graphRecords.map(item => Number(item.ram_percentual));
      stabilityChart.data.datasets[0].data = graphValues;
      Object.assign(stabilityChart.options.scales.y, escalaUsoRam(graphValues));
      stabilityChart.update();
    }
    hourlyChart.data.labels = (Array.isArray(hourly) ? hourly : []).map(item => `${String(item.hora).padStart(2, '0')}:00`);
    hourlyChart.data.datasets[0].data = (Array.isArray(hourly) ? hourly : []).map(item => Number(item.ram_usada_gb));
    hourlyChart.data.datasets[1].data = (Array.isArray(hourly) ? hourly : []).map(item => Number(item.ram_disponivel_gb));
    hourlyChart.update();
    const stamp = latest.horario || new Date().toLocaleTimeString('pt-BR');
    document.getElementById('status').textContent = `Dados reais do banco e dos processos locais · última leitura ${stamp} · atualização a cada 3 segundos`;
  } catch (error) {
    document.getElementById('status').textContent = '';
    console.error('Falha ao atualizar o monitor de RAM:', error);
  }
}
atualizar();
setInterval(atualizar, 3000);
