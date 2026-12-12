"""Robo dos pedidos: roda sem parar perguntando as plataformas ligadas
se tem venda nova, importa, baixa o estoque e sincroniza as outras.

Rodar uma vez (teste):   .venv/bin/python scripts/robo_pedidos.py --uma-vez
Rodar sem parar:         .venv/bin/python scripts/robo_pedidos.py
Intervalo:               variavel POLLING_SEGUNDOS (padrao 45)

Plataforma sem credencial no .env e pulada com aviso, nao trava o robo.
Quando uma API real for ligada, este robo e o webhook fazem o mesmo
trabalho por dois caminhos: o que um perder, o outro pega, e a
idempotencia do nucleo impede baixar duas vezes.
"""
import argparse
import os
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import automacao, db as dbmod  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--uma-vez", action="store_true", help="roda um ciclo e sai")
    args = ap.parse_args()
    intervalo = int(os.environ.get("POLLING_SEGUNDOS", "45"))

    adaptadores = {p: automacao.adaptador_real(p) for p in automacao.PLATAFORMAS}
    ligadas = [p for p, a in adaptadores.items() if a is not None]
    print(f"[{datetime.now():%H:%M:%S}] robo iniciado. Plataformas ligadas: "
          f"{ligadas or 'nenhuma (preencha o .env)'}", flush=True)

    while True:
        conn = dbmod.iniciar()
        try:
            r = automacao.ciclo_automacao(conn, adaptadores)
            print(f"[{datetime.now():%H:%M:%S}] ciclo: {r}", flush=True)
        finally:
            conn.close()
        if args.uma_vez:
            break
        time.sleep(intervalo)


if __name__ == "__main__":
    main()
