"""Fila de sincronização: pega as tarefas pendentes geradas pelas vendas e
empurra o estoque novo para cada plataforma pelo seu adaptador.

Falha não trava o sistema: a tarefa fica marcada 'falha' com o erro e o
número de tentativas, para tentar de novo (no desenho completo, o Celery
roda isto em segundo plano com retry; aqui é uma função chamável pela API,
pela demo e pelos testes).
"""


def processar_fila(conn, adaptadores: dict, limite: int = 100) -> dict:
    """adaptadores: {nome_da_plataforma: AdaptadorPlataforma}"""
    pendentes = conn.execute(
        "SELECT s.*, a.plataforma, a.anuncio_externo_id FROM sincronizacoes s"
        " JOIN anuncios a ON a.id = s.anuncio_id"
        " WHERE s.status IN ('pendente', 'falha') ORDER BY s.id LIMIT ?",
        (limite,),
    ).fetchall()
    resultado = {"ok": 0, "falha": 0, "sem_adaptador": 0}
    for tarefa in pendentes:
        adaptador = adaptadores.get(tarefa["plataforma"])
        if adaptador is None:
            resultado["sem_adaptador"] += 1
            continue
        try:
            if tarefa["tipo"] == "pausar":
                certo = adaptador.pausar_anuncio(tarefa["anuncio_externo_id"])
            else:
                certo = adaptador.atualizar_estoque(
                    tarefa["anuncio_externo_id"], tarefa["quantidade"]
                )
            if not certo:
                raise RuntimeError("plataforma não confirmou a atualização")
            conn.execute(
                "UPDATE sincronizacoes SET status = 'ok', tentativas = tentativas + 1 WHERE id = ?",
                (tarefa["id"],),
            )
            conn.execute(
                "UPDATE anuncios SET ultimo_estoque_enviado = ?, pausado = ? WHERE id = ?",
                (tarefa["quantidade"], 1 if tarefa["tipo"] == "pausar" else 0, tarefa["anuncio_id"]),
            )
            resultado["ok"] += 1
        except Exception as e:  # noqa: BLE001 - erro vai para a fila, não derruba o núcleo
            conn.execute(
                "UPDATE sincronizacoes SET status = 'falha', tentativas = tentativas + 1, erro = ?"
                " WHERE id = ?",
                (str(e), tarefa["id"]),
            )
            resultado["falha"] += 1
    return resultado


def importar_pedidos(conn, plataforma: str, adaptador, mapa_anuncio_produto: dict) -> dict:
    """Polling: busca pedidos novos no adaptador e registra no núcleo.
    mapa_anuncio_produto: {anuncio_externo_id: produto_id}
    Pedido que estouraria o estoque é contado como 'oversell_bloqueado' e
    NÃO derruba a importação dos demais.
    """
    from .estoque import EstoqueInsuficiente, registrar_pedido

    cont = {"registrados": 0, "repetidos": 0, "oversell_bloqueado": 0, "erros": 0}
    for bruto in adaptador.buscar_pedidos_novos():
        # Mudanca de status de um pedido ja conhecido: cancelamento estorna.
        if bruto.get("status_pagamento") == "cancelado":
            from .estoque import cancelar_pedido

            row = conn.execute(
                "SELECT id FROM pedidos WHERE plataforma = ? AND pedido_externo_id = ?",
                (plataforma, bruto["pedido_externo_id"]),
            ).fetchone()
            if row is not None:
                try:
                    cancelar_pedido(conn, row["id"])
                    cont["registrados"] += 1
                except Exception:  # noqa: BLE001
                    cont["erros"] += 1
            continue
        produto_id = mapa_anuncio_produto.get(bruto["anuncio_externo_id"])
        if produto_id is None:
            cont["erros"] += 1
            continue
        try:
            r = registrar_pedido(
                conn, plataforma, bruto["pedido_externo_id"],
                itens=[{"produto_id": produto_id, "quantidade": bruto["quantidade"],
                        "preco_unitario_centavos": bruto.get("preco_unitario_centavos")}],
                status_pagamento=bruto.get("status_pagamento", "pago"),
                endereco_entrega=bruto.get("endereco"),
            )
            cont["repetidos" if r["repetido"] else "registrados"] += 1
        except EstoqueInsuficiente:
            cont["oversell_bloqueado"] += 1
        except Exception:  # noqa: BLE001
            cont["erros"] += 1
    return cont
