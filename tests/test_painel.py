"""Provas do que o painel consome: entrada, movimentos (entra/sai) e resumo."""
import pytest

from app import db as dbmod
from app import estoque as est


@pytest.fixture()
def conn(tmp_path):
    c = dbmod.iniciar(str(tmp_path / "painel.db"))
    yield c
    c.close()


def test_entrada_sobe_fisico_e_aparece_nos_movimentos(conn):
    p = est.criar_produto(conn, "LAPIS-001", "Lápis", 1000, estoque_seguranca=20)
    pid = p["produto_id"]
    novo = est.registrar_entrada(conn, pid, 500, origem="compra fornecedor X")
    assert novo["estoque_fisico"] == 1500
    assert novo["disponivel"] == 1500
    movs = est.listar_movimentos(conn, pid)
    # mais recente primeiro: a entrada de 500, depois a entrada inicial de 1000
    assert [m["quantidade"] for m in movs] == [500, 1000]
    assert all(m["tipo"] == "entrada" for m in movs)
    assert movs[0]["origem"] == "compra fornecedor X"


def test_movimentos_contam_a_historia_entra_e_sai(conn):
    p = est.criar_produto(conn, "LAPIS-001", "Lápis", 1000)
    pid = p["produto_id"]
    pedido = est.registrar_pedido(conn, "mercari", "M-1", [{"produto_id": pid, "quantidade": 349}])
    est.confirmar_envio(conn, pedido["id"], "JP999")
    tipos = [m["tipo"] for m in est.listar_movimentos(conn, pid)]
    # ordem cronologica inversa: envio, reserva (venda), entrada inicial
    assert tipos == ["envio", "reserva", "entrada"]
    saldos = [m["saldo_disponivel_apos"] for m in est.listar_movimentos(conn, pid)]
    assert saldos == [651, 651, 1000]
