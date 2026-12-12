"""Demo do exemplo dele, ponta a ponta, sem nenhuma conta real:

1.000 lápis publicados em 6 plataformas simuladas → venda de 349 na
Mercari → todas as outras passam a mostrar 631 → tentativa de 700 na
Rakuten é bloqueada (349 + 700 = 1.049 > 1.000).

Rodar:  .venv/bin/python scripts/demo_lapis.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db as dbmod
from app import estoque as est
from app.adaptadores.simulado import AdaptadorSimulado
from app.sincronizacao import importar_pedidos, processar_fila

PLATAFORMAS = ["mercari", "yahoo", "rakuten", "qoo10", "amazon", "ebay"]


def main():
    db_arquivo = Path(__file__).resolve().parent.parent / "demo.db"
    db_arquivo.unlink(missing_ok=True)
    conn = dbmod.iniciar(str(db_arquivo))

    produto = est.criar_produto(
        conn, sku="LAPIS-001", nome="Lápis (unidade)", estoque_fisico=1000,
        estoque_seguranca=20, estoque_minimo_pausa=10,
    )
    pid = produto["produto_id"]
    adaptadores = {p: AdaptadorSimulado(p) for p in PLATAFORMAS}
    mapa = {}
    for p in PLATAFORMAS:
        anuncio = f"AN-{p.upper()}-1"
        est.vincular_anuncio(conn, pid, p, anuncio)
        mapa[anuncio] = pid

    processar_fila(conn, adaptadores)
    print("== Publicação inicial (físico 1000, segurança 20) ==")
    for p in PLATAFORMAS:
        print(f"  {p:8s} mostra {adaptadores[p].estoque_publicado[f'AN-{p.upper()}-1']}")

    print("\n== Venda: 349 lápis na Mercari ==")
    adaptadores["mercari"].simular_venda("M-100", "AN-MERCARI-1", 349)
    print(" ", importar_pedidos(conn, "mercari", adaptadores["mercari"], mapa))
    processar_fila(conn, adaptadores)
    s = est.saldo(conn, pid)
    print(f"  estoque central: disponível {s['disponivel']} | publicável {s['publicavel']}")
    for p in PLATAFORMAS:
        if p != "mercari":
            print(f"  {p:8s} agora mostra {adaptadores[p].estoque_publicado[f'AN-{p.upper()}-1']}")

    print("\n== Tentativa: 700 lápis na Rakuten (349 + 700 = 1.049 > 1.000) ==")
    adaptadores["rakuten"].simular_venda("R-200", "AN-RAKUTEN-1", 700)
    r = importar_pedidos(conn, "rakuten", adaptadores["rakuten"], mapa)
    print(f"  resultado: {r}")
    print(f"  estoque central continua: disponível {est.saldo(conn, pid)['disponivel']}  ← oversell impedido")

    db_arquivo.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
