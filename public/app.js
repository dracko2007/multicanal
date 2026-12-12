"use strict";

// Endereco da API: configurado na tela (localStorage) ou, padrao,
// '/api' quando o painel esta na Vercel e '' quando esta no servidor local.
function apiBase() {
  const salvo = localStorage.getItem("estoque_api_base");
  if (salvo !== null) return salvo.replace(/\/$/, "");
  return location.hostname.includes("vercel") ? "/api" : "";
}

async function api(caminho, opcoes) {
  const r = await fetch(apiBase() + caminho, {
    headers: { "Content-Type": "application/json" },
    ...opcoes,
  });
  if (!r.ok) {
    let msg = "HTTP " + r.status;
    try { const j = await r.json(); msg = j.detail || msg; } catch (e) { /* mantem msg */ }
    throw new Error(msg);
  }
  return r.json();
}

function alerta(msg, tipo) {
  const el = document.getElementById("alerta");
  el.textContent = msg;
  el.className = "alerta " + (tipo || "");
  el.hidden = false;
  if (tipo === "ok") setTimeout(() => { el.hidden = true; }, 4000);
}

function fmtData(s) {
  if (!s) return "";
  return s.replace("T", " ").slice(0, 16);
}

const ROTULO_MOV = { entrada: "ENTRADA", reserva: "VENDA", envio: "ENVIO", estorno: "ESTORNO", ajuste: "AJUSTE" };

async function carregar() {
  const status = document.getElementById("status-conexao");
  try {
    const [resumo, produtos, anuncios, movimentos, pedidos, syncs] = await Promise.all([
      api("/resumo"), api("/produtos"), api("/anuncios"),
      api("/movimentos?limite=100"), api("/pedidos"), api("/sincronizacoes"),
    ]);
    status.textContent = "conectado";
    status.className = "badge ok";

    document.getElementById("r-produtos").textContent = resumo.produtos;
    document.getElementById("r-fisico").textContent = resumo.estoque_fisico;
    document.getElementById("r-reservado").textContent = resumo.estoque_reservado;
    document.getElementById("r-disponivel").textContent = resumo.disponivel;
    document.getElementById("r-publicavel").textContent = resumo.publicavel;
    document.getElementById("r-pendentes").textContent = resumo.pedidos_pendentes_envio;
    document.getElementById("r-entrou").textContent = resumo.total_entradas;
    document.getElementById("r-vendido").textContent = resumo.total_reservas_vendas;
    document.getElementById("r-enviado").textContent = resumo.total_enviado;
    const falhas = document.getElementById("r-falhas");
    falhas.textContent = resumo.sync_falhas;
    falhas.className = resumo.sync_falhas > 0 ? "laranja" : "";

    document.getElementById("tb-produtos").innerHTML = produtos.length ? produtos.map(p => `
      <tr><td>${p.sku}</td><td>${p.nome}</td><td>${p.estoque_fisico}</td>
      <td>${p.estoque_reservado}</td><td><b>${p.disponivel}</b></td>
      <td>${p.estoque_seguranca}</td><td>${p.publicavel}</td></tr>`).join("")
      : '<tr><td colspan="7">nenhum produto cadastrado</td></tr>';

    document.getElementById("anuncios").innerHTML = anuncios.length ? anuncios.map(a => `
      <div class="chip"><b>${a.plataforma}</b> · ${a.sku} · anuncio ${a.anuncio_externo_id} ·
      estoque enviado: <b>${a.ultimo_estoque_enviado === null ? "ainda nao" : a.ultimo_estoque_enviado}</b>
      ${a.pausado ? ' · <span class="pausado">PAUSADO</span>' : ""}</div>`).join("")
      : '<span class="dica">nenhum anuncio vinculado</span>';

    document.getElementById("tb-movimentos").innerHTML = movimentos.length ? movimentos.map(m => {
      const sai = m.tipo === "reserva" || m.tipo === "envio";
      return `<tr><td>${fmtData(m.criado_em)}</td><td>${m.sku}</td>
        <td><span class="mov ${m.tipo}">${ROTULO_MOV[m.tipo] || m.tipo}</span></td>
        <td class="qtd ${sai ? "neg" : "pos"}">${sai ? "-" : "+"}${m.quantidade}</td>
        <td>${m.saldo_disponivel_apos}</td><td>${m.origem || ""}</td></tr>`;
    }).join("") : '<tr><td colspan="6">nenhum movimento ainda</td></tr>';

    document.getElementById("tb-pedidos").innerHTML = pedidos.length ? pedidos.map(p => `
      <tr><td>${fmtData(p.criado_em)}</td><td>${p.plataforma}</td><td>${p.pedido_externo_id}</td>
      <td>${p.status_pagamento}</td><td>${p.status_envio}</td><td>${p.rastreio || ""}</td>
      <td>${p.status_envio === "pendente" && p.status_pagamento === "pago" ? `
        <button class="secundario" data-enviar="${p.id}">Marcar enviado</button>
        <button class="perigo" data-cancelar="${p.id}">Cancelar</button>` : ""}</td></tr>`).join("")
      : '<tr><td colspan="7">nenhum pedido ainda</td></tr>';

    document.getElementById("tb-sync").innerHTML = syncs.length ? syncs.slice(-50).reverse().map(s => `
      <tr><td>${fmtData(s.criado_em)}</td><td>${s.plataforma}</td><td>${s.anuncio_externo_id}</td>
      <td>${s.tipo}</td><td>${s.quantidade === null ? "" : s.quantidade}</td>
      <td>${s.status}</td><td>${s.erro || ""}</td></tr>`).join("")
      : '<tr><td colspan="7">nada por aqui</td></tr>';

    const opcoes = produtos.map(p => `<option value="${p.produto_id}">${p.sku} · ${p.nome} (disp. ${p.disponivel})</option>`).join("");
    for (const id of ["sel-entrada-produto", "sel-venda-produto", "sel-anuncio-produto"]) {
      const sel = document.getElementById(id);
      const atual = sel.value;
      sel.innerHTML = opcoes;
      if (atual) sel.value = atual;
    }
  } catch (e) {
    status.textContent = "sem conexao com o servidor";
    status.className = "badge erro";
    alerta("Nao consegui falar com o servidor do estoque (" + e.message + "). Confira o endereco na Configuracao, no fim da pagina.", "erro");
  }
}

function dadosForm(form) {
  const d = {};
  new FormData(form).forEach((v, k) => { d[k] = v; });
  return d;
}

function numeros(obj, campos) {
  for (const c of campos) if (obj[c] !== "" && obj[c] !== undefined) obj[c] = Number(obj[c]);
  return obj;
}

document.getElementById("form-produto").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const d = numeros(dadosForm(ev.target), ["estoque_fisico", "estoque_seguranca", "estoque_minimo_pausa"]);
  try { await api("/produtos", { method: "POST", body: JSON.stringify(d) }); alerta("Produto cadastrado.", "ok"); ev.target.reset(); carregar(); }
  catch (e) { alerta(e.message, "erro"); }
});

document.getElementById("form-entrada").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const d = numeros(dadosForm(ev.target), ["produto_id", "quantidade"]);
  try { await api(`/produtos/${d.produto_id}/entrada`, { method: "POST", body: JSON.stringify({ quantidade: d.quantidade, origem: d.origem }) }); alerta("Entrada registrada.", "ok"); ev.target.reset(); carregar(); }
  catch (e) { alerta(e.message, "erro"); }
});

document.getElementById("form-venda").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const d = numeros(dadosForm(ev.target), ["produto_id", "quantidade"]);
  const corpo = {
    plataforma: d.plataforma,
    pedido_externo_id: "MANUAL-" + Date.now(),
    itens: [{ produto_id: d.produto_id, quantidade: d.quantidade }],
    status_pagamento: "pago",
  };
  try { await api("/pedidos", { method: "POST", body: JSON.stringify(corpo) }); alerta("Venda registrada e estoque baixado.", "ok"); ev.target.reset(); carregar(); }
  catch (e) { alerta(e.message, "erro"); }
});

document.getElementById("form-anuncio").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const d = numeros(dadosForm(ev.target), ["produto_id", "preco_centavos"]);
  if (d.preco_centavos === "") delete d.preco_centavos;
  const pid = d.produto_id; delete d.produto_id;
  try { await api(`/produtos/${pid}/anuncios`, { method: "POST", body: JSON.stringify(d) }); alerta("Anuncio vinculado.", "ok"); ev.target.reset(); carregar(); }
  catch (e) { alerta(e.message, "erro"); }
});

document.getElementById("tb-pedidos").addEventListener("click", async (ev) => {
  const btnEnviar = ev.target.closest("[data-enviar]");
  const btnCancelar = ev.target.closest("[data-cancelar]");
  if (btnEnviar) {
    const rastreio = prompt("Codigo de rastreio do envio:");
    if (!rastreio) return;
    try { await api(`/pedidos/${btnEnviar.dataset.enviar}/enviar`, { method: "POST", body: JSON.stringify({ rastreio }) }); alerta("Envio confirmado.", "ok"); carregar(); }
    catch (e) { alerta(e.message, "erro"); }
  }
  if (btnCancelar) {
    if (!confirm("Cancelar este pedido? A reserva volta para o estoque.")) return;
    try { await api(`/pedidos/${btnCancelar.dataset.cancelar}/cancelar`, { method: "POST" }); alerta("Pedido cancelado e estoque estornado.", "ok"); carregar(); }
    catch (e) { alerta(e.message, "erro"); }
  }
});

document.getElementById("btn-atualizar").addEventListener("click", carregar);
document.getElementById("btn-sincronizar").addEventListener("click", async () => {
  try { const r = await api("/sincronizar", { method: "POST" }); alerta("Sincronizacao processada: " + JSON.stringify(r), "ok"); carregar(); }
  catch (e) { alerta(e.message, "erro"); }
});

const cfg = document.getElementById("cfg-api");
cfg.value = localStorage.getItem("estoque_api_base") || "";
document.getElementById("btn-salvar-cfg").addEventListener("click", () => {
  localStorage.setItem("estoque_api_base", cfg.value.trim());
  alerta("Endereco salvo. Recarregando...", "ok");
  carregar();
});

carregar();
setInterval(carregar, 15000);
