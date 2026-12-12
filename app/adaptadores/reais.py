"""Adaptadores reais — esqueleto honesto.

Cada classe abaixo declara O QUE a API oficial da plataforma oferece e o
que falta para ligar (credenciais de loja/vendedor). Enquanto a credencial
não entra, os métodos levantam NaoConfigurado — nunca fingem sucesso.

Resumo da realidade (detalhe no PROJETO.md, seção 4):
- Amazon: SP-API (pedidos + inventory) — completa
- eBay: Inventory API + Order API — completa
- Rakuten: RMS Web Service (Inventory API) — completa, exige loja Ichiba
- Yahoo! Shopping: Shopping API — completa, exige ストア
- Qoo10: QSM API — completa, exige conta de vendedor
- Mercari: conta pessoal NÃO tem API pública de pedidos/estoque.
  Só Mercari Shops / integração oficial. Ver classe Mercari.
"""
import os

from .base import AdaptadorPlataforma


class NaoConfigurado(RuntimeError):
    pass


def _exigir_env(*nomes: str, plataforma: str):
    faltando = [n for n in nomes if not os.environ.get(n)]
    if faltando:
        raise NaoConfigurado(
            f"{plataforma}: faltam credenciais no ambiente: {', '.join(faltando)}. "
            "Preencha o .env (ver .env.example) para ligar este adaptador."
        )


class _BaseReal(AdaptadorPlataforma):
    envs: tuple[str, ...] = ()

    def _checar(self):
        _exigir_env(*self.envs, plataforma=self.nome)

    def buscar_pedidos_novos(self) -> list[dict]:
        self._checar()
        raise NotImplementedError(f"{self.nome}: ligação com a API é o próximo passo deste adaptador")

    def atualizar_estoque(self, anuncio_externo_id: str, quantidade: int) -> bool:
        self._checar()
        raise NotImplementedError(f"{self.nome}: ligação com a API é o próximo passo deste adaptador")

    def pausar_anuncio(self, anuncio_externo_id: str) -> bool:
        return self.atualizar_estoque(anuncio_externo_id, 0)

    def buscar_status_pagamento(self, pedido_externo_id: str) -> str:
        self._checar()
        raise NotImplementedError(f"{self.nome}: ligação com a API é o próximo passo deste adaptador")

    def enviar_rastreio(self, pedido_externo_id: str, codigo: str) -> bool:
        self._checar()
        raise NotImplementedError(f"{self.nome}: ligação com a API é o próximo passo deste adaptador")


class Amazon(_BaseReal):
    nome = "amazon"
    envs = ("AMAZON_REFRESH_TOKEN", "AMAZON_CLIENT_ID", "AMAZON_CLIENT_SECRET", "AMAZON_SELLER_ID")


class Ebay(_BaseReal):
    nome = "ebay"
    envs = ("EBAY_CLIENT_ID", "EBAY_CLIENT_SECRET", "EBAY_REFRESH_TOKEN")


class Rakuten(_BaseReal):
    nome = "rakuten"
    envs = ("RAKUTEN_SERVICE_SECRET", "RAKUTEN_LICENSE_KEY")


class YahooShopping(_BaseReal):
    nome = "yahoo"
    envs = ("YAHOO_CLIENT_ID", "YAHOO_CLIENT_SECRET", "YAHOO_SELLER_ID")


class Qoo10(_BaseReal):
    nome = "qoo10"
    envs = ("QOO10_API_KEY", "QOO10_SELLER_ID")


class Mercari(_BaseReal):
    """Mercari pessoal não expõe API pública de pedidos/estoque.
    Este adaptador só deve ser ligado via Mercari Shops / integração
    oficial. Automação por navegador em conta pessoal está descartada
    no desenho (risco de violar termos e travar a conta)."""
    nome = "mercari"
    envs = ("MERCARI_SHOPS_TOKEN",)
