(function () {
    const NODE_API_BASE = `http://${window.location.hostname}:3333/api-alertas`;

    function detectarContexto() {
        const params = new URLSearchParams(window.location.search);
        const servidorUrl = params.get("servidor");
        const path = window.location.pathname.toLowerCase();

        if (path.includes("cpu.html")) return { idServidor: Number(servidorUrl) || 6, recurso: "CPU" };
        if (path.includes("memoria.html")) return { idServidor: Number(servidorUrl) || 3, recurso: "RAM" };
        if (path.includes("disco.html")) return { idServidor: Number(servidorUrl) || 4, recurso: "Disco" };
        if (path.includes("rede.html")) return { idServidor: Number(servidorUrl) || 1, recurso: "Rede" };

        return { idServidor: Number(servidorUrl) || 6, recurso: "" };
    }

    function atualizarTela(limpou = false) {
        if (typeof buscarAlertasCpu === "function") {
            buscarAlertasCpu();
            return;
        }
        if (typeof window.atualizarAlertasIndividuais === "function") {
            window.atualizarAlertasIndividuais();
            return;
        }
        if (typeof carregarDados === "function") {
            carregarDados();
            return;
        }
        if (typeof atualizarTudo === "function") {
            atualizarTudo();
            return;
        }
        if (typeof carregarAlertas === "function") {
            carregarAlertas();
            return;
        }

        const tbody = document.getElementById("alerts-body")
            || document.getElementById("tabelaAlertas")
            || document.getElementById("recentAlerts")
            || document.getElementById("tabelaAlertasCpu")
            || document.getElementById("tabelaAlertasRede");

        if (tbody && limpou) {
            const cols = tbody.id === "alerts-body" ? 5 : 3;
            tbody.innerHTML = `<tr><td colspan="${cols}" class="alerts-empty">Nenhum alerta recente</td></tr>`;
            const contador = document.getElementById("alerts-count")
                || document.getElementById("contadorAlertas")
                || document.getElementById("alertCount");
            if (contador) contador.textContent = "0";
        }
    }

    window.limparAlertasDashboard = async function () {
        const { idServidor, recurso } = detectarContexto();
        const label = recurso ? `de ${recurso} (Servidor ${idServidor})` : `do Servidor ${idServidor}`;

        if (!confirm(`Deseja limpar todo o histórico de alertas ${label}?`)) {
            return;
        }

        const query = recurso ? `?recurso=${encodeURIComponent(recurso)}` : "";

        try {
            const resp = await fetch(`${NODE_API_BASE}/servidor/${idServidor}${query}`, {
                method: "DELETE"
            });

            if (!resp.ok) {
                throw new Error(`HTTP ${resp.status}`);
            }

            if (typeof window.limparAlertasLocaisRede === "function") {
                window.limparAlertasLocaisRede();
            }

            atualizarTela(true);
        } catch (erro) {
            console.error("Erro ao limpar alertas:", erro);
            alert("Não foi possível limpar os alertas. Verifique se o servidor Node.js (porta 3333) está ativo.");
        }
    };

    window.registrarAlertaManual = async function () {
        const { idServidor, recurso } = detectarContexto();

        try {
            const resp = await fetch(`${NODE_API_BASE}`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    idServidor,
                    nivel: "ATENCAO",
                    recurso
                })
            });

            if (!resp.ok) {
                throw new Error(`HTTP ${resp.status}`);
            }

            if (typeof window.adicionarAlertaLocalRede === "function") {
                window.adicionarAlertaLocalRede("ATENCAO", "Alerta manual de teste", "Manual");
            }

            atualizarTela(false);
        } catch (erro) {
            console.error("Erro ao registrar alerta de teste:", erro);
            alert("Não foi possível registrar o alerta de teste. Verifique se o Node.js (porta 3333) está ativo.");
        }
    };

    window.alterarNivelAlerta = async function (idAlerta, novoNivel) {
        try {
            const resp = await fetch(`${NODE_API_BASE}/${idAlerta}`, {
                method: "PUT",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ nivel: novoNivel })
            });

            if (!resp.ok) {
                throw new Error(`HTTP ${resp.status}`);
            }

            atualizarTela(false);
        } catch (erro) {
            console.error("Erro ao atualizar alerta:", erro);
        }
    };

    window.excluirAlertaIndividual = async function (idAlerta) {
        try {
            const resp = await fetch(`${NODE_API_BASE}/${idAlerta}`, {
                method: "DELETE"
            });

            if (!resp.ok) {
                throw new Error(`HTTP ${resp.status}`);
            }

            atualizarTela(false);
        } catch (erro) {
            console.error("Erro ao excluir alerta:", erro);
        }
    };
})();