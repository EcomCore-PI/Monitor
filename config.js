const parametros = new URLSearchParams(window.location.search);
const idUrl = parseInt(parametros.get('servidor') || parametros.get('id_servidor'), 10);
const nomeUrl = parametros.get('nome');
const cargoUrl = parametros.get('cargo');

if (Number.isInteger(idUrl) && idUrl > 0) {
    sessionStorage.setItem('SERVIDOR_LOGIN', idUrl);
}
if (nomeUrl) {
    sessionStorage.setItem('NOME_USUARIO', nomeUrl);
}
if (cargoUrl) {
    sessionStorage.setItem('CARGO_USUARIO', cargoUrl.trim().toLowerCase());
}

const idSessao = parseInt(sessionStorage.getItem('SERVIDOR_LOGIN'), 10);
const idAtivo = Number.isInteger(idSessao) && idSessao > 0 ? idSessao : null;
const cargoAtivo = (sessionStorage.getItem('CARGO_USUARIO') || 'analista').trim().toLowerCase();

window.CONFIG_SERVIDOR = {
    id: idAtivo,
    cargo: cargoAtivo
};

const SERVIDORES_POR_ROTA = {
    'cpu.html': 6,
    'memoria.html': 3,
    'disco.html': 4,
    'rede.html': 1,
    'financeiro.html': 5
};

function obterRotaIndividualAnalista() {
    const nome = (sessionStorage.getItem('NOME_USUARIO') || '').trim().toLowerCase();
    if (nome.includes('joão') || nome.includes('joao')) {
        return '/Individuais/JoãoMiguel/memoria.html?servidor=3';
    }
    if (nome.includes('ana')) {
        return '/Individuais/Ana-Clara/disco.html?servidor=4';
    }
    if (nome.includes('matheus')) {
        return '/Individuais/Matheus/rede.html?servidor=1';
    }
    return '/Individuais/Marco/cpu.html?servidor=6';
}

// Controle de acesso por perfil na URL
(function protegerRotasPorCargo() {
    const caminho = window.location.pathname.toLowerCase();
    const ehDashboardGeral = caminho === '/' || caminho.endsWith('/index.html');
    const ehFinanceiro = caminho.endsWith('/financeiro.html');

    if (cargoAtivo === 'gestor') {
        const permitidoGestor = ehDashboardGeral || ehFinanceiro;
        if (!permitidoGestor) {
            window.location.replace('/index.html');
        }
    } else if (cargoAtivo === 'analista') {
        // Analista não acessa a Dashboard Geral (index.html) nem o Financeiro (financeiro.html)
        if (ehDashboardGeral || ehFinanceiro) {
            window.location.replace(obterRotaIndividualAnalista());
        }
    }
})();

function executarLogout() {
    sessionStorage.clear();
    localStorage.clear();

    const destinoLogin = `${window.location.protocol}//${window.location.hostname}/login.html`;
    window.location.replace(destinoLogin);
}

window.logout = executarLogout;

document.addEventListener('DOMContentLoaded', () => {
    // Sobrescreve qualquer function logout() { window.history.back(); } declarada nos HTMLs individuais
    window.logout = executarLogout;

    const nomeSalvo = sessionStorage.getItem('NOME_USUARIO');
    if (nomeSalvo) {
        const elNome = document.getElementById('nomeAnalista') || document.querySelector('.user-name');
        if (elNome) elNome.textContent = nomeSalvo;
    }

    document.querySelectorAll('.nav-menu .nav-item').forEach((item) => {
        const texto = item.textContent.toLowerCase();
        let destino = null;
        let restritoAnalista = false;
        let restritoGestor = false;

        if (texto.includes('cpu')) {
            destino = '/Individuais/Marco/cpu.html?servidor=6';
            restritoAnalista = true;
        } else if (texto.includes('memória') || texto.includes('memoria')) {
            destino = '/Individuais/JoãoMiguel/memoria.html?servidor=3';
            restritoAnalista = true;
        } else if (texto.includes('disco')) {
            destino = '/Individuais/Ana-Clara/disco.html?servidor=4';
            restritoAnalista = true;
        } else if (texto.includes('rede')) {
            destino = '/Individuais/Matheus/rede.html?servidor=1';
            restritoAnalista = true;
        } else if (texto.includes('financeiro')) {
            destino = '/Individuais/Isabelle/financeiro.html?servidor=5';
            restritoGestor = true;
        } else if (texto.includes('dashboard')) {
            destino = '/index.html';
            restritoGestor = true;
        }

        // Gestor vê apenas Dashboard Geral e Financeiro
        if (cargoAtivo === 'gestor' && restritoAnalista) {
            item.style.display = 'none';
            return;
        }

        // Analista vê apenas as dashboards individuais técnicas (oculta Dashboard Geral e Financeiro)
        if (cargoAtivo === 'analista' && restritoGestor) {
            item.style.display = 'none';
            return;
        }

        if (destino) {
            item.onclick = () => {
                window.location.href = destino;
            };
        }
    });

    document.querySelectorAll('.btn-logout').forEach((btn) => {
        btn.removeAttribute('onclick');
        btn.addEventListener('click', (event) => {
            event.preventDefault();
            executarLogout();
        });
    });
});