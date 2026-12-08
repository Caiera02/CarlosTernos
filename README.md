# Hellengace · e-commerce em Python e Django

Evolução do [CarlosTernos](https://github.com/Caiera02/CarlosTernos), mantendo a estrutura `app`, `produtos`, `acessorios`, templates Django e painel Jazzmin. O aplicativo `loja` acrescenta o e-commerce feminino, com verde profundo, dourado e marfim, navegação responsiva e gestão integrada.

## Prévia visual

![Página inicial Hellengace](docs/preview-desktop.webp)

[Ver versão para celular](docs/preview-mobile.webp) · [Ver dashboard](docs/preview-dashboard.webp). As imagens mostram dados ilustrativos de demonstração.

## Funcionalidades

- Coleção com busca, categorias, ordenação e paginação; página do produto com até quatro fotos.
- Sacola por sessão, quantidades e variações de tamanho/cor com estoque próprio.
- Checkout de visitante com cadastro de cliente e endereço, cupom e seleção de frete.
- Reserva de estoque, expiração, histórico dos itens e proteção contra pedidos duplicados.
- InfinitePay: geração de link, retorno, webhook persistente e confirmação pela API oficial.
- Melhor Envio: cotação pelo CEP, dimensões, peso, quantidade e valor das peças.
- D-API: avisos de pedido, pagamento e envio para o cliente; avisos de vendas para o gestor, com fila e novas tentativas.
- Administração de produtos, usuários/grupos/permissões, destaques com fotos, cupons, clientes, campanhas e lista de novidades.
- Dashboard: saldo bruto, vendas do mês/período, clientes cadastrados, cupons ativos e utilizados, ticket médio, fretes e pendências.
- Relatórios de vendas, peças mais vendidas e clientes que mais compram, com filtros e CSV.
- Popup de novidades com aceite, lista de recebimento, descadastro e botão de WhatsApp configurável.

## Executar localmente

Requer Python 3.12+. No Windows, use `py` e `.venv\Scripts\python` no lugar de `python` e ative com `.venv\Scripts\Activate.ps1`.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python manage.py migrate
python manage.py preparar_loja
python manage.py createsuperuser
python manage.py seed_demo  # opcional, somente com DEBUG=1
python manage.py runserver
```

Em outro terminal, com o mesmo ambiente e banco:

```bash
python manage.py trabalhar_filas
```

| Página | URL local |
|---|---|
| Loja Hellengace | http://127.0.0.1:8000/ |
| Coleção | http://127.0.0.1:8000/colecao/ |
| Dashboard | http://127.0.0.1:8000/painel/ |
| Relatórios | http://127.0.0.1:8000/painel/relatorios/ |
| Cadastros e permissões | http://127.0.0.1:8000/admin/ |
| Catálogo original | http://127.0.0.1:8000/catalogo-original/ |

As rotas originais `/terno/`, `/camisa/`, `/sapato/` e `/acessorios/` continuam disponíveis. Faça backup do banco e de `media/` antes de atualizar uma instalação existente. O banco e as mídias que já estavam versionados no repositório não recebem dados de demonstração automaticamente.

## Configurar a loja

1. Acesse **Admin → Configuração da loja**: nome, WhatsApp de atendimento, WhatsApp do gestor, e-mail, CEP de origem e identificação comercial.
2. Cadastre categorias e produtos: preço real, estoque ou variações, até quatro fotos e medidas reais do pacote (cm/kg). Marque **destaque** para exibir uma peça na página inicial.
3. Cadastre fotos de destaque e campanhas, com datas de início/fim e cupons opcionais. A primeira foto de destaque ativa ocupa o banner principal.
4. Crie usuários com acesso à equipe (`is_staff`) e atribua grupos em **Usuários e Grupos**. `preparar_loja` cria Gestão da loja, Financeiro e Atendimento. Apenas o superusuário administra usuários e permissões por padrão.
5. Configure as credenciais no `.env` conforme [docs/INTEGRACOES.md](docs/INTEGRACOES.md). Nenhum token é configurado no navegador.

Os produtos de `seed_demo` e suas fotos são ilustrativos. Substitua-os pela coleção real antes de vender. O WhatsApp não é preenchido com um número fictício: o botão aparece ao cadastrar o número da loja. Não há usuário ou senha padrão.

### Importar o catálogo existente

```bash
python manage.py importar_catalogo
```

O comando é repetível, copia fotos/descrições/tamanhos e preserva os registros originais. Como o catálogo antigo não tem preço ou estoque, os novos registros ficam **inativos**, com preço provisório de R$ 1,00 e estoque zero. Informe preços, estoque e dados de envio reais antes de ativar. O comando não chama serviços de IA.

## Conferir a implementação

```bash
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test loja --noinput
python manage.py collectstatic --noinput
```

Os testes usam respostas simuladas dos provedores e verificam valores, estoque, limites de cupons, cliques repetidos, webhooks, pagamentos tardios, permissões, consentimento e relatórios. Não criam cobranças nem enviam mensagens reais. A CI executa a suíte com PostgreSQL.

## Produção

Leia [docs/DEPLOY.md](docs/DEPLOY.md) para VPS, PostgreSQL, HTTPS, worker e arquivos de mídia. Use `DJANGO_DEBUG=0`, segredo próprio e domínio real. A documentação de instalação explica a conferência de uma compra real de valor baixo, depois da configuração das contas.

**Limites operacionais:** os relatórios mostram valores brutos da loja, e não saldo disponível para saque. Taxas, repasses, cancelamentos e estornos são conciliados na conta InfinitePay; esta entrega não automatiza estornos. Campanhas são criadas na vitrine e na lista de novidades; não há disparo de marketing em massa. A integração Melhor Envio cobre a cotação e cobrança do frete no pedido; compra/impressão de etiquetas fica no painel do Melhor Envio. Os pagamentos reais e o envio real de WhatsApp dependem da configuração e homologação das contas.

## Estrutura

- `app/`: configuração, rotas e recursos compartilhados.
- `loja/models.py`: produtos, variações, clientes, campanhas, pedidos, pagamentos e filas.
- `loja/services/`: regras de compra e clientes HTTP.
- `loja/templates/loja/` e `static/loja/`: vitrine e dashboard.
- `produtos/` e `acessorios/`: catálogo original.
- `docs/`: operação, integrações, implantação e créditos de imagens.
