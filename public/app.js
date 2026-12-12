"use strict";

// Endereco da API: configurado na tela (localStorage) ou, padrao,
// o mesmo endereco do painel (a API responde na raiz, local e na Vercel).
function apiBase() {
  const salvo = localStorage.getItem("estoque_api_base");
  if (salvo !== null) return salvo.replace(/\/$/, "");
  return "";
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

function yen(centavos) {
  return "¥" + Math.round((centavos || 0) / 100).toLocaleString("ja-JP");
}

let ANUNCIOS = [];

const ROTULO_MOV = { entrada: "ENTRADA", reserva: "VENDA", envio: "ENVIO", estorno: "ESTORNO", ajuste: "AJUSTE" };

async function carregar() {
  const status = document.getElementById("status-conexao");
  try {
    const [resumo, produtos, anuncios, movimentos, pedidos, syncs, fin] = await Promise.all([
      api("/resumo"), api("/produtos"), api("/anuncios"),
      api("/movimentos?limite=100"), api("/pedidos"), api("/sincronizacoes"),
      api("/financeiro"),
    ]);
    ANUNCIOS = anuncios;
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

    const t = fin.total;
    document.getElementById("f-receita").textContent = yen(t.receita_centavos);
    document.getElementById("f-custo").textContent = yen(t.custo_centavos);
    document.getElementById("f-taxas").textContent = yen(t.taxas_centavos);
    const lucroEl = document.getElementById("f-lucro");
    lucroEl.textContent = yen(t.lucro_centavos);
    lucroEl.className = t.lucro_centavos < 0 ? "laranja" : "verde";
    document.getElementById("f-margem").textContent = (t.margem_percentual || 0) + "%";
    document.getElementById("f-unidades").textContent = t.unidades || 0;

    document.getElementById("tb-fin-plataforma").innerHTML = fin.por_plataforma.length ? fin.por_plataforma.map(x => `
      <tr><td><b>${x.plataforma}</b></td><td>${x.unidades}</td><td>${yen(x.receita_centavos)}</td>
      <td>${yen(x.custo_centavos)}</td><td>${yen(x.taxas_centavos)}</td>
      <td><b>${yen(x.lucro_centavos)}</b></td><td>${x.margem_percentual}%</td></tr>`).join("")
      : '<tr><td colspan="7">nenhuma venda ainda</td></tr>';

    document.getElementById("tb-fin-produto").innerHTML = fin.por_produto.length ? fin.por_produto.map(x => `
      <tr><td>${x.sku}</td><td>${x.nome}</td><td>${x.unidades}</td><td>${yen(x.receita_centavos)}</td>
      <td>${yen(x.custo_centavos)}</td><td>${yen(x.taxas_centavos)}</td>
      <td><b>${yen(x.lucro_centavos)}</b></td><td>${x.margem_percentual}%</td></tr>`).join("")
      : '<tr><td colspan="8">nenhuma venda ainda</td></tr>';

    document.getElementById("taxas").innerHTML = fin.taxas.map(x => `
      <div class="chip taxa-chip"><b>${x.plataforma}</b>
        <input type="number" min="0" max="100" step="0.1" value="${x.taxa_percentual}" id="taxa-${x.plataforma}"> %
        <button type="button" class="secundario" data-taxa="${x.plataforma}">Salvar</button>
      </div>`).join("");

    document.getElementById("tb-produtos").innerHTML = produtos.length ? produtos.map(p => `
      <tr><td>${p.sku}</td><td>${p.nome}</td><td>${yen(p.custo_centavos)}</td><td>${p.estoque_fisico}</td>
      <td>${p.estoque_reservado}</td><td><b>${p.disponivel}</b></td>
      <td>${p.estoque_seguranca}</td><td>${p.publicavel}</td></tr>`).join("")
      : '<tr><td colspan="8">nenhum produto cadastrado</td></tr>';

    document.getElementById("anuncios").innerHTML = anuncios.length ? anuncios.map(a => `
      <div class="chip"><b>${a.plataforma}</b> · ${a.sku} · anuncio ${a.anuncio_externo_id} ·
      ${a.preco_centavos ? "preco " + yen(a.preco_centavos) + " · " : ""}estoque enviado: <b>${a.ultimo_estoque_enviado === null ? "ainda nao" : a.ultimo_estoque_enviado}</b>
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
  const d = numeros(dadosForm(ev.target), ["estoque_fisico", "estoque_seguranca", "estoque_minimo_pausa", "custo_yen"]);
  d.custo_centavos = Math.round((d.custo_yen || 0) * 100);
  delete d.custo_yen;
  try { await api("/produtos", { method: "POST", body: JSON.stringify(d) }); alerta("Produto cadastrado.", "ok"); ev.target.reset(); carregar(); }
  catch (e) { alerta(e.message, "erro"); }
});

document.getElementById("form-entrada").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const d = numeros(dadosForm(ev.target), ["produto_id", "quantidade"]);
  try { await api(`/produtos/${d.produto_id}/entrada`, { method: "POST", body: JSON.stringify({ quantidade: d.quantidade, origem: d.origem }) }); alerta("Entrada registrada.", "ok"); ev.target.reset(); carregar(); }
  catch (e) { alerta(e.message, "erro"); }
});

function preencherPrecoVenda() {
  const form = document.getElementById("form-venda");
  const plat = form.querySelector('[name="plataforma"]').value;
  const pid = Number(form.querySelector('[name="produto_id"]').value);
  const an = ANUNCIOS.find(a => a.plataforma === plat && a.produto_id === pid && a.preco_centavos);
  document.getElementById("venda-preco").value = an ? Math.round(an.preco_centavos / 100) : "";
}
document.getElementById("form-venda").querySelector('[name="plataforma"]').addEventListener("change", preencherPrecoVenda);
document.getElementById("sel-venda-produto").addEventListener("change", preencherPrecoVenda);

document.getElementById("form-venda").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const d = numeros(dadosForm(ev.target), ["produto_id", "quantidade", "preco_yen"]);
  const item = { produto_id: d.produto_id, quantidade: d.quantidade };
  if (d.preco_yen) item.preco_unitario_centavos = Math.round(d.preco_yen * 100);
  const corpo = {
    plataforma: d.plataforma,
    pedido_externo_id: "MANUAL-" + Date.now(),
    itens: [item],
    status_pagamento: "pago",
  };
  try { await api("/pedidos", { method: "POST", body: JSON.stringify(corpo) }); alerta("Venda registrada e estoque baixado.", "ok"); ev.target.reset(); carregar(); }
  catch (e) { alerta(e.message, "erro"); }
});

document.getElementById("form-anuncio").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const d = numeros(dadosForm(ev.target), ["produto_id", "preco_yen"]);
  if (d.preco_yen) d.preco_centavos = Math.round(d.preco_yen * 100);
  delete d.preco_yen;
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

document.getElementById("taxas").addEventListener("click", async (ev) => {
  const btn = ev.target.closest("[data-taxa]");
  if (!btn) return;
  const plat = btn.dataset.taxa;
  const valor = Number(document.getElementById("taxa-" + plat).value);
  try { await api("/taxas/" + plat, { method: "PUT", body: JSON.stringify({ taxa_percentual: valor }) }); alerta("Taxa da " + plat + " atualizada para " + valor + "%. Vale para as vendas novas.", "ok"); }
  catch (e) { alerta(e.message, "erro"); }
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

async function carregarAutomacao() {
  try {
    const lista = await api("/automacao/status");
    document.getElementById("automacao-status").innerHTML = lista.map(x => `
      <div class="chip"><b>${x.plataforma}</b>: ${x.ligada
        ? '<span class="verde"><b>ligada, importa sozinha</b></span>'
        : "sem credencial (manual por enquanto)"}</div>`).join("");
  } catch (e) { /* servidor antigo sem automacao: a aba segue sem o bloco */ }
}
document.getElementById("btn-ciclo").addEventListener("click", async () => {
  try { const r = await api("/automacao/ciclo", { method: "POST" }); alerta("Ciclo rodado: " + JSON.stringify(r), "ok"); carregar(); }
  catch (e) { alerta(e.message, "erro"); }
});

carregar();
carregarAutomacao();
setInterval(carregar, 15000);
setInterval(carregarAutomacao, 60000);

// ===== Abas da coluna esquerda =====
const TITULOS_ABA = {
  dashboard: "Dashboard",
  produtos: "Produtos",
  movimentos: "Entradas e saidas",
  vendas: "Vendas e pedidos",
  anuncios: "Anuncios e sincronizacao",
  config: "Configuracao",
};
function mostrarAba(nome) {
  if (!TITULOS_ABA[nome]) nome = "dashboard";
  document.querySelectorAll(".pagina").forEach(p => p.classList.toggle("ativa", p.id === "aba-" + nome));
  document.querySelectorAll(".sidebar nav button").forEach(b => b.classList.toggle("ativo", b.dataset.aba === nome));
  document.getElementById("titulo-aba").textContent = TITULOS_ABA[nome];
  if (location.hash !== "#" + nome) history.replaceState(null, "", "#" + nome);
}
document.querySelectorAll(".sidebar nav button").forEach(b =>
  b.addEventListener("click", () => mostrarAba(b.dataset.aba)));
mostrarAba((location.hash || "#dashboard").slice(1));
