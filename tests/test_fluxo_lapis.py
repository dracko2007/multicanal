"""Provas do núcleo, usando o exemplo dele: 1.000 lápis em várias plataformas."""
import threading

import pytest

from app import db as dbmod
from app import estoque as est
from app.adaptadores.simulado import AdaptadorSimulado
from app.sincronizacao import importar_pedidos, processar_fila

PLATAFORMAS = ["mercari", "yahoo", "rakuten", "qoo10", "amazon", "ebay"]


@pytest.fixture()
def conn(tmp_path):
    c = dbmod.iniciar(str(tmp_path / "teste.db"))
    yield c
    c.close()


@pytest.fixture()
def lapis(conn):
    """1.000 lápis, margem de segurança 20, anúncio em todas as plataformas."""
    produto = est.criar_produto(
        conn, sku="LAPIS-001", nome="Lápis (unidade)", estoque_fisico=1000,
        estoque_seguranca=20, estoque_minimo_pausa=10,
    )
    anuncios = {}
    for p in PLATAFORMAS:
        anuncios[p] = est.vincular_anuncio(conn, produto["produto_id"], p, f"AN-{p.upper()}-1")
    return produto, anuncios


def test_saldo_inicial_publica_com_margem(lapis):
    produto, _ = lapis
    assert produto["disponivel"] == 1000
    assert produto["publicavel"] == 980  # nunca publica os 100%


def test_venda_349_na_mercari_cai_para_651_e_sincroniza(conn, lapis):
    produto, _ = lapis
    pid = produto["produto_id"]
    est.registrar_pedido(conn, "mercari", "M-1", [{"produto_id": pid, "quantidade": 349}])
    s = est.saldo(conn, pid)
    assert s["disponivel"] == 651          # o exemplo dele, número por número
    assert s["publicavel"] == 631          # 651 - 20 de segurança

    # A fila tem que mandar 631 para as OUTRAS 5 plataformas (não p/ a Mercari)
    pendentes = conn.execute(
        "SELECT a.plataforma, s.quantidade FROM sincronizacoes s"
        " JOIN anuncios a ON a.id = s.anuncio_id WHERE s.status = 'pendente' AND s.quantidade = 631"
    ).fetchall()
    destinos = {r["plataforma"] for r in pendentes}
    assert destinos == {"yahoo", "rakuten", "qoo10", "amazon", "ebay"}


def test_venda_700_depois_dos_349_e_bloqueada(conn, lapis):
    """349 + 700 = 1.049 > 1.000: a segunda venda é o oversell e tem que travar."""
    produto, _ = lapis
    pid = produto["produto_id"]
    est.registrar_pedido(conn, "mercari", "M-1", [{"produto_id": pid, "quantidade": 349}])
    with pytest.raises(est.EstoqueInsuficiente):
        est.registrar_pedido(conn, "rakuten", "R-1", [{"produto_id": pid, "quantidade": 700}])
    # Nada vazou: saldo continua 651 e nenhum pedido fantasma ficou gravado
    assert est.saldo(conn, pid)["disponivel"] == 651
    assert conn.execute("SELECT COUNT(*) c FROM pedidos").fetchone()["c"] == 1


def test_pedido_repetido_nao_baixa_duas_vezes(conn, lapis):
    produto, _ = lapis
    pid = produto["produto_id"]
    r1 = est.registrar_pedido(conn, "amazon", "A-1", [{"produto_id": pid, "quantidade": 10}])
    r2 = est.registrar_pedido(conn, "amazon", "A-1", [{"produto_id": pid, "quantidade": 10}])
    assert r1["repetido"] is False and r2["repetido"] is True
    assert est.saldo(conn, pid)["disponivel"] == 990


def test_pedido_sem_pagamento_nao_reserva(conn, lapis):
    produto, _ = lapis
    pid = produto["produto_id"]
    est.registrar_pedido(conn, "qoo10", "Q-1", [{"produto_id": pid, "quantidade": 50}],
                         status_pagamento="aguardando")
    assert est.saldo(conn, pid)["disponivel"] == 1000


def test_cancelamento_estorna_e_envio_baixa_do_fisico(conn, lapis):
    produto, _ = lapis
    pid = produto["produto_id"]
    p1 = est.registrar_pedido(conn, "ebay", "E-1", [{"produto_id": pid, "quantidade": 100}])
    assert est.saldo(conn, pid)["disponivel"] == 900
    est.cancelar_pedido(conn, p1["id"])
    assert est.saldo(conn, pid)["disponivel"] == 1000  # estorno devolveu

    p2 = est.registrar_pedido(conn, "ebay", "E-2", [{"produto_id": pid, "quantidade": 100}])
    est.confirmar_envio(conn, p2["id"], rastreio="JP123456789")
    s = est.saldo(conn, pid)
    assert s["estoque_fisico"] == 900 and s["estoque_reservado"] == 0


def test_estoque_baixo_pausa_os_outros_anuncios(conn, lapis):
    produto, _ = lapis
    pid = produto["produto_id"]
    # Compra quase tudo: publicável cai para 5 (<= mínimo de pausa = 10)
    est.registrar_pedido(conn, "amazon", "A-9", [{"produto_id": pid, "quantidade": 975}])
    tipos = conn.execute(
        "SELECT DISTINCT tipo FROM sincronizacoes WHERE tipo = 'pausar'"
    ).fetchall()
    assert tipos, "com estoque baixo, a fila devia mandar PAUSAR os outros anúncios"


def test_corrida_duas_vendas_ao_mesmo_tempo(tmp_path):
    """Duas threads vendendo em 'paralelo': 600 + 600 com estoque 1.000.
    Só uma pode passar; a soma vendida nunca passa do físico."""
    caminho = str(tmp_path / "corrida.db")
    c0 = dbmod.iniciar(caminho)
    produto = est.criar_produto(c0, sku="LAPIS-001", nome="Lápis", estoque_fisico=1000)
    pid = produto["produto_id"]
    c0.close()

    resultados = []

    def vender(plataforma, ext_id):
        c = dbmod.conectar(caminho)
        try:
            est.registrar_pedido(c, plataforma, ext_id, [{"produto_id": pid, "quantidade": 600}])
            resultados.append("ok")
        except est.EstoqueInsuficiente:
            resultados.append("bloqueado")
        finally:
            c.close()

    threads = [threading.Thread(target=vender, args=(p, f"{p}-1")) for p in ("mercari", "rakuten")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert sorted(resultados) == ["bloqueado", "ok"]
    c = dbmod.conectar(caminho)
    assert est.saldo(c, pid)["disponivel"] == 400
    c.close()


def test_fluxo_completo_com_adaptadores_simulados(conn, lapis):
    """Venda entra pelo polling da Mercari simulada e o estoque novo chega
    publicado nas outras plataformas simuladas."""
    produto, _ = lapis
    pid = produto["produto_id"]
    adaptadores = {p: AdaptadorSimulado(p) for p in PLATAFORMAS}
    mapa = {f"AN-{p.upper()}-1": pid for p in PLATAFORMAS}

    # Publicação inicial: todas recebem o publicável (980)
    processar_fila(conn, adaptadores)
    assert adaptadores["rakuten"].estoque_publicado["AN-RAKUTEN-1"] == 980

    # Vende 349 na Mercari
    adaptadores["mercari"].simular_venda("M-100", "AN-MERCARI-1", 349)
    r = importar_pedidos(conn, "mercari", adaptadores["mercari"], mapa)
    assert r["registrados"] == 1
    processar_fila(conn, adaptadores)

    # Todas as outras agora mostram 631
    for p in ("yahoo", "rakuten", "qoo10", "amazon", "ebay"):
        assert adaptadores[p].estoque_publicado[f"AN-{p.upper()}-1"] == 631, p
    assert est.saldo(conn, pid)["disponivel"] == 651
