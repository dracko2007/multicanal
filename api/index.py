"""Entrada serverless da Vercel: expoe o mesmo app FastAPI sob /api.

Na Vercel o banco fica em /tmp (temporario, some entre implantacoes):
serve para abrir e testar o painel. O uso de verdade pede um banco
persistente (proximo passo: PostgreSQL hospedado).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.main import app  # noqa: E402,F401
