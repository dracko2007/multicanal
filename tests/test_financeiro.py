"""Provas do dashboard de custo e lucro.

Conta de referencia (em centavos):
lapis custa 3.000 (¥30), vende a 10.000 (¥100), Mercari fica com 10%.
Venda de 349: receita 3.490.000, custo 1.047.000, taxa 349.000,
lucro 2.094.000, margem 60%.
"""
import pytest

from app import db as dbmod
from app import estoque as est


@pytest.fixture()
def conn(tmp_path):
    c = dbmod.iniciar(str(tmp_path / "fin.db"))
    yield c
    c.close()


@pytest.fixture()
def lapis(conn):
    p = est.criar_produto(conn, "LAPIS-001", "Lápis", 1000, custo_centavos=3000)
    est.vincular_anuncio(conn, p["produto_id"], "mercari", "AN-M-1", preco_centavos=10000)
    est.vincular_anuncio(conn, p["produto_id"], "rakuten", "AN-R-1", preco_centavos=11000)
    return p["produto_id"]


def test_lucro_da_venda_349_na_mercari(conn, lapis):
    est.registrar_pedido(conn, "mercari", "M-1", [{"produto_id": lapis, "quantidade": 349}])
    fin = est.relatorio_financeiro(conn)
    t = fin["total"]
    assert t["unidades"] == 349
    assert t["receita_centavos"] == 349 * 10000      # preco veio do anuncio
    assert t["custo_centavos"] == 349 * 3000
    assert t["taxas_centavos"] == 349000             # 10% da Mercari
    assert t["lucro_centavos"] == 2094000
    assert t["margem_percentual"] == 60.0
    assert fin["por_plataforma"][0]["plataforma"] == "mercari"


def test_preco_manual_vence_o_do_anuncio_e_taxa_e_por_plataforma(conn, lapis):
    # Rakuten: preco lancado na mao (¥120) e taxa padrao de 8%
    est.registrar_pedido(conn, "rakuten", "R-1", [{
        "produto_id": lapis, "quantidade": 10, "preco_unitario_centavos": 12000,
    }])
    fin = est.relatorio_financeiro(conn)
    t = fin["total"]
    assert t["receita_centavos"] == 120000
    assert t["taxas_centavos"] == 9600               # 8% de 120.000
    assert t["lucro_centavos"] == 120000 - 30000 - 9600


def test_venda_cancelada_nao_conta_e_taxa_editavel(conn, lapis):
    p1 = est.registrar_pedido(conn, "mercari", "M-1", [{"produto_id": lapis, "quantidade": 100}])
    est.cancelar_pedido(conn, p1["id"])
    assert est.relatorio_financeiro(conn)["total"].get("unidades", 0) == 0

    est.definir_taxa(conn, "mercari", 5.0)
    est.registrar_pedido(conn, "mercari", "M-2", [{"produto_id": lapis, "quantidade": 100}])
    t = est.relatorio_financeiro(conn)["total"]
    assert t["taxas_centavos"] == 50000              # 5% de 1.000.000
    # A venda antiga (cancelada) nao voltou: foto da taxa e por venda
    assert t["unidades"] == 100
