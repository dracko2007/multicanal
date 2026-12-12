# Sistema de Estoque Multicanal — Projeto

> **Projeto isolado.** Não mistura com nenhum outro sistema/projeto.
> Objetivo: vender o **mesmo produto** em várias plataformas sem vender mais do que existe no estoque.

**Plataformas alvo:** Mercari, Yahoo! Shopping, Rakuten, Qoo10, Amazon, eBay (a confirmar)
**Linguagem:** Python

---

## 1. O problema, no exemplo dele

- Estoque real: **1.000 lápis**
- O mesmo anúncio é publicado em todas as plataformas, cada uma mostrando 1.000
- Uma venda de **349 na Mercari** → o estoque real cai para **651**
- Se as outras plataformas continuarem mostrando 1.000, alguém pode comprar 700 em outra → **venda de 1.049 com só 1.000 no estoque = oversell (venda a mais)**

O problema não é só "atualizar depois". É **corrida (race condition)**: duas compras quase ao mesmo tempo, em plataformas diferentes, antes de qualquer atualização chegar.

**Conclusão central do desenho:** nenhuma plataforma pode ser dona do estoque. O estoque mora **só neste sistema** (estoque central), e cada plataforma mostra apenas uma *cópia* dele.

---

## 2. A solução em 3 regras

### Regra 1 — Estoque central único
Este sistema é a única fonte da verdade. Toda venda, de qualquer plataforma, baixa **primeiro aqui**, e só depois a correção é espalhada para as outras.

### Regra 2 — Reserva imediata + estoque de segurança
Nunca publicar 100% do estoque real nas plataformas.

```
estoque_fisico      = o que está na prateleira            (ex.: 1000)
estoque_reservado   = já vendido e ainda não enviado
estoque_seguranca   = margem contra corrida/atraso        (ex.: 20, configurável por produto)
estoque_publicavel  = fisico - reservado - seguranca
```

- Com segurança = 20, cada plataforma publica **980**, não 1.000.
- Vendeu 349 na Mercari → reservado sobe na hora → publicável vira **631** → esse número é empurrado para todas as outras.
- Se uma corrida acontecer dentro da janela de segundos da sincronização, a margem de 20 absorve o choque em vez de virar oversell.
- Produto chegando perto do fim: ao atingir um mínimo (ex.: publicável ≤ 10), o sistema **pausa/encerra o anúncio nas plataformas mais lentas** e deixa vendendo só na mais rápida. Isso reduz a janela de corrida justamente onde o risco é fatal.

### Regra 3 — Baixa atômica, nunca "ler, calcular, gravar"
A baixa é feita numa única operação travada no banco (transação + trava por produto/SKU). Duas vendas simultâneas do mesmo SKU entram **em fila, uma de cada vez**. A segunda sempre enxerga o saldo já baixado pela primeira. Sem isso, duas leituras do mesmo saldo antigo recriam o oversell dentro do próprio sistema.

---

## 3. Como a venda flui (ponta a ponta)

```
 Plataforma vende
       │
       ▼
 [1] Detecção da venda
     webhook da plataforma (instantâneo, quando existe)
     + polling de segurança a cada 30–60s (pega o que o webhook perder)
       │
       ▼
 [2] Conferência do pedido
     - pedido já processado? (idempotência: o mesmo pedido nunca baixa 2x)
     - pagamento confirmado na plataforma? ── não ──▶ aguarda, não baixa ainda*
     - quantidade e SKU conferem?
       │ sim
       ▼
 [3] Baixa atômica no estoque central (com trava por SKU)
     saldo novo calculado
       │
       ▼
 [4] Fila de sincronização (prioridade máxima)
     empurra o saldo novo para TODAS as outras plataformas
     cada envio com retry automático e confirmação de leitura
       │
       ▼
 [5] Pedido entra na tela de expedição
     endereço/etiqueta de envio, status, código de rastreio
       │
       ▼
 [6] Envio confirmado ──▶ rastreio devolvido à plataforma de origem
```

\* *Pagamento:* como ele mesmo observou, nessas plataformas o pagamento passa **pela plataforma** (cartão, konbini, saldo etc.), não é depósito direto ao vendedor. Então o sistema não processa pagamento: ele apenas **lê o status** que a plataforma dá (`pago / aguardando / cancelado`) e só baixa o estoque e libera o envio quando estiver pago. Cancelamento antes do envio → a reserva é **estornada** e o saldo volta a ser publicado nas outras.

**Velocidade realista, sem prometer mágica:** webhook = segundos. A atualização de estoque via API nas outras plataformas = segundos a poucos minutos, dependendo da plataforma. Por isso existem a Regra 2 (margem) e o polling: "instantâneo" na prática é *rápido + margem de proteção*, não zero absoluto. Oversell zero absoluto entre sistemas de terceiros não existe; o desenho acima reduz o risco a praticamente zero com a margem e a pausa em estoque baixo.

---

## 4. Realidade das APIs (ponto que decide o projeto)

Cada plataforma entra por um **adaptador** próprio, atrás de uma interface única. Mas nem todas oferecem o mesmo nível de API — isto precisa ficar claro desde o desenho:

| Plataforma | API oficial | Pedidos | Atualizar estoque | Observação |
|---|---|---|---|---|
| **Amazon** | SP-API ✅ | ✅ | ✅ | A mais completa. Exige cadastro de desenvolvedor/vendedor e OAuth. |
| **eBay** | Inventory + Order API ✅ | ✅ | ✅ | Completa. OAuth. Funciona bem para esse desenho. |
| **Rakuten** | RMS Web Service ✅ | ✅ | ✅ (Inventory API) | Exige loja no Rakuten Ichiba e credenciais RMS. |
| **Yahoo! Shopping** | Shopping API ✅ | ✅ | ✅ | Exige loja (ストア) e credenciais Yahoo!デベロッパー. |
| **Qoo10** | QSM / API de vendedor ✅ | ✅ | ✅ | Exige conta de vendedor Qoo10 e chave QSM. |
| **Mercari** | ⚠️ **Limitada** | ⚠️ | ⚠️ | **O elo fraco.** Conta pessoal de Mercari **não tem API pública** de pedidos/estoque para automação. Mercari Shops tem integrações mais estruturadas, mas com acesso restrito/parceiros. |

### Decisão sobre a Mercari (a tratar na Fase 0)
Três caminhos possíveis, nesta ordem de preferência:
1. **Mercari Shops** com integração oficial, se a conta se enquadrar.
2. **Semi-automático:** o sistema detecta/registra a venda da Mercari por leitura assistida e baixa o estoque nas outras (que têm API) — a Mercari recebe a correção de forma manual assistida, com alerta imediato.
3. Automação por navegador na conta pessoal: **descartado por desenho** — frágil e com risco de violar os termos da plataforma e travar a conta.

> Ou seja: nas 5 plataformas com API, a sincronização é automática nos dois sentidos. Na Mercari, a automação completa depende do tipo de conta — a verificar **antes** de codar o adaptador dela.

---

## 5. Funções do sistema

### Núcleo (MVP)
- [ ] Cadastro de produto: SKU próprio, nome, foto, preço por plataforma, estoque físico, estoque de segurança, mínimo para pausa
- [ ] Vínculo produto ↔ anúncio em cada plataforma (um SKU, vários anúncios externos)
- [ ] Estoque central com baixa atômica, reserva e estorno por cancelamento
- [ ] Detecção de pedidos (webhook + polling) com idempotência
- [ ] Fila de sincronização de estoque com retry e confirmação
- [ ] Tela de pedidos: plataforma, itens, status de pagamento, status de envio
- [ ] Alertas: venda detectada, sincronização falhou, estoque baixo, oversell bloqueado pela margem

### Expedição
- [ ] Endereço de entrega puxado do pedido da plataforma
- [ ] Impressão de etiqueta: **cada plataforma tem o seu sistema** (ex.: らくらくメルカリ便 na Mercari, etiqueta própria na Amazon/eBay, ヤマト/佐川 nas lojas Rakuten/Yahoo) — o sistema organiza a fila de impressão e guarda a etiqueta/endereço por pedido, em vez de tentar unificar o que as plataformas não unificam
- [ ] Registro de rastreio e devolução do rastreio à plataforma de origem
- [ ] Baixa definitiva: reservado → enviado (sai do físico)

### Depois (Fase 2+)
- [ ] Publicação de anúncio novo a partir do cadastro central (criar nas plataformas pela API, onde permitido)
- [ ] Preço diferenciado por plataforma (taxas diferentes) com reajuste centralizado
- [ ] Relatório: vendas por plataforma, giro por produto, margem após taxas
- [ ] Leitura de código de barras / contagem de estoque pelo celular

---

## 6. Arquitetura (Python)

```
                    ┌──────────── Plataformas ────────────┐
                    Mercari  Yahoo  Rakuten  Qoo10  Amazon  eBay
                       │       │       │       │       │      │
                    webhooks / polling (adaptadores)
                       └───────┴───┬───┴───────┴───────┘
                                   ▼
┌──────────────────────────────────────────────────────────────┐
│  API central — FastAPI (Python)                              │
│  ┌────────────┐  ┌──────────────┐  ┌──────────────────────┐  │
│  │  Pedidos   │  │   Estoque    │  │     Expedição        │  │
│  │ idempotente│  │ baixa atômica│  │ etiqueta / rastreio  │  │
│  └────────────┘  └──────────────┘  └──────────────────────┘  │
└──────┬──────────────────┬──────────────────────┬─────────────┘
       ▼                  ▼                      ▼
  PostgreSQL           Redis                Fila de tarefas
  (estoque, pedidos,   (trava por SKU,      (Celery: sincronizar
   anúncios, logs)      cache de saldo)      estoque, polling,
                                             retry, alertas)
                                   │
                                   ▼
                        Painel web (uso próprio)
                   produtos · estoque · pedidos · alertas
```

**Escolhas e porquê:**
- **FastAPI** — recebe webhooks e serve o painel; rápido e simples em Python.
- **PostgreSQL** — o estoque precisa de transação de verdade (a baixa atômica mora aqui).
- **Redis** — trava rápida por SKU e fila.
- **Celery** — sincronização, polling e retries rodam em segundo plano, sem travar a API.
- **Um adaptador por plataforma**, todos com a mesma interface:

```python
class AdaptadorPlataforma:
    def buscar_pedidos_novos(self) -> list[Pedido]: ...
    def atualizar_estoque(self, anuncio_id: str, quantidade: int) -> bool: ...
    def buscar_status_pagamento(self, pedido_id: str) -> str: ...
    def enviar_rastreio(self, pedido_id: str, codigo: str) -> bool: ...
    def pausar_anuncio(self, anuncio_id: str) -> bool: ...
```

Trocar/melhorar uma plataforma não mexe no núcleo. Plataforma nova = adaptador novo.

---

## 7. Modelo de dados (essencial)

| Tabela | Campos-chave |
|---|---|
| `produtos` | id, sku, nome, estoque_fisico, estoque_seguranca, estoque_minimo_pausa, ativo |
| `anuncios` | id, produto_id, plataforma, anuncio_externo_id, preco, ativo, ultimo_estoque_enviado |
| `pedidos` | id, plataforma, pedido_externo_id (**único**), status_pagamento, status_envio, endereco_entrega, rastreio, criado_em |
| `pedido_itens` | pedido_id, produto_id, quantidade |
| `movimentos_estoque` | id, produto_id, tipo (venda/reserva/estorno/envio/ajuste/entrada), quantidade, saldo_apos, origem, criado_em |
| `sincronizacoes` | id, anuncio_id, quantidade_enviada, status (ok/falha/pendente), tentativas, erro, criado_em |
| `credenciais` | plataforma, dados de acesso **criptografados** (chave nunca no código) |

`movimentos_estoque` é o histórico completo: qualquer divergência se audita movimento a movimento, até achar onde o número quebrou.

---

## 8. Fases de construção

### Fase 0 — Verificação (antes de codar)
- Confirmar quais contas de vendedor ele já tem (ou vai abrir) em cada plataforma
- Confirmar o caminho da Mercari (Shops vs. semi-automático)
- Obter credenciais de API de **uma** plataforma piloto

### Fase 1 — MVP com 1 plataforma piloto (sugestão: Amazon ou eBay, APIs mais completas)
- Estoque central + cadastro de produto + baixa atômica + tela de pedidos
- Adaptador piloto: lê pedidos, baixa estoque, atualiza estoque de volta
- Prova com o exemplo dos lápis: vender em teste e ver o saldo cair certo

### Fase 2 — Segunda plataforma + sincronização cruzada
- O coração do projeto: vendeu numa, corrigiu na outra, com margem e trava
- Teste de corrida deliberado: duas compras simuladas ao mesmo tempo

### Fase 3 — Rakuten, Yahoo! Shopping, Qoo10
- Um adaptador por vez, mesmo ritual de prova

### Fase 4 — Mercari (conforme decisão da Fase 0) + expedição completa
- Etiquetas por plataforma, rastreio devolvido, alertas

---

## 9. Perguntas em aberto (decidem a Fase 0)

1. As contas são de **loja** (Rakuten Ichiba, Yahoo! Shopping ストア, Amazon Seller, Qoo10 vendedor, eBay seller) ou ainda serão abertas?
2. Mercari: conta pessoal ou **Mercari Shops**?
3. eBay entra mesmo, ou fica como "talvez"? (venda internacional muda frete/imposto)
4. Onde o sistema roda: no PC dele, num servidor/NAS, ou na nuvem? (precisa ficar ligado 24h para polling/webhook)
5. Quantos produtos/SKUs, mais ou menos: dezenas, centenas, milhares?

---

*Criado em 2026-12-12. Próximo passo: responder à Fase 0 e escolher a plataforma piloto.*
