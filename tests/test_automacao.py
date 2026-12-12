"""Provas da automacao: a venda confirmada vira pedido sozinha."""
import pytest

from app import automacao, db as dbmod
from app import estoque as est
from app.adaptadores.simulado import AdaptadorSimulado

PLATAFORMAS = ["mercari", "yahoo", "rakuten", "qoo10", "amazon", "ebay"]


@pytest.fixture()
def cenario(tmp_path):
    conn = dbmod.iniciar(str(tmp_path / "auto.db"))
    p = est.criar_produto(conn, "LAPIS-001", "Lápis", 1000, estoque_seguranca=20)
    pid = p["produto_id"]
    adaptadores = {}
    for plat in PLATAFORMAS:
        est.vincular_anuncio(conn, pid, plat, f"AN-{plat.upper()}-1", preco_centavos=10000)
        adaptadores[plat] = AdaptadorSimulado(plat)
    automacao.ciclo_automacao(conn, adaptadores)  # publicacao inicial (980)
    yield conn, pid, adaptadores
    conn.close()


def test_venda_confirmada_entra_sozinha_e_sincroniza(cenario):
    conn, pid, adaptadores = cenario
    adaptadores["mercari"].simular_venda("M-1", "AN-MERCARI-1", 349)
    r = automacao.ciclo_automacao(conn, adaptadores)
    assert r["mercari"]["registrados"] == 1
    assert est.saldo(conn, pid)["disponivel"] == 651
    # O mesmo ciclo ja empurrou 631 para as outras, sem ninguem clicar
    for plat in ("yahoo", "rakuten", "qoo10", "amazon", "ebay"):
        assert adaptadores[plat].estoque_publicado[f"AN-{plat.upper()}-1"] == 631, plat
    # E o pedido esta na fila de envio do painel
    assert conn.execute("SELECT COUNT(*) c FROM pedidos WHERE status_envio='pendente'").fetchone()["c"] == 1


def test_ciclo_repetido_nao_baixa_duas_vezes(cenario):
    conn, pid, adaptadores = cenario
    adaptadores["rakuten"].simular_venda("R-1", "AN-RAKUTEN-1", 10)
    automacao.ciclo_automacao(conn, adaptadores)
    automacao.ciclo_automacao(conn, adaptadores)  # fila da plataforma ja esvaziou
    # Mesmo se a plataforma reenviar o mesmo pedido, a idempotencia segura:
    adaptadores["rakuten"].simular_venda("R-1", "AN-RAKUTEN-1", 10)
    r = automacao.ciclo_automacao(conn, adaptadores)
    assert r["rakuten"]["repetidos"] == 1
    assert est.saldo(conn, pid)["disponivel"] == 990


def test_pagamento_que_confirma_depois_reserva_na_confirmacao(cenario):
    conn, pid, adaptadores = cenario
    adaptadores["amazon"].simular_venda("A-1", "AN-AMAZON-1", 100, status_pagamento="aguardando")
    automacao.ciclo_automacao(conn, adaptadores)
    assert est.saldo(conn, pid)["disponivel"] == 1000  # aguardando: nao reservou

    adaptadores["amazon"].simular_venda("A-1", "AN-AMAZON-1", 100, status_pagamento="pago")
    automacao.ciclo_automacao(conn, adaptadores)
    assert est.saldo(conn, pid)["disponivel"] == 900   # confirmou: reservou agora


def test_webhook_cria_pedido_e_cancelamento_estorna(cenario):
    conn, pid, adaptadores = cenario
    r = automacao.processar_webhook(conn, "ebay", {
        "pedido_externo_id": "E-9", "anuncio_externo_id": "AN-EBAY-1",
        "quantidade": 40, "status_pagamento": "pago",
    })
    assert r["repetido"] is False
    assert est.saldo(conn, pid)["disponivel"] == 960

    automacao.processar_webhook(conn, "ebay", {
        "pedido_externo_id": "E-9", "quantidade": 40, "status_pagamento": "cancelado",
    })
    assert est.saldo(conn, pid)["disponivel"] == 1000  # estorno devolveu
