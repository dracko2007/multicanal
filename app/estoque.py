"""Núcleo do estoque central.

Regras (ver PROJETO.md, seção 2):
1. O estoque mora só aqui. Plataforma nenhuma é dona do número.
2. publicavel = fisico - reservado - seguranca  (nunca publica 100%)
3. Baixa atômica: toda venda roda dentro de BEGIN IMMEDIATE, conferindo e
   baixando na mesma transação travada. Venda que passa do disponível é
   recusada (OVERSOLD) em vez de deixar o saldo negativo.
"""
import sqlite3

from . import db as dbmod


class EstoqueInsuficiente(Exception):
    """A venda passaria do estoque real disponível (o oversell que o sistema existe para impedir)."""

    def __init__(self, sku: str, disponivel: int, pedido_qtd: int):
        super().__init__(
            f"OVERSOLD bloqueado: SKU {sku} tem {disponivel} disponível, pedido pede {pedido_qtd}"
        )
        self.sku = sku
        self.disponivel = disponivel
        self.pedido_qtd = pedido_qtd


def _saldos(row: sqlite3.Row) -> dict:
    disponivel = row["estoque_fisico"] - row["estoque_reservado"]
    publicavel = max(0, disponivel - row["estoque_seguranca"])
    return {
        "produto_id": row["id"],
        "sku": row["sku"],
        "nome": row["nome"],
        "estoque_fisico": row["estoque_fisico"],
        "estoque_reservado": row["estoque_reservado"],
        "estoque_seguranca": row["estoque_seguranca"],
        "disponivel": disponivel,
        "publicavel": publicavel,
    }


def criar_produto(conn, sku: str, nome: str, estoque_fisico: int,
                  estoque_seguranca: int = 0, estoque_minimo_pausa: int = 0) -> dict:
    cur = conn.execute(
        "INSERT INTO produtos (sku, nome, estoque_fisico, estoque_seguranca, estoque_minimo_pausa)"
        " VALUES (?, ?, ?, ?, ?)",
        (sku, nome, estoque_fisico, estoque_seguranca, estoque_minimo_pausa),
    )
    produto_id = cur.lastrowid
    if estoque_fisico > 0:
        conn.execute(
            "INSERT INTO movimentos_estoque (produto_id, tipo, quantidade, saldo_disponivel_apos, origem)"
            " VALUES (?, 'entrada', ?, ?, 'estoque inicial')",
            (produto_id, estoque_fisico, estoque_fisico),
        )
    return saldo(conn, produto_id)


def registrar_entrada(conn, produto_id: int, quantidade: int, origem: str = "entrada manual") -> dict:
    """Reposicao de estoque: soma no fisico, registra o movimento (o 'entra'
    do painel) e agenda a sincronizacao do saldo novo para as plataformas."""
    if quantidade <= 0:
        raise ValueError("quantidade da entrada tem que ser maior que zero")
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute("SELECT * FROM produtos WHERE id = ?", (produto_id,)).fetchone()
        if row is None:
            raise LookupError(f"produto {produto_id} não existe")
        conn.execute(
            "UPDATE produtos SET estoque_fisico = estoque_fisico + ? WHERE id = ?",
            (quantidade, produto_id),
        )
        novo = saldo(conn, produto_id)
        conn.execute(
            "INSERT INTO movimentos_estoque (produto_id, tipo, quantidade, saldo_disponivel_apos, origem)"
            " VALUES (?, 'entrada', ?, ?, ?)",
            (produto_id, quantidade, novo["disponivel"], origem),
        )
        _agendar_sincronizacao(conn, produto_id, novo)
        conn.execute("COMMIT")
        return novo
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise


def listar_movimentos(conn, produto_id: int | None = None, limite: int = 200) -> list[dict]:
    """Historico completo de entradas e saidas, mais recente primeiro.
    E isto que alimenta a tela 'o que entra e o que sai' do painel."""
    if produto_id is not None:
        rows = conn.execute(
            "SELECT m.*, p.sku, p.nome FROM movimentos_estoque m"
            " JOIN produtos p ON p.id = m.produto_id"
            " WHERE m.produto_id = ? ORDER BY m.id DESC LIMIT ?",
            (produto_id, limite),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT m.*, p.sku, p.nome FROM movimentos_estoque m"
            " JOIN produtos p ON p.id = m.produto_id ORDER BY m.id DESC LIMIT ?",
            (limite,),
        ).fetchall()
    return [dict(r) for r in rows]


def saldo(conn, produto_id: int) -> dict:
    row = conn.execute("SELECT * FROM produtos WHERE id = ?", (produto_id,)).fetchone()
    if row is None:
        raise LookupError(f"produto {produto_id} não existe")
    return _saldos(row)


def vincular_anuncio(conn, produto_id: int, plataforma: str,
                     anuncio_externo_id: str, preco_centavos: int | None = None) -> dict:
    cur = conn.execute(
        "INSERT INTO anuncios (produto_id, plataforma, anuncio_externo_id, preco_centavos)"
        " VALUES (?, ?, ?, ?)",
        (produto_id, plataforma, anuncio_externo_id, preco_centavos),
    )
    anuncio_id = cur.lastrowid
    # Ao vincular, já agenda a primeira publicação do estoque publicável.
    s = saldo(conn, produto_id)
    conn.execute(
        "INSERT INTO sincronizacoes (anuncio_id, tipo, quantidade) VALUES (?, 'atualizar', ?)",
        (anuncio_id, s["publicavel"]),
    )
    row = conn.execute("SELECT * FROM anuncios WHERE id = ?", (anuncio_id,)).fetchone()
    return dict(row)


def _agendar_sincronizacao(conn, produto_id: int, saldos: dict, ignorar_anuncio_id: int | None = None):
    """Cria uma tarefa de sincronização para cada anúncio ativo do produto
    (menos o da plataforma que originou a venda, que já baixou lá)."""
    anuncios = conn.execute(
        "SELECT * FROM anuncios WHERE produto_id = ? AND ativo = 1", (produto_id,)
    ).fetchall()
    pausar = saldos["publicavel"] <= _minimo_pausa(conn, produto_id)
    for an in anuncios:
        if ignorar_anuncio_id is not None and an["id"] == ignorar_anuncio_id:
            continue
        if pausar:
            conn.execute(
                "INSERT INTO sincronizacoes (anuncio_id, tipo, quantidade) VALUES (?, 'pausar', 0)",
                (an["id"],),
            )
        else:
            conn.execute(
                "INSERT INTO sincronizacoes (anuncio_id, tipo, quantidade) VALUES (?, 'atualizar', ?)",
                (an["id"], saldos["publicavel"]),
            )


def _minimo_pausa(conn, produto_id: int) -> int:
    row = conn.execute(
        "SELECT estoque_minimo_pausa FROM produtos WHERE id = ?", (produto_id,)
    ).fetchone()
    return row["estoque_minimo_pausa"] if row else 0


def registrar_pedido(conn, plataforma: str, pedido_externo_id: str,
                     itens: list[dict], status_pagamento: str = "pago",
                     endereco_entrega: str | None = None) -> dict:
    """Registra um pedido vindo de uma plataforma.

    - Idempotente: o mesmo (plataforma, pedido_externo_id) nunca baixa 2x;
      a segunda chamada devolve o pedido já registrado.
    - Só reserva estoque se o pagamento estiver confirmado ('pago').
    - Atômico: BEGIN IMMEDIATE trava o banco; confere e baixa na mesma transação.
    Retorna dict com 'repetido': True quando foi uma duplicata ignorada.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        existente = conn.execute(
            "SELECT * FROM pedidos WHERE plataforma = ? AND pedido_externo_id = ?",
            (plataforma, pedido_externo_id),
        ).fetchone()
        if existente:
            conn.execute("COMMIT")
            return {**dict(existente), "repetido": True}

        cur = conn.execute(
            "INSERT INTO pedidos (plataforma, pedido_externo_id, status_pagamento, endereco_entrega)"
            " VALUES (?, ?, ?, ?)",
            (plataforma, pedido_externo_id, status_pagamento, endereco_entrega),
        )
        pedido_id = cur.lastrowid

        anuncio_origem_id = None
        for item in itens:
            produto_id = item["produto_id"]
            qtd = int(item["quantidade"])
            row = conn.execute("SELECT * FROM produtos WHERE id = ?", (produto_id,)).fetchone()
            if row is None:
                raise LookupError(f"produto {produto_id} não existe")
            conn.execute(
                "INSERT INTO pedido_itens (pedido_id, produto_id, quantidade) VALUES (?, ?, ?)",
                (pedido_id, produto_id, qtd),
            )
            if status_pagamento == "pago":
                disponivel = row["estoque_fisico"] - row["estoque_reservado"]
                if qtd > disponivel:
                    raise EstoqueInsuficiente(row["sku"], disponivel, qtd)
                conn.execute(
                    "UPDATE produtos SET estoque_reservado = estoque_reservado + ? WHERE id = ?",
                    (qtd, produto_id),
                )
                novo = saldo(conn, produto_id)
                conn.execute(
                    "INSERT INTO movimentos_estoque (produto_id, tipo, quantidade, saldo_disponivel_apos, origem)"
                    " VALUES (?, 'reserva', ?, ?, ?)",
                    (produto_id, qtd, novo["disponivel"], f"{plataforma}:{pedido_externo_id}"),
                )
                an = conn.execute(
                    "SELECT id FROM anuncios WHERE produto_id = ? AND plataforma = ?",
                    (produto_id, plataforma),
                ).fetchone()
                anuncio_origem_id = an["id"] if an else None
                _agendar_sincronizacao(conn, produto_id, novo, ignorar_anuncio_id=anuncio_origem_id)

        conn.execute("COMMIT")
        row = conn.execute("SELECT * FROM pedidos WHERE id = ?", (pedido_id,)).fetchone()
        return {**dict(row), "repetido": False}
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise


def cancelar_pedido(conn, pedido_id: int) -> dict:
    """Estorna a reserva de um pedido pago ainda não enviado e reagenda a
    sincronização com o saldo que voltou."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        ped = conn.execute("SELECT * FROM pedidos WHERE id = ?", (pedido_id,)).fetchone()
        if ped is None:
            raise LookupError(f"pedido {pedido_id} não existe")
        if ped["status_envio"] == "enviado":
            raise ValueError("pedido já enviado não pode ser cancelado")
        if ped["status_pagamento"] == "pago":
            itens = conn.execute(
                "SELECT * FROM pedido_itens WHERE pedido_id = ?", (pedido_id,)
            ).fetchall()
            for item in itens:
                conn.execute(
                    "UPDATE produtos SET estoque_reservado = estoque_reservado - ? WHERE id = ?",
                    (item["quantidade"], item["produto_id"]),
                )
                novo = saldo(conn, item["produto_id"])
                conn.execute(
                    "INSERT INTO movimentos_estoque (produto_id, tipo, quantidade, saldo_disponivel_apos, origem)"
                    " VALUES (?, 'estorno', ?, ?, ?)",
                    (item["produto_id"], item["quantidade"], novo["disponivel"],
                     f"cancelamento pedido {pedido_id}"),
                )
                _agendar_sincronizacao(conn, item["produto_id"], novo)
        conn.execute(
            "UPDATE pedidos SET status_pagamento = 'cancelado' WHERE id = ?", (pedido_id,)
        )
        conn.execute("COMMIT")
        return dict(conn.execute("SELECT * FROM pedidos WHERE id = ?", (pedido_id,)).fetchone())
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise


def confirmar_envio(conn, pedido_id: int, rastreio: str) -> dict:
    """Baixa definitiva: o reservado sai do físico."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        ped = conn.execute("SELECT * FROM pedidos WHERE id = ?", (pedido_id,)).fetchone()
        if ped is None:
            raise LookupError(f"pedido {pedido_id} não existe")
        itens = conn.execute(
            "SELECT * FROM pedido_itens WHERE pedido_id = ?", (pedido_id,)
        ).fetchall()
        for item in itens:
            conn.execute(
                "UPDATE produtos SET estoque_fisico = estoque_fisico - ?,"
                " estoque_reservado = estoque_reservado - ? WHERE id = ?",
                (item["quantidade"], item["quantidade"], item["produto_id"]),
            )
            novo = saldo(conn, item["produto_id"])
            conn.execute(
                "INSERT INTO movimentos_estoque (produto_id, tipo, quantidade, saldo_disponivel_apos, origem)"
                " VALUES (?, 'envio', ?, ?, ?)",
                (item["produto_id"], item["quantidade"], novo["disponivel"],
                 f"envio pedido {pedido_id}"),
            )
        conn.execute(
            "UPDATE pedidos SET status_envio = 'enviado', rastreio = ? WHERE id = ?",
            (rastreio, pedido_id),
        )
        conn.execute("COMMIT")
        return dict(conn.execute("SELECT * FROM pedidos WHERE id = ?", (pedido_id,)).fetchone())
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
