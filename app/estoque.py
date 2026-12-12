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
        "custo_centavos": row["custo_centavos"] if "custo_centavos" in row.keys() else 0,
        "estoque_fisico": row["estoque_fisico"],
        "estoque_reservado": row["estoque_reservado"],
        "estoque_seguranca": row["estoque_seguranca"],
        "disponivel": disponivel,
        "publicavel": publicavel,
    }


def criar_produto(conn, sku: str, nome: str, estoque_fisico: int,
                  estoque_seguranca: int = 0, estoque_minimo_pausa: int = 0,
                  custo_centavos: int = 0) -> dict:
    cur = conn.execute(
        "INSERT INTO produtos (sku, nome, estoque_fisico, estoque_seguranca, estoque_minimo_pausa, custo_centavos)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (sku, nome, estoque_fisico, estoque_seguranca, estoque_minimo_pausa, custo_centavos),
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


def _reservar_item(conn, plataforma: str, pedido_externo_id: str, produto_id: int, qtd: int):
    """Reserva atomica de um item: confere o disponivel, baixa e agenda a
    sincronizacao do saldo novo para as outras plataformas.
    Pre-condicao: estar dentro de uma transacao BEGIN IMMEDIATE."""
    row = conn.execute("SELECT * FROM produtos WHERE id = ?", (produto_id,)).fetchone()
    if row is None:
        raise LookupError(f"produto {produto_id} não existe")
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
    _agendar_sincronizacao(conn, produto_id, novo,
                           ignorar_anuncio_id=an["id"] if an else None)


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
            # Transicao que a automacao precisa: o pedido entrou como
            # 'aguardando' e a plataforma confirmou o pagamento depois.
            # Nesse caso ele NAO e uma duplicata: e a confirmacao, e a
            # reserva acontece agora.
            if existente["status_pagamento"] == "aguardando" and status_pagamento == "pago":
                itens_guardados = conn.execute(
                    "SELECT * FROM pedido_itens WHERE pedido_id = ?", (existente["id"],)
                ).fetchall()
                for item in itens_guardados:
                    _reservar_item(conn, plataforma, pedido_externo_id,
                                   item["produto_id"], item["quantidade"])
                conn.execute(
                    "UPDATE pedidos SET status_pagamento = 'pago' WHERE id = ?",
                    (existente["id"],),
                )
                conn.execute("COMMIT")
                row = conn.execute(
                    "SELECT * FROM pedidos WHERE id = ?", (existente["id"],)).fetchone()
                return {**dict(row), "repetido": False, "confirmado_agora": True}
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
            # Foto financeira da venda: preco, custo e taxa ficam gravados no
            # item, para o lucro historico nao mudar se o preco/custo mudar depois.
            preco = item.get("preco_unitario_centavos")
            if preco is None:
                an_preco = conn.execute(
                    "SELECT preco_centavos FROM anuncios WHERE produto_id = ? AND plataforma = ?",
                    (produto_id, plataforma),
                ).fetchone()
                preco = an_preco["preco_centavos"] if an_preco else None
            custo = row["custo_centavos"] if "custo_centavos" in row.keys() else 0
            taxa_pct = obter_taxa(conn, plataforma)
            taxa = round((preco or 0) * qtd * taxa_pct / 100)
            conn.execute(
                "INSERT INTO pedido_itens (pedido_id, produto_id, quantidade,"
                " preco_unitario_centavos, custo_unitario_centavos, taxa_centavos)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (pedido_id, produto_id, qtd, preco, custo, taxa),
            )
            if status_pagamento == "pago":
                _reservar_item(conn, plataforma, pedido_externo_id, produto_id, qtd)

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


# ---------------------------------------------------------------------------
# Financeiro: taxas por plataforma e relatorio de custo e lucro
# ---------------------------------------------------------------------------

def obter_taxa(conn, plataforma: str) -> float:
    row = conn.execute(
        "SELECT taxa_percentual FROM taxas_plataforma WHERE plataforma = ?", (plataforma,)
    ).fetchone()
    return float(row["taxa_percentual"]) if row else 0.0


def definir_taxa(conn, plataforma: str, taxa_percentual: float) -> dict:
    if not 0 <= taxa_percentual <= 100:
        raise ValueError("taxa tem que estar entre 0 e 100")
    conn.execute(
        "INSERT INTO taxas_plataforma (plataforma, taxa_percentual) VALUES (?, ?)"
        " ON CONFLICT(plataforma) DO UPDATE SET taxa_percentual = excluded.taxa_percentual",
        (plataforma, taxa_percentual),
    )
    return {"plataforma": plataforma, "taxa_percentual": taxa_percentual}


def listar_taxas(conn) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT * FROM taxas_plataforma ORDER BY plataforma").fetchall()]


def _linha_financeira(qtd: int, preco, custo, taxa) -> dict:
    receita = (preco or 0) * qtd
    custo_total = (custo or 0) * qtd
    lucro = receita - custo_total - (taxa or 0)
    return {
        "unidades": qtd,
        "receita_centavos": receita,
        "custo_centavos": custo_total,
        "taxas_centavos": taxa or 0,
        "lucro_centavos": lucro,
        "margem_percentual": round(lucro * 100 / receita, 1) if receita else 0.0,
    }


def _somar(destino: dict, linha: dict):
    for k in ("unidades", "receita_centavos", "custo_centavos", "taxas_centavos", "lucro_centavos"):
        destino[k] = destino.get(k, 0) + linha[k]


def _fechar(bloco: dict) -> dict:
    bloco["margem_percentual"] = (
        round(bloco["lucro_centavos"] * 100 / bloco["receita_centavos"], 1)
        if bloco.get("receita_centavos") else 0.0
    )
    return bloco


def relatorio_financeiro(conn) -> dict:
    """Custo e lucro das vendas pagas (canceladas nao contam).
    Quebra por plataforma e por produto. Valores em centavos."""
    rows = conn.execute(
        "SELECT pe.plataforma, pr.sku, pr.nome, i.quantidade,"
        " i.preco_unitario_centavos, i.custo_unitario_centavos, i.taxa_centavos"
        " FROM pedido_itens i"
        " JOIN pedidos pe ON pe.id = i.pedido_id"
        " JOIN produtos pr ON pr.id = i.produto_id"
        " WHERE pe.status_pagamento = 'pago'"
    ).fetchall()
    total: dict = {}
    por_plataforma: dict[str, dict] = {}
    por_produto: dict[str, dict] = {}
    for r in rows:
        linha = _linha_financeira(r["quantidade"], r["preco_unitario_centavos"],
                                  r["custo_unitario_centavos"], r["taxa_centavos"])
        _somar(total, linha)
        plat = por_plataforma.setdefault(r["plataforma"], {"plataforma": r["plataforma"]})
        _somar(plat, linha)
        prod = por_produto.setdefault(r["sku"], {"sku": r["sku"], "nome": r["nome"]})
        _somar(prod, linha)
    return {
        "total": _fechar(total),
        "por_plataforma": [_fechar(v) for v in sorted(
            por_plataforma.values(), key=lambda x: -x["receita_centavos"])],
        "por_produto": [_fechar(v) for v in sorted(
            por_produto.values(), key=lambda x: -x["receita_centavos"])],
        "taxas": listar_taxas(conn),
    }
