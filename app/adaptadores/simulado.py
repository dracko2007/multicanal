"""Adaptador simulado: uma 'plataforma de mentira' na memória.

Serve para a demo e para os testes provarem o fluxo inteiro (venda →
baixa → sincronização nas outras) sem nenhuma conta real. Ele grava tudo
o que o sistema mandou publicar, então o teste confere número por número.
"""
from .base import AdaptadorPlataforma


class AdaptadorSimulado(AdaptadorPlataforma):
    def __init__(self, nome: str):
        self.nome = nome
        self.estoque_publicado: dict[str, int] = {}   # anuncio_externo_id -> quantidade
        self.anuncios_pausados: set[str] = set()
        self.rastreios: dict[str, str] = {}           # pedido_externo_id -> código
        self.pedidos_na_plataforma: list[dict] = []   # fila que o teste/demo alimenta
        self.chamadas: list[tuple] = []               # log de tudo, em ordem

    # -- lado "plataforma" (usado pela demo/teste para simular uma venda) --
    def simular_venda(self, pedido_externo_id: str, anuncio_externo_id: str,
                      quantidade: int, status_pagamento: str = "pago"):
        self.pedidos_na_plataforma.append({
            "pedido_externo_id": pedido_externo_id,
            "anuncio_externo_id": anuncio_externo_id,
            "quantidade": quantidade,
            "status_pagamento": status_pagamento,
        })

    # -- interface do sistema --
    def buscar_pedidos_novos(self) -> list[dict]:
        pedidos, self.pedidos_na_plataforma = self.pedidos_na_plataforma, []
        return pedidos

    def atualizar_estoque(self, anuncio_externo_id: str, quantidade: int) -> bool:
        self.estoque_publicado[anuncio_externo_id] = quantidade
        self.anuncios_pausados.discard(anuncio_externo_id)
        self.chamadas.append(("atualizar_estoque", anuncio_externo_id, quantidade))
        return True

    def pausar_anuncio(self, anuncio_externo_id: str) -> bool:
        self.anuncios_pausados.add(anuncio_externo_id)
        self.estoque_publicado[anuncio_externo_id] = 0
        self.chamadas.append(("pausar_anuncio", anuncio_externo_id))
        return True

    def buscar_status_pagamento(self, pedido_externo_id: str) -> str:
        return "pago"

    def enviar_rastreio(self, pedido_externo_id: str, codigo: str) -> bool:
        self.rastreios[pedido_externo_id] = codigo
        self.chamadas.append(("enviar_rastreio", pedido_externo_id, codigo))
        return True
