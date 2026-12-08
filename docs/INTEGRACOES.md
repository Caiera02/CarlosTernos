# Integrações e fluxo financeiro

## InfinitePay

Referência: [Documentação oficial do checkout](https://www.infinitepay.io/checkout-documentacao).

- Ative o checkout integrado na conta da **loja** e configure `INFINITEPAY_HANDLE` (InfiniteTag sem `$`).
- Recomendado: configure `INFINITEPAY_API_KEY` para enviar `options.single_payment=true` e `valid_until` correspondente ao fim da reserva. A chave é enviada no header `X-Api-Key`.
- Base utilizada: `https://api.checkout.infinitepay.io`, rotas `POST /links` e `POST /payment_check`.
- `items[].price` é em centavos. O desconto dos cupons é aplicado ao subtotal das mercadorias; o frete é um item separado. O total é calculado a partir do banco. O cliente não pode enviar um preço ou desconto arbitrário.
- `order_nsu` é o UUID do pedido. O link retornado é persistido antes de redirecionar o comprador.
- Retorno: `${PUBLIC_BASE_URL}/pedido/<token>/`. A página usa um token diferente do identificador financeiro e não mostra endereço/e-mail do cliente.
- Webhook: `${PUBLIC_BASE_URL}/webhooks/infinitepay/`. É informado a cada criação de link, sem cadastro manual na conta.

O webhook não tem assinatura, conforme a documentação. Por isso o endpoint **não confirma o pagamento pelo corpo recebido**. Ele salva apenas referências de um pedido conhecido e responde 200 rapidamente. O worker consulta `/payment_check` com handle, order_nsu, transaction_nsu e invoice_slug (como slug). Só confirma quando `success=true`, `paid=true`, o valor original corresponde ao total do pedido e os valores são válidos. Taxas repassadas no cartão podem aumentar `paid_amount` sem alterar `amount`.

Não configure descontos adicionais de Pix no provedor se quiser que o total cobrado seja exatamente o apresentado na loja; use os cupons da própria loja. Os valores original e pago ficam registrados separadamente.

A confirmação é repetível sem duplicar a baixa de estoque, os usos de cupom ou os avisos. Uma segunda transação real no mesmo pedido é registrada e gera alerta de revisão ao gestor. Se a reserva já expirou, a confirmação tenta reservar o estoque novamente. Sem estoque, o pedido recebe **Pagamento recebido · revisar estoque**, mantendo o pagamento registrado. Após repor/conferir o estoque, o gestor pode usar a ação de reserva dos pedidos em revisão no admin.

Sem API Key, a InfinitePay permite gerar links, mas os links não têm as opções de expiração e uso único. A aplicação não os reapresenta após a reserva; um pagamento tardio ainda pode ocorrer e é tratado pela revisão acima.

A InfinitePay não oferece sandbox para este checkout. Os testes automatizados usam mocks. A validação real, depois de configurar as credenciais, exige uma compra autorizada de valor baixo e conferência na conta da loja. Nenhuma transação real foi realizada durante o desenvolvimento.

## Melhor Envio

Referências: [Introdução](https://docs.melhorenvio.com.br/reference/introducao-api-melhor-envio) e [cálculo por produtos](https://docs.melhorenvio.com.br/reference/calculo-de-fretes-por-produtos).

Configure:

```dotenv
MELHOR_ENVIO_TOKEN=token-da-conta
MELHOR_ENVIO_SANDBOX=1
MELHOR_ENVIO_USER_AGENT=Hellengace (contato-tecnico@seu-dominio.com.br)
```

Preencha o **CEP de origem** nas configurações da loja. A cotação usa `POST /api/v2/me/shipment/calculate`, com `Authorization: Bearer ...`, User-Agent, Accept e Content-Type JSON. Envia os produtos com dimensões em cm, peso em kg, valor segurado em reais e quantidade.

O valor exibido e cobrado é `custom_price`, com `custom_delivery_time`. Serviços com erro são descartados. A cotação fica na sessão do servidor por 10 minutos, vinculada ao CEP, aos itens, aos preços e às dimensões. Mudar a sacola invalida a cotação. O checkout rejeita serviço forjado, cotação vencida ou CEP diferente.

Sandbox e produção usam contas/tokens separados. Ao finalizar os testes da sua conta, configure `MELHOR_ENVIO_SANDBOX=0` e o token de produção. Tokens OAuth expiram e devem ser renovados no ciclo do Melhor Envio; esta entrega utiliza um token previamente autorizado no ambiente. Não inclui o fluxo OAuth de conexão multiusuário nem compra/impressão de etiquetas.

## D-API · WhatsApp

Referências: [Introdução e autenticação](https://docs.d-api.cloud/api-reference/introduction) e [enviar texto](https://docs.d-api.cloud/api-reference/endpoints/enviar-texto).

```dotenv
DAPI_TOKEN=chave-api-da-conta
DAPI_INSTANCE_ID=id-da-sessao-conectada
```

A sessão deve estar conectada ao WhatsApp. A integração usa:

```http
POST https://api.d-api.cloud/api/v1/messages/send/text
Authorization: SUA_CHAVE_API
Content-Type: application/json

{"sessionId":"sessao","to":"5511999999999","text":"Mensagem do pedido"}
```

No admin, configure o WhatsApp de atendimento e o WhatsApp do gestor. Os telefones são normalizados para formato internacional sem `+` na chamada D-API.

São enfileirados avisos de pedido criado, pagamento confirmado e envio. O gestor também recebe alertas de vendas, pagamentos duplicados e pagamentos que precisam de revisão de estoque. A ação **Marcar como enviado** exige pedido pago e código de rastreio.

A fila é persistida no banco e processada pelo worker. Falhas recebem novas tentativas com intervalo progressivo. O admin mostra o último erro e permite recolocar pendências na fila. Configure o número do gestor antes de operar; avisos criados sem número ficam pendentes e podem ser recolocados após o cadastro.

Não existe promessa de entrega exatamente uma vez em uma chamada de rede: um timeout após aceite do provedor pode ocasionar nova tentativa. A aplicação impede criação duplicada de avisos para o mesmo evento/público e não reenvia registros já confirmados como enviados. Não faz disparos automáticos de campanhas de marketing.

## Filas e acompanhamento

Execute **um** worker permanente com `python manage.py trabalhar_filas`, ou `python manage.py processar_filas` a cada minuto via cron. Use o mesmo banco e variáveis da aplicação. O worker confirma pagamentos antes de liberar reservas vencidas, envia avisos e mantém os erros para revisão. Sem worker, os webhooks são recebidos e persistidos, mas ficam aguardando processamento.

Novidades dependem de aceite separado da compra. Para campanhas enviadas por uma ferramenta externa, inclua o link de descadastro `/novidades/sair/<token>/` de cada assinante e utilize apenas assinantes ativos com consentimento.

## Validação realizada nesta entrega

Foram executados 46 testes automatizados em SQLite, migração de uma cópia do banco original com importação dos 19 produtos inativos, verificação de estáticos e JavaScript, e conferência com Chromium da vitrine em 1440 px e 390 px. Também foram conferidos dashboard, cadastro com quatro fotos, escolha de tamanho/cor, inclusão, alteração e remoção da sacola, menu móvel e popup. Não houve imagens quebradas ou erros de JavaScript na página inicial; a versão de 390 px não apresentou rolagem horizontal. A CI está preparada para executar a suíte em PostgreSQL; este ambiente local não foi usado para homologação das contas externas.
