"""Interface única de adaptador de plataforma.

Toda plataforma (Amazon, Rakuten, Yahoo, Qoo10, eBay, Mercari) implementa
esta mesma interface. O núcleo do estoque não sabe qual plataforma é qual:
trocar ou adicionar uma plataforma = escrever um adaptador novo, sem mexer
no núcleo.
"""
from abc import ABC, abstractmethod


class AdaptadorPlataforma(ABC):
    nome: str = "base"

    @abstractmethod
    def buscar_pedidos_novos(self) -> list[dict]:
        """Pedidos novos da plataforma: [{pedido_externo_id, itens, status_pagamento, endereco}]"""

    @abstractmethod
    def atualizar_estoque(self, anuncio_externo_id: str, quantidade: int) -> bool:
        """Publica a quantidade no anúncio. True se a plataforma confirmou."""

    @abstractmethod
    def pausar_anuncio(self, anuncio_externo_id: str) -> bool:
        """Pausa/encerra o anúncio (usado quando o estoque fica baixo)."""

    @abstractmethod
    def buscar_status_pagamento(self, pedido_externo_id: str) -> str:
        """'pago' | 'aguardando' | 'cancelado' — o pagamento é da plataforma, nós só lemos."""

    @abstractmethod
    def enviar_rastreio(self, pedido_externo_id: str, codigo: str) -> bool:
        """Devolve o código de rastreio à plataforma de origem do pedido."""
