"""API central (FastAPI).

Rodar:  .venv/bin/uvicorn app.main:app --port 8000
Docs:   http://localhost:8000/docs

Os endpoints de pedido são a porta de entrada dos webhooks/polling das
plataformas: cada adaptador, ao detectar uma venda, chama a mesma lógica
de núcleo que está por trás de POST /pedidos.
"""
import os
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import db as dbmod
from . import estoque as est
from .adaptadores.simulado import AdaptadorSimulado
from .sincronizacao import processar_fila

app = FastAPI(title="Estoque Multicanal", version="0.1.0")

PAINEL_DIR = Path(__file__).resolve().parent.parent / "public"


def _semear_demo_se_preciso():
    """Na Vercel (ou com SEED_DEMO=1), o banco nasce vazio e temporario.
    Semeia o exemplo dos lapis so para o painel nao abrir em branco no teste.
    Nao roda no uso local normal."""
    if not (os.environ.get("VERCEL") or os.environ.get("SEED_DEMO")):
        return
    conn = dbmod.iniciar()
    try:
        if conn.execute("SELECT COUNT(*) c FROM produtos").fetchone()["c"] > 0:
            return
        p = est.criar_produto(conn, "LAPIS-001", "Lápis (exemplo)", 1000,
                              estoque_seguranca=20, estoque_minimo_pausa=10,
                              custo_centavos=3000)
        for plat in ("mercari", "yahoo", "rakuten", "qoo10", "amazon", "ebay"):
            est.vincular_anuncio(conn, p["produto_id"], plat, f"AN-{plat.upper()}-1",
                                 preco_centavos=10000)
    finally:
        conn.close()


@app.on_event("startup")
def _startup():
    _semear_demo_se_preciso()

# No MVP, as plataformas ligadas são simuladas (demo/teste sem conta real).
# Quando uma credencial real entrar, troca-se a entrada aqui pelo adaptador real.
ADAPTADORES: dict = {}


def _conn():
    return dbmod.iniciar()


class ProdutoIn(BaseModel):
    sku: str
    nome: str
    estoque_fisico: int = Field(ge=0)
    estoque_seguranca: int = Field(default=0, ge=0)
    estoque_minimo_pausa: int = Field(default=0, ge=0)
    custo_centavos: int = Field(default=0, ge=0)


class AnuncioIn(BaseModel):
    plataforma: str
    anuncio_externo_id: str
    preco_centavos: int | None = None


class ItemIn(BaseModel):
    produto_id: int
    quantidade: int = Field(gt=0)
    preco_unitario_centavos: int | None = Field(default=None, ge=0)


class PedidoIn(BaseModel):
    plataforma: str
    pedido_externo_id: str
    itens: list[ItemIn]
    status_pagamento: str = "pago"
    endereco_entrega: str | None = None


class EnvioIn(BaseModel):
    rastreio: str


class EntradaIn(BaseModel):
    quantidade: int = Field(gt=0)
    origem: str = "entrada manual"


@app.get("/saude")
def saude():
    return {"ok": True}


@app.post("/produtos", status_code=201)
def criar_produto(body: ProdutoIn):
    conn = _conn()
    try:
        return est.criar_produto(conn, **body.model_dump())
    except Exception as e:
        raise HTTPException(400, str(e)) from e


@app.get("/produtos")
def listar_produtos():
    conn = _conn()
    rows = conn.execute("SELECT id FROM produtos ORDER BY id").fetchall()
    return [est.saldo(conn, r["id"]) for r in rows]


@app.get("/produtos/{produto_id}/saldo")
def saldo_produto(produto_id: int):
    conn = _conn()
    try:
        return est.saldo(conn, produto_id)
    except LookupError as e:
        raise HTTPException(404, str(e)) from e


@app.post("/produtos/{produto_id}/anuncios", status_code=201)
def vincular_anuncio(produto_id: int, body: AnuncioIn):
    conn = _conn()
    try:
        return est.vincular_anuncio(conn, produto_id, **body.model_dump())
    except Exception as e:
        raise HTTPException(400, str(e)) from e


@app.post("/pedidos", status_code=201)
def registrar_pedido(body: PedidoIn):
    """Entrada de venda (webhook/polling/manual). Idempotente."""
    conn = _conn()
    try:
        return est.registrar_pedido(
            conn, body.plataforma, body.pedido_externo_id,
            itens=[i.model_dump() for i in body.itens],
            status_pagamento=body.status_pagamento,
            endereco_entrega=body.endereco_entrega,
        )
    except est.EstoqueInsuficiente as e:
        raise HTTPException(409, str(e)) from e
    except LookupError as e:
        raise HTTPException(404, str(e)) from e


@app.get("/pedidos")
def listar_pedidos():
    conn = _conn()
    return [dict(r) for r in conn.execute("SELECT * FROM pedidos ORDER BY id").fetchall()]


@app.post("/pedidos/{pedido_id}/cancelar")
def cancelar_pedido(pedido_id: int):
    conn = _conn()
    try:
        return est.cancelar_pedido(conn, pedido_id)
    except (LookupError, ValueError) as e:
        raise HTTPException(400, str(e)) from e


@app.post("/pedidos/{pedido_id}/enviar")
def confirmar_envio(pedido_id: int, body: EnvioIn):
    conn = _conn()
    try:
        return est.confirmar_envio(conn, pedido_id, body.rastreio)
    except LookupError as e:
        raise HTTPException(404, str(e)) from e


@app.get("/sincronizacoes")
def listar_sincronizacoes():
    conn = _conn()
    return [dict(r) for r in conn.execute(
        "SELECT s.*, a.plataforma, a.anuncio_externo_id FROM sincronizacoes s"
        " JOIN anuncios a ON a.id = s.anuncio_id ORDER BY s.id"
    ).fetchall()]


@app.post("/sincronizar")
def sincronizar():
    """Processa a fila pendente com os adaptadores ligados em ADAPTADORES."""
    conn = _conn()
    return processar_fila(conn, ADAPTADORES)


@app.post("/produtos/{produto_id}/entrada")
def registrar_entrada(produto_id: int, body: EntradaIn):
    conn = _conn()
    try:
        return est.registrar_entrada(conn, produto_id, body.quantidade, body.origem)
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.get("/movimentos")
def listar_movimentos(produto_id: int | None = None, limite: int = 200):
    """O que entra e o que sai: historico completo de movimentos."""
    conn = _conn()
    return est.listar_movimentos(conn, produto_id, limite)


@app.get("/anuncios")
def listar_anuncios():
    conn = _conn()
    return [dict(r) for r in conn.execute(
        "SELECT a.*, p.sku, p.nome FROM anuncios a JOIN produtos p ON p.id = a.produto_id"
        " ORDER BY a.plataforma, a.id"
    ).fetchall()]


@app.get("/resumo")
def resumo():
    """Numeros do topo do painel."""
    conn = _conn()
    produtos = [est.saldo(conn, r["id"]) for r in
                conn.execute("SELECT id FROM produtos").fetchall()]
    movimentos = conn.execute(
        "SELECT tipo, COALESCE(SUM(quantidade), 0) total FROM movimentos_estoque GROUP BY tipo"
    ).fetchall()
    por_tipo = {r["tipo"]: r["total"] for r in movimentos}
    return {
        "produtos": len(produtos),
        "estoque_fisico": sum(p["estoque_fisico"] for p in produtos),
        "estoque_reservado": sum(p["estoque_reservado"] for p in produtos),
        "disponivel": sum(p["disponivel"] for p in produtos),
        "publicavel": sum(p["publicavel"] for p in produtos),
        "pedidos": conn.execute("SELECT COUNT(*) c FROM pedidos").fetchone()["c"],
        "pedidos_pendentes_envio": conn.execute(
            "SELECT COUNT(*) c FROM pedidos WHERE status_envio = 'pendente'"
            " AND status_pagamento = 'pago'").fetchone()["c"],
        "sync_pendentes": conn.execute(
            "SELECT COUNT(*) c FROM sincronizacoes WHERE status = 'pendente'").fetchone()["c"],
        "sync_falhas": conn.execute(
            "SELECT COUNT(*) c FROM sincronizacoes WHERE status = 'falha'").fetchone()["c"],
        "total_entradas": por_tipo.get("entrada", 0),
        "total_reservas_vendas": por_tipo.get("reserva", 0),
        "total_enviado": por_tipo.get("envio", 0),
        "total_estornos": por_tipo.get("estorno", 0),
    }


class TaxaIn(BaseModel):
    taxa_percentual: float = Field(ge=0, le=100)


class WebhookIn(BaseModel):
    pedido_externo_id: str
    anuncio_externo_id: str | None = None
    produto_id: int | None = None
    quantidade: int = Field(gt=0)
    status_pagamento: str = "pago"
    preco_unitario_centavos: int | None = None
    endereco: str | None = None


@app.post("/webhooks/{plataforma}")
def receber_webhook(plataforma: str, body: WebhookIn,
                    x_webhook_segredo: str | None = Header(default=None)):
    """A plataforma avisa a venda na hora: o pedido entra sozinho,
    baixa o estoque e agenda a sincronizacao das outras.
    Se WEBHOOK_SEGREDO estiver definido no ambiente, o aviso tem que
    trazer o mesmo valor no cabecalho X-Webhook-Segredo."""
    import os

    segredo = os.environ.get("WEBHOOK_SEGREDO")
    if segredo and x_webhook_segredo != segredo:
        raise HTTPException(401, "segredo do webhook invalido")
    conn = _conn()
    try:
        from .automacao import processar_webhook

        return processar_webhook(conn, plataforma, body.model_dump())
    except est.EstoqueInsuficiente as e:
        raise HTTPException(409, str(e)) from e
    except LookupError as e:
        raise HTTPException(404, str(e)) from e


@app.get("/automacao/status")
def automacao_status():
    """Quais plataformas ja tem credencial ligada para o robo/webhook."""
    from .automacao import status_automacao

    return status_automacao()


@app.post("/automacao/ciclo")
def automacao_ciclo():
    """Roda um ciclo de automacao agora (o robo faz isso sem parar)."""
    from .automacao import adaptador_real, ciclo_automacao, PLATAFORMAS

    conn = _conn()
    adaptadores = {p: adaptador_real(p) for p in PLATAFORMAS}
    return ciclo_automacao(conn, adaptadores)


@app.get("/financeiro")
def financeiro():
    """Dashboard de custo e lucro: total, por plataforma e por produto."""
    conn = _conn()
    return est.relatorio_financeiro(conn)


@app.get("/taxas")
def listar_taxas():
    conn = _conn()
    return est.listar_taxas(conn)


@app.put("/taxas/{plataforma}")
def definir_taxa(plataforma: str, body: TaxaIn):
    conn = _conn()
    try:
        return est.definir_taxa(conn, plataforma, body.taxa_percentual)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.get("/")
def raiz():
    return RedirectResponse(url="/painel/")


if PAINEL_DIR.exists():
    app.mount("/painel", StaticFiles(directory=str(PAINEL_DIR), html=True), name="painel")
