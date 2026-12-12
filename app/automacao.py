"""Automacao dos pedidos: e aqui que a venda confirmada vira pedido sozinha.

Duas portas de entrada, o mesmo destino (registrar_pedido, idempotente):
1. Webhook: a plataforma avisa na hora (segundos) -> POST /webhooks/{plataforma}
2. Polling: o robo (scripts/robo_pedidos.py) pergunta a cada ciclo para
   cada plataforma "tem pedido novo?" -> pega o que o webhook perder e
   tambem as mudancas de status (pagamento confirmado depois, cancelamento).

Depois de importar, o mesmo ciclo processa a fila de sincronizacao:
o estoque novo vai para todas as outras plataformas sem ninguem clicar.
"""
import os

from . import estoque as est
from .adaptadores import reais
from .sincronizacao import importar_pedidos, processar_fila

PLATAFORMAS = ["mercari", "yahoo", "rakuten", "qoo10", "amazon", "ebay"]

_CLASSES = {
    "amazon": reais.Amazon,
    "ebay": reais.Ebay,
    "rakuten": reais.Rakuten,
    "yahoo": reais.YahooShopping,
    "qoo10": reais.Qoo10,
    "mercari": reais.Mercari,
}


def adaptador_real(plataforma: str):
    """Devolve o adaptador real se as credenciais da plataforma estiverem
    no ambiente; None se ainda nao foram ligadas. Nunca expoe os valores."""
    cls = _CLASSES.get(plataforma)
    if cls is None:
        return None
    if any(not os.environ.get(e) for e in cls.envs):
        return None
    return cls()


def status_automacao() -> list[dict]:
    """Para o painel: quais plataformas ja tem credencial ligada."""
    resultado = []
    for p in PLATAFORMAS:
        cls = _CLASSES[p]
        faltando = [e for e in cls.envs if not os.environ.get(e)]
        resultado.append({
            "plataforma": p,
            "ligada": not faltando,
            "faltam_credenciais": faltando,
        })
    return resultado


def mapa_anuncios_do_banco(conn) -> dict:
    """{anuncio_externo_id: produto_id} a partir dos anuncios vinculados."""
    return {
        r["anuncio_externo_id"]: r["produto_id"]
        for r in conn.execute("SELECT anuncio_externo_id, produto_id FROM anuncios").fetchall()
    }


def ciclo_automacao(conn, adaptadores: dict) -> dict:
    """Um ciclo completo: importa pedidos novos de cada adaptador ligado e
    processa a fila de sincronizacao. Plataforma sem adaptador e pulada;
    erro de uma nao derruba as outras."""
    mapa = mapa_anuncios_do_banco(conn)
    resultado = {}
    for plataforma, adaptador in adaptadores.items():
        if adaptador is None:
            resultado[plataforma] = {"pulada": "sem credencial ligada"}
            continue
        try:
            resultado[plataforma] = importar_pedidos(conn, plataforma, adaptador, mapa)
        except Exception as e:  # noqa: BLE001
            resultado[plataforma] = {"erro": str(e)}
    try:
        resultado["_sincronizacao"] = processar_fila(conn, adaptadores)
    except Exception as e:  # noqa: BLE001
        resultado["_sincronizacao"] = {"erro": str(e)}
    return resultado


def processar_webhook(conn, plataforma: str, dados: dict) -> dict:
    """Um aviso de venda vindo da plataforma. Formato esperado:
    {pedido_externo_id, anuncio_externo_id (ou produto_id), quantidade,
     status_pagamento, preco_unitario_centavos (opcional), endereco (opcional)}
    Cancelamento tambem chega por aqui: status_pagamento='cancelado'
    estorna a reserva de um pedido ja conhecido.
    """
    pedido_ext = str(dados["pedido_externo_id"])
    status = dados.get("status_pagamento", "pago")

    if status == "cancelado":
        row = conn.execute(
            "SELECT id FROM pedidos WHERE plataforma = ? AND pedido_externo_id = ?",
            (plataforma, pedido_ext),
        ).fetchone()
        if row is None:
            return {"acao": "cancelamento de pedido desconhecido, ignorado"}
        return {"acao": "cancelado", **est.cancelar_pedido(conn, row["id"])}

    produto_id = dados.get("produto_id")
    if produto_id is None:
        anuncio = dados.get("anuncio_externo_id")
        mapa = mapa_anuncios_do_banco(conn)
        produto_id = mapa.get(anuncio)
        if produto_id is None:
            raise LookupError(f"anuncio {anuncio} nao esta vinculado a nenhum produto")

    return est.registrar_pedido(
        conn, plataforma, pedido_ext,
        itens=[{
            "produto_id": int(produto_id),
            "quantidade": int(dados["quantidade"]),
            "preco_unitario_centavos": dados.get("preco_unitario_centavos"),
        }],
        status_pagamento=status,
        endereco_entrega=dados.get("endereco"),
    )
