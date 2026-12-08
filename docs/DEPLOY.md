# Implantação em VPS

1. Faça backup do banco e das mídias da instalação anterior. Use Python 3.12+ e instale `requirements.txt`.
2. Copie `.env.example` para `.env` e configure chave secreta aleatória, `DJANGO_DEBUG=0`, domínio em `DJANGO_ALLOWED_HOSTS`, `PUBLIC_BASE_URL=https://sua-loja.com.br` e `CSRF_TRUSTED_ORIGINS=https://sua-loja.com.br`.
3. Configure PostgreSQL com `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST` e `POSTGRES_PORT`. SQLite serve para desenvolvimento; PostgreSQL é a opção prevista para estoque e compras concorrentes em produção.
4. Execute `python manage.py migrate`, `python manage.py preparar_loja`, `python manage.py createsuperuser` e `python manage.py collectstatic --noinput`.
5. Rode Gunicorn com `gunicorn app.wsgi:application --bind 127.0.0.1:8000 --workers 3 --timeout 60` e o worker `python manage.py trabalhar_filas` como serviços separados, com reinício automático e o mesmo banco/ambiente. Alternativamente, agende `processar_filas` a cada minuto. Não mantenha os dois modos de worker simultaneamente.
6. Configure Nginx/Caddy com certificado HTTPS. O proxy deve passar o host e o protocolo corretos. O aplicativo força HTTPS em produção; se TLS terminar num proxy confiável, configure `DJANGO_TRUST_PROXY=1` exclusivamente para esse proxy, que deve remover/substituir headers de protocolo recebidos da internet. Não exponha Gunicorn diretamente.
7. Sirva `media/` por um servidor de arquivos ou armazenamento privado/publicável apropriado. WhiteNoise serve somente estáticos; os uploads não são servidos pelo Django com DEBUG=0. Mantenha as mídias fora do código e com backup.
8. Cadastre a identificação da loja, produtos reais e contas de integração. Homologue frete em sandbox e confira o ciclo completo de uma compra real autorizada na InfinitePay. Verifique a entrega dos avisos e a atualização do pedido antes de abrir vendas.

## Docker Compose

O repositório inclui serviços de aplicação, PostgreSQL e worker. Configure o `.env` com os dados de produção e senha do PostgreSQL.

```bash
docker compose build
docker compose up -d db
docker compose run --rm web python manage.py migrate
docker compose run --rm web python manage.py preparar_loja
docker compose run --rm web python manage.py createsuperuser
docker compose run --rm web python manage.py collectstatic --noinput
docker compose up -d web worker
```

O `collectstatic` grava no volume `static`, compartilhado com o container web. Execute o comando acima a cada atualização dos arquivos estáticos antes de iniciar/reiniciar a aplicação. O container publica a aplicação apenas no localhost da VPS para o proxy HTTPS. As mídias ficam no volume `media`, que deve ser disponibilizado ao proxy e incluído no backup.

## Operação

- `python manage.py check --deploy` verifica os ajustes de segurança do ambiente.
- Monitore eventos de pagamento não processados, avisos com falha e pedidos em revisão no dashboard/admin.
- Taxas e estornos não são reconciliados automaticamente: compare o relatório da loja com a conta InfinitePay.
- Atualize dependências dentro das faixas do requirements e execute a suíte antes de implantar.
- As configurações antigas continham credenciais diretamente no código. Elas foram removidas da versão atual; revogue/troque as chaves expostas no histórico do Git antes de reutilizar essas contas.
- Revise e complete identificação comercial, informações de peças, entrega, atendimento e textos de privacidade/compra da loja antes de publicar.
