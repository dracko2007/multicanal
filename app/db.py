"""Banco de dados (SQLite no MVP; o desenho em PROJETO.md prevê PostgreSQL
em produção — a lógica de baixa atômica é a mesma: transação que trava a
linha do produto antes de conferir o saldo).

SQLite entra no MVP porque roda em qualquer máquina sem instalar servidor.
A trava é obtida com BEGIN IMMEDIATE, que serializa as escritas: duas vendas
simultâneas do mesmo SKU nunca leem o mesmo saldo antigo.
"""
import os
import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS produtos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sku TEXT NOT NULL UNIQUE,
    nome TEXT NOT NULL,
    estoque_fisico INTEGER NOT NULL CHECK (estoque_fisico >= 0),
    estoque_reservado INTEGER NOT NULL DEFAULT 0 CHECK (estoque_reservado >= 0),
    estoque_seguranca INTEGER NOT NULL DEFAULT 0 CHECK (estoque_seguranca >= 0),
    estoque_minimo_pausa INTEGER NOT NULL DEFAULT 0,
    ativo INTEGER NOT NULL DEFAULT 1,
    criado_em TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS anuncios (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    produto_id INTEGER NOT NULL REFERENCES produtos(id),
    plataforma TEXT NOT NULL,
    anuncio_externo_id TEXT NOT NULL,
    preco_centavos INTEGER,
    ativo INTEGER NOT NULL DEFAULT 1,
    pausado INTEGER NOT NULL DEFAULT 0,
    ultimo_estoque_enviado INTEGER,
    UNIQUE (plataforma, anuncio_externo_id)
);

CREATE TABLE IF NOT EXISTS pedidos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plataforma TEXT NOT NULL,
    pedido_externo_id TEXT NOT NULL,
    status_pagamento TEXT NOT NULL DEFAULT 'aguardando',  -- aguardando|pago|cancelado
    status_envio TEXT NOT NULL DEFAULT 'pendente',        -- pendente|enviado
    endereco_entrega TEXT,
    rastreio TEXT,
    criado_em TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (plataforma, pedido_externo_id)  -- idempotência: mesmo pedido nunca entra 2x
);

CREATE TABLE IF NOT EXISTS pedido_itens (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    pedido_id INTEGER NOT NULL REFERENCES pedidos(id),
    produto_id INTEGER NOT NULL REFERENCES produtos(id),
    quantidade INTEGER NOT NULL CHECK (quantidade > 0)
);

CREATE TABLE IF NOT EXISTS movimentos_estoque (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    produto_id INTEGER NOT NULL REFERENCES produtos(id),
    tipo TEXT NOT NULL,  -- reserva|estorno|envio|entrada|ajuste
    quantidade INTEGER NOT NULL,
    saldo_disponivel_apos INTEGER NOT NULL,
    origem TEXT,
    criado_em TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS sincronizacoes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    anuncio_id INTEGER NOT NULL REFERENCES anuncios(id),
    tipo TEXT NOT NULL DEFAULT 'atualizar',  -- atualizar|pausar
    quantidade INTEGER,
    status TEXT NOT NULL DEFAULT 'pendente',  -- pendente|ok|falha
    tentativas INTEGER NOT NULL DEFAULT 0,
    erro TEXT,
    criado_em TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS taxas_plataforma (
    plataforma TEXT PRIMARY KEY,
    taxa_percentual REAL NOT NULL DEFAULT 0  -- taxa que a plataforma fica, em %
);
"""

# Colunas acrescentadas depois do primeiro esquema: (tabela, coluna, definicao)
MIGRACOES = [
    ("produtos", "custo_centavos", "INTEGER NOT NULL DEFAULT 0"),
    ("pedido_itens", "preco_unitario_centavos", "INTEGER"),
    ("pedido_itens", "custo_unitario_centavos", "INTEGER"),
    ("pedido_itens", "taxa_centavos", "INTEGER NOT NULL DEFAULT 0"),
]

# Taxas de partida, SO um ponto inicial editavel no painel: a taxa real
# depende da conta, do plano e da categoria em cada plataforma.
TAXAS_PADRAO = {
    "mercari": 10.0,
    "amazon": 15.0,
    "ebay": 13.0,
    "rakuten": 8.0,
    "yahoo": 8.0,
    "qoo10": 10.0,
}


def caminho_banco() -> str:
    if os.environ.get("ESTOQUE_DB"):
        return os.environ["ESTOQUE_DB"]
    if os.environ.get("VERCEL"):
        # Na Vercel o sistema de arquivos do projeto é só leitura; /tmp é o
        # único lugar gravável (e é temporário: serve p/ testar o painel,
        # não é o banco definitivo de produção).
        return "/tmp/estoque.db"
    return str(Path(__file__).resolve().parent.parent / "estoque.db")


def conectar(db_path: str | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path or caminho_banco(), timeout=30, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def iniciar(db_path: str | None = None) -> sqlite3.Connection:
    conn = conectar(db_path)
    conn.executescript(SCHEMA)
    for tabela, coluna, definicao in MIGRACOES:
        colunas = [r["name"] for r in conn.execute(f"PRAGMA table_info({tabela})").fetchall()]
        if coluna not in colunas:
            conn.execute(f"ALTER TABLE {tabela} ADD COLUMN {coluna} {definicao}")
    for plataforma, taxa in TAXAS_PADRAO.items():
        conn.execute(
            "INSERT OR IGNORE INTO taxas_plataforma (plataforma, taxa_percentual) VALUES (?, ?)",
            (plataforma, taxa),
        )
    return conn
