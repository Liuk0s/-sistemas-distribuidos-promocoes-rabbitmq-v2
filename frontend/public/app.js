// Frontend do sistema. Conversa com o Gateway (Python) via REST e SSE.

var API = window.GATEWAY_URL || "http://localhost:5000";

// identificador do cliente, guardado no navegador
var clientId = localStorage.getItem("client_id");
if (!clientId) {
  clientId = "cli-" + Math.random().toString(36).slice(2, 10);
  localStorage.setItem("client_id", clientId);
}

// controle de duplicatas no feed (o historico pode chegar de novo ao reconectar)
var vistos = {};

// ---------- abas ----------
var abas = document.querySelectorAll(".aba");
for (var i = 0; i < abas.length; i++) {
  abas[i].addEventListener("click", function () {
    for (var j = 0; j < abas.length; j++) abas[j].classList.remove("ativa");
    var paineis = document.querySelectorAll(".painel");
    for (var j = 0; j < paineis.length; j++) paineis[j].classList.add("oculto");
    this.classList.add("ativa");
    document.getElementById(this.dataset.alvo).classList.remove("oculto");
  });
}

// ---------- promocoes ----------
function carregarPromocoes() {
  fetch(API + "/api/promocoes")
    .then(function (r) { return r.json(); })
    .then(mostrarPromocoes)
    .catch(function (e) { console.error(e); });
}

function mostrarPromocoes(lista) {
  var alvo = document.getElementById("lista-promocoes");
  if (!lista || lista.length === 0) {
    alvo.innerHTML = '<p class="vazio">Nenhuma promoção ainda.</p>';
    return;
  }

  // hot deals primeiro
  lista.sort(function (a, b) {
    if (b.hot_deal && !a.hot_deal) {
        return 1;     // b é Hot Deal e a não é -> b vem primeiro
    }
    if (!b.hot_deal && a.hot_deal) {
        return -1;    // a é Hot Deal e b não é -> a vem primeiro
    }
    return 0;         // ambos são Hot ou ambos não são -> mantém a ordem original
  });

  alvo.innerHTML = "";
  
  for (var i = 0; i < lista.length; i++) {
    var p = lista[i];
    
    // Cria o elemento div
    var div = document.createElement("div");
    
    // Define a classe do card (com ou sem "hot")
    if (p.hot_deal) {
        div.className = "promo hot";
    } else {
        div.className = "promo";
    }

    // Monta o conteúdo HTML
    var html = "";

    // Etiqueta HOT DEAL
    if (p.hot_deal) {
        html += '<span class="etiqueta-hot">HOT DEAL</span>';
    }

    html += '<span class="categoria">' + esc(p.categoria) + "</span>";
    html += "<h4>" + esc(p.titulo) + "</h4>";

    // Descrição (só adiciona se existir)
    if (p.descricao) {
        html += '<p class="descricao">' + esc(p.descricao) + "</p>";
    }

    // Preço
    var precoExibido = p.preco || "-";   // se preco for vazio/falso, usa "-"
    html += '<div class="preco">R$ ' + esc(precoExibido) + "</div>";

    // Ações (votos + score)
    var scoreExibido = p.score || 0;     // se score não existir, usa 0
    html += '<div class="acoes">' +
        '<button class="vota-sim">+1</button>' +
        '<button class="vota-nao">-1</button>' +
        '<span class="score">score: ' + scoreExibido + "</span></div>";

    // Coloca o HTML dentro da div
    div.innerHTML = html;

    // Adiciona os eventos de clique nos botões
    div.querySelector(".vota-sim").addEventListener("click", fazVoto(p.id, "positivo"));
    div.querySelector(".vota-nao").addEventListener("click", fazVoto(p.id, "negativo"));

    // Adiciona o card na lista da tela
    alvo.appendChild(div);
  }
}

function fazVoto(id, voto) {
  return function () {
    fetch(API + "/api/promocoes/" + id + "/voto", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ voto: voto }),
    }).then(function () {
      setTimeout(carregarPromocoes, 500);
    });
  };
}

document.getElementById("btn-atualizar").addEventListener("click", carregarPromocoes);

// ---------- interesses ----------
function carregarInteresses() {
  fetch(API + "/api/interesses/" + clientId)
    .then(function (r) { return r.json(); })
    .then(mostrarInteresses);
}

function mostrarInteresses(lista) {
  var alvo = document.getElementById("chips-interesses");
  alvo.innerHTML = "";
  if (!lista || lista.length === 0) {
    alvo.innerHTML = '<p class="vazio">Nenhuma categoria seguida.</p>';
    return;
  }
  for (var i = 0; i < lista.length; i++) {
    var cat = lista[i];
    var chip = document.createElement("span");
    chip.className = "chip";
    chip.innerHTML = esc(cat) + " <button>x</button>";
    chip.querySelector("button").addEventListener("click", fazCancelar(cat));
    alvo.appendChild(chip);
  }
}

function fazCancelar(cat) {
  return function () {
    fetch(API + "/api/interesses", {
      method: "DELETE",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ client_id: clientId, categoria: cat }),
    }).then(carregarInteresses);
  };
}

document.getElementById("btn-seguir").addEventListener("click", function () {
  var input = document.getElementById("input-categoria");
  var cat = input.value.trim().toLowerCase();
  if (!cat) return;

  fetch(API + "/api/interesses", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ client_id: clientId, categoria: cat }),
  }).then(carregarInteresses);
  input.value = "";
});

// ---------- cadastro (loja) ----------
document.getElementById("btn-cadastrar").addEventListener("click", function () {
  var feedback = document.getElementById("loja-feedback");
  var dados = {
    titulo: pega("loja-titulo"),
    descricao: pega("loja-descricao"),
    categoria: pega("loja-categoria"),
    preco: pega("loja-preco"),
    email: pega("loja-email"),
  };

  if (!dados.titulo || !dados.categoria) {
    feedback.className = "erro";
    feedback.textContent = "Título e categoria são obrigatórios.";
    return;
  }

  fetch(API + "/api/promocoes", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(dados),
  }).then(function (r) {
    if (r.ok) {
      feedback.className = "ok";
      feedback.textContent = "Promoção enviada para validação.";

      var campos = ["loja-titulo", "loja-descricao", "loja-categoria", "loja-preco", "loja-email"];

      for (var i = 0; i < campos.length; i++) {
        document.getElementById(campos[i]).value = "";
      }

      setTimeout(carregarPromocoes, 1000);

    } else {
      feedback.className = "erro";
      feedback.textContent = "Erro ao cadastrar.";
    }
  });
});

// ---------- SSE ----------
function conectarSSE() {
  var fonte = new EventSource(API + "/api/stream/" + clientId);
  var status = document.getElementById("status-sse");

  fonte.onopen = function () {
    status.className = "status on";
    status.textContent = "SSE conectado";
  };

  fonte.onmessage = function (ev) {
  var dado;
  try {
    dado = JSON.parse(ev.data);
  } catch (e) {
    return;
  }

  if (dado.tipo === "conectado") {
    return;   // handshake inicial, sem conteúdo útil
  }

  if (dado.tipo === "ranking") {
    carregarPromocoes();   // só o score mudou, não entra no feed
    return;
  }

  if (dado.tipo === "nova_promocao") {
    adicionarNotificacao(dado);
    if (!dado.historico) carregarPromocoes();
    return;
  }

  if (dado.tipo === "hot_deal") {
    adicionarNotificacao(dado);
    if (!dado.historico) carregarPromocoes();
    return;
  }
};

  fonte.onerror = function () {
    status.className = "status off";
    status.textContent = "SSE reconectando...";
  };
}

function adicionarNotificacao(dado) {
  // evita duplicar quando o historico e reenviado
  var chave = dado.promocao_id + ":" + dado.tipo + ":" + dado.ts;
  if (vistos[chave])
    return;
  vistos[chave] = true;

  var alvo = document.getElementById("feed-sse");
  var vazio = alvo.querySelector(".vazio");
  if (vazio) vazio.remove();

  var quando;
  if (dado.ts) {
    quando = new Date(dado.ts);
  } else {
    quando = new Date();
  }

  var div = document.createElement("div");
  
  if (dado.tipo === "hot_deal") {
    div.className = "notificacao hot";
  } else {
    div.className = "notificacao";
  }

  var texto;
  if (dado.tipo === "hot_deal") {
    texto = "<b>HOT DEAL:</b> " + esc(dado.titulo) + " (score " + dado.score + ")";
  } else {
    texto = "<b>Nova promoção:</b> " + esc(dado.titulo);
  }
  div.innerHTML = texto +
    '<div class="hora">' + esc(dado.categoria) + " - " +
    quando.toLocaleTimeString("pt-BR") + "</div>";

  alvo.prepend(div);
}

// ---------- utilitarios ----------
function pega(id) {
  return document.getElementById(id).value.trim();
}

function esc(t) {
  var d = document.createElement("div");
  if (t == null) {
    d.textContent = "";
  } else {
    d.textContent = t;
  }
  return d.innerHTML;
}

// ---------- inicio ----------
carregarPromocoes();
carregarInteresses();
conectarSSE();
