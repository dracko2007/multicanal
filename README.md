# Estoque Multicanal

Sistema em Python que centraliza o estoque de produtos vendidos ao mesmo
tempo em várias plataformas (Mercari, Yahoo! Shopping, Rakuten, Qoo10,
Amazon, eBay) para **não vender mais do que existe**.

O desenho completo está em [PROJETO.md](PROJETO.md).

## Estado atual

**MVP do núcleo pronto e provado** (2026-12-12): estoque central com baixa
atômica, margem de segurança, idempotência de pedidos, estorno, pausa por
estoque baixo, fila de sincronização e adaptadores simulados.
As plataformas reais entram uma por vez, quando as credenciais de cada
loja forem ligadas (ver `app/adaptadores/reais.py` e `.env.example`).

## Painel de controle (a pagina)

O painel e a pagina onde se ve tudo: saldos, **o que entra e o que sai**
(historico de movimentos), pedidos, anuncios por plataforma, falhas de
sincronizacao, e os formularios de acao rapida (novo produto, entrada de
estoque, venda manual/teste, vincular anuncio).

Tem tambem o **dashboard de custo e lucro**: cada produto tem custo
unitario, cada anuncio tem seu preco por plataforma, e cada venda grava a
foto financeira (preco, custo e taxa da plataforma naquele momento).
Lucro = receita - custo - taxa. O painel mostra o total e a quebra por
plataforma e por produto, com a taxa de cada plataforma editavel na
propria pagina (os valores iniciais sao um ponto de partida).

```bash
.venv/bin/uvicorn app.main:app --port 8000
# painel: http://localhost:8000/painel/
# docs da API: http://localhost:8000/docs
```

Na Vercel, o painel abre na raiz do site e a API responde nas mesmas
rotas da raiz (`/resumo`, `/produtos`, `/pedidos`...), servida pelo
proprio `app/main.py`. Atencao: na Vercel o banco fica em
arquivo temporario, entao la e so para abrir e testar o painel. O uso de
verdade pede banco persistente (PostgreSQL hospedado) ou o sistema
rodando no seu servidor, com o painel apontando para ele (campo
Configuracao no fim da pagina do painel).

## Como rodar

```bash
cd estoque-multicanal
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# Demo do exemplo dos 1.000 lápis (sem conta real nenhuma)
.venv/bin/python scripts/demo_lapis.py

# Testes (18 provas, incluindo a corrida de duas vendas simultâneas, o lucro e a automacao)
.venv/bin/python -m pytest tests/ -q
```

## Estrutura

```
PROJETO.md                  desenho do projeto
app/
  db.py                     banco (SQLite no MVP) e esquema
  estoque.py                NÚCLEO: saldo, baixa atômica, reserva, estorno, envio
  sincronizacao.py          fila que empurra o estoque novo p/ as plataformas
  main.py                   API FastAPI (produtos, anúncios, pedidos, sincronizar)
  adaptadores/
    base.py                 interface única que toda plataforma implementa
    simulado.py             plataforma de mentira p/ demo e testes
    reais.py                esqueletos honestos das APIs reais + o que falta ligar
scripts/demo_lapis.py       o exemplo dos lápis, ponta a ponta
tests/test_fluxo_lapis.py   as provas do núcleo
```

## Automacao dos pedidos

A venda confirmada vira pedido sozinha, por dois caminhos que se completam:

- **Webhook**: a plataforma avisa na hora em `POST /webhooks/{plataforma}`
  (se `WEBHOOK_SEGREDO` estiver no ambiente, o aviso precisa do cabecalho
  `X-Webhook-Segredo` igual).
- **Robo de polling**: `scripts/robo_pedidos.py` pergunta a cada
  `POLLING_SEGUNDOS` (padrao 45) se tem pedido novo nas plataformas
  ligadas, importa, baixa o estoque e sincroniza as outras. Plataforma
  sem credencial e pulada com aviso.

Regras que a automacao respeita: pedido repetido nunca baixa duas vezes;
pedido que entra `aguardando` so reserva quando o pagamento confirma;
cancelamento detectado estorna a reserva; o pedido nasce na fila de
envio do painel. O painel mostra, na aba Vendas e pedidos, quais
plataformas ja estao ligadas (`GET /automacao/status`).

## Próximo passo

Ligar a **primeira plataforma real** (a que tiver a conta de vendedor e a
credencial de API prontas primeiro). Cada adaptador real substitui o
simulado sem tocar no núcleo, e a automacao acima passa a valer para ela
sem mudar mais nada.
