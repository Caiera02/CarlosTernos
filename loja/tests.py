import json
import time
import uuid
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth.models import Permission, User
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import (
    Assinante,
    Categoria,
    Cliente,
    ConfiguracaoLoja,
    Cupom,
    Notificacao,
    Pagamento,
    Pedido,
    Produto,
    Variacao,
    WebhookPagamento,
)
from .services.carrinho import Carrinho
from .services.integracoes import DAPI, InfinitePay, IntegracaoErro, MelhorEnvio
from .services.pedidos import (
    criar_pedido,
    enfileirar_pagamento,
    expirar_reservas,
    gerar_link,
    processar_pagamento,
    validar_cupom,
)

TEST_SETTINGS = dict(
    SECURE_SSL_REDIRECT=False,
    SESSION_COOKIE_SECURE=False,
    CSRF_COOKIE_SECURE=False,
    ALLOWED_HOSTS=["testserver", "localhost"],
    INFINITEPAY_HANDLE="loja-teste",
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    },
)


@override_settings(**TEST_SETTINGS)
class LojaTests(TestCase):
    def setUp(self):
        self.config = ConfiguracaoLoja.objects.create(cep_origem="01001000", whatsapp_gestor="5511999999999")
        self.cat = Categoria.objects.create(nome="Vestidos", slug="vestidos")
        self.produto = Produto.objects.create(
            titulo="Vestido Aurora",
            slug="aurora",
            categoria=self.cat,
            preco=Decimal("100.00"),
            estoque=5,
            destaque=True,
        )
        self.dados = dict(
            nome="Cliente Teste",
            email="cliente@example.com",
            telefone="5511988887777",
            tamanho="M",
            cor_preferencia="Verde",
            cep="02020000",
            rua="Rua Teste",
            numero="10",
            complemento="",
            bairro="Centro",
            cidade="São Paulo",
            estado="SP",
        )
        self.frete = dict(id="1", nome="PAC", preco="15.00", prazo=5, dados={})

    def linhas(self, quantidade=1, variacao=None):
        self.produto.refresh_from_db()
        return [
            {
                "chave": f"{self.produto.pk}:{variacao.pk if variacao else 0}",
                "produto": self.produto,
                "variacao": variacao,
                "quantidade": quantidade,
                "total": self.produto.preco * quantidade,
            }
        ]

    def pedido(self, **kwargs):
        return criar_pedido(
            self.linhas(kwargs.pop("quantidade", 1)),
            self.dados,
            self.frete,
            kwargs.pop("cupom", None),
            kwargs.pop("chave", uuid.uuid4()),
        )

    def evento(self, p=None, nsu="transacao-1"):
        return enfileirar_pagamento(p or self.pedido(), nsu, "fatura-1")

    def resposta(self, amount=11500, **kwargs):
        return dict(
            success=True,
            paid=True,
            amount=amount,
            paid_amount=amount + 10,
            installments=1,
            capture_method="pix",
            **kwargs,
        )

    def cotacao_session(self):
        s = self.client.session
        s["carrinho"] = {
            f"{self.produto.pk}:0": {"produto": self.produto.pk, "variacao": None, "quantidade": 1}
        }
        cart = Carrinho(s)
        s["cotacao"] = {
            "cep": "02020000",
            "opcoes": [self.frete],
            "criada": time.time(),
            "fingerprint": cart.fingerprint(cart.linhas(), "02020000", self.config.cep_origem),
        }
        s["checkout_nonce"] = str(uuid.uuid4())
        s.save()
        return s["checkout_nonce"]

    def test_vitrine_produto_colecao_sacola_renderizam(self):
        for url in [
            "/",
            "/colecao/",
            self.produto.get_absolute_url(),
            "/sacola/",
            "/informacoes/privacidade/",
            "/informacoes/termos/",
        ]:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_produto_inativo_nao_aparece(self):
        self.produto.ativo = False
        self.produto.save()
        self.assertEqual(self.client.get(self.produto.get_absolute_url()).status_code, 404)
        self.assertNotContains(self.client.get("/colecao/"), "Vestido Aurora")

    def test_carrinho_exige_post_e_valida_estoque(self):
        url = reverse("loja:adicionar", args=[self.produto.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.client.post(url, {"quantidade": "6"})
        self.assertFalse(self.client.session.get("carrinho"))
        self.client.post(url, {"quantidade": "2"})
        self.assertEqual(next(iter(self.client.session["carrinho"].values()))["quantidade"], 2)

    def test_variacao_de_outro_produto_e_rejeitada(self):
        p2 = Produto.objects.create(titulo="Outro", slug="outro", categoria=self.cat, preco=50)
        v = Variacao.objects.create(produto=p2, tamanho="M", estoque=2)
        with self.assertRaises(ValidationError):
            Carrinho(self.client.session).adicionar(self.produto, v.pk)

    def test_produto_com_variacao_exige_escolha(self):
        Variacao.objects.create(produto=self.produto, tamanho="M", estoque=2)
        with self.assertRaises(ValidationError):
            Carrinho(self.client.session).adicionar(self.produto)

    def test_alterar_carrinho_invalida_cotacao_e_pedido_anterior(self):
        s = self.client.session
        s["cotacao"] = {"cep": "02020000"}
        s["pedido_checkout"] = str(uuid.uuid4())
        s["checkout_nonce"] = str(uuid.uuid4())
        Carrinho(s).adicionar(self.produto)
        self.assertNotIn("cotacao", s)
        self.assertNotIn("pedido_checkout", s)
        self.assertNotIn("checkout_nonce", s)

    def test_criar_pedido_reserva_estoque_e_salva_snapshot(self):
        p = self.pedido(quantidade=2)
        self.produto.refresh_from_db()
        self.assertEqual(self.produto.estoque, 3)
        self.assertEqual(p.total, Decimal("215.00"))
        self.assertEqual(p.itens.get().nome, "Vestido Aurora")
        self.assertEqual(Notificacao.objects.filter(pedido=p).count(), 2)
        self.assertEqual(p.dados_cliente["cep"], "02020000")

    def test_preco_fica_registrado_no_pedido(self):
        p = self.pedido()
        self.produto.preco = 500
        self.produto.save()
        self.assertEqual(p.itens.get().preco, Decimal("100.00"))
        self.assertEqual(p.total, Decimal("115.00"))

    def test_reserva_de_variacao_nao_mexe_no_estoque_base(self):
        v = Variacao.objects.create(produto=self.produto, tamanho="M", cor="Verde", estoque=2)
        p = criar_pedido(self.linhas(2, v), self.dados, self.frete, None, uuid.uuid4())
        v.refresh_from_db()
        self.produto.refresh_from_db()
        self.assertEqual(v.estoque, 0)
        self.assertEqual(self.produto.estoque, 5)
        self.assertEqual(p.itens.get().opcao, "M · Verde")

    def test_checkout_idempotente_nao_reserva_duas_vezes(self):
        key = uuid.uuid4()
        primeiro = self.pedido(chave=key)
        segundo = self.pedido(chave=key)
        self.assertEqual(primeiro.pk, segundo.pk)
        self.produto.refresh_from_db()
        self.assertEqual(self.produto.estoque, 4)

    def test_estoque_insuficiente_desfaz_pedido_inteiro(self):
        with self.assertRaises(ValidationError):
            self.pedido(quantidade=6)
        self.assertEqual(Pedido.objects.count(), 0)
        self.assertEqual(Notificacao.objects.count(), 0)

    def test_cupom_percentual_e_limite_de_reservas(self):
        c = Cupom.objects.create(codigo="BEMVINDA", valor=10, limite_uso=1)
        p = self.pedido(cupom=c.codigo)
        self.assertEqual(p.total, Decimal("105.00"))
        with self.assertRaises(ValidationError):
            self.pedido(cupom=c.codigo)
        self.assertEqual(Pedido.objects.count(), 1)

    def test_cupom_inativo_expirado_minimo_e_percentual(self):
        c = Cupom.objects.create(codigo="VIP", valor=10, ativo=False)
        with self.assertRaises(ValidationError):
            validar_cupom("VIP", Decimal(100))
        c.ativo, c.minimo = True, 200
        c.save()
        with self.assertRaises(ValidationError):
            validar_cupom("VIP", Decimal(100))
        c.tipo, c.valor = Cupom.Tipo.PERCENTUAL, 101
        with self.assertRaises(ValidationError):
            c.full_clean()

    def test_cupom_fixo_nao_gera_subtotal_negativo(self):
        c = Cupom.objects.create(codigo="PRESENTE", tipo="valor", valor=500)
        self.assertEqual(c.desconto(Decimal(100)), Decimal("100.00"))

    def test_expiracao_devolve_estoque_apenas_uma_vez(self):
        p = self.pedido()
        Pedido.objects.filter(pk=p.pk).update(reserva_ate=timezone.now() - timedelta(seconds=1))
        self.assertEqual(expirar_reservas(), 1)
        self.assertEqual(expirar_reservas(), 0)
        self.produto.refresh_from_db()
        self.assertEqual(self.produto.estoque, 5)

    def test_visitante_nao_sobrescreve_cliente_existente(self):
        self.pedido()
        self.dados["nome"] = "Outro nome"
        p = self.pedido()
        self.assertEqual(Cliente.objects.get().nome, "Cliente Teste")
        self.assertEqual(p.dados_cliente["nome"], "Outro nome")

    @override_settings(
        INFINITEPAY_HANDLE="hellengace", INFINITEPAY_API_KEY="api-key", PUBLIC_BASE_URL="https://loja.example"
    )
    @patch("loja.services.integracoes.post_json")
    def test_payload_infinitepay_desconto_frete_e_centavos(self, post):
        Cupom.objects.create(codigo="VIP", valor=10)
        p = self.pedido(cupom="VIP")
        post.return_value = {"url": "https://checkout.infinitepay.io/pagamento"}
        url = gerar_link(p.pk)
        self.assertTrue(url.startswith("https://checkout.infinitepay.io/"))
        payload = post.call_args.args[1]
        self.assertEqual(sum(i["price"] * i["quantity"] for i in payload["items"]), 10500)
        self.assertEqual(payload["order_nsu"], str(p.pk))
        self.assertEqual(payload["webhook_url"], "https://loja.example/webhooks/infinitepay/")
        self.assertTrue(payload["options"]["single_payment"])
        gerar_link(p.pk)
        self.assertEqual(post.call_count, 1)

    @override_settings(INFINITEPAY_HANDLE="hellengace")
    @patch("loja.services.integracoes.post_json", return_value={"url": "https://malicioso.example/checkout"})
    def test_link_externo_inesperado_rejeitado(self, post):
        with self.assertRaises(IntegracaoErro):
            InfinitePay().criar_link(self.pedido())

    def test_webhook_persiste_sem_confiar_no_paid_do_payload(self):
        p = self.pedido()
        payload = {
            "order_nsu": str(p.pk),
            "invoice_slug": "invoice",
            "transaction_nsu": "tx",
            "paid": True,
            "amount": 1,
        }
        response = self.client.post(
            "/webhooks/infinitepay/", json.dumps(payload), content_type="application/json"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(WebhookPagamento.objects.count(), 1)
        self.assertEqual(Pagamento.objects.count(), 0)
        p.refresh_from_db()
        self.assertEqual(p.status, Pedido.Status.PENDENTE)
        self.client.post("/webhooks/infinitepay/", json.dumps(payload), content_type="application/json")
        self.assertEqual(WebhookPagamento.objects.count(), 1)

    def test_webhook_json_invalido_ou_pedido_desconhecido(self):
        for payload in ("not-json", "[]", json.dumps({"order_nsu": str(uuid.uuid4())})):
            self.assertEqual(
                self.client.post(
                    "/webhooks/infinitepay/", payload, content_type="application/json"
                ).status_code,
                400,
            )

    @patch("loja.services.pedidos.InfinitePay.verificar")
    def test_confirmacao_idempotente_salva_pagamento_e_cupom_uma_vez(self, check):
        c = Cupom.objects.create(codigo="VIP", valor=10)
        p = self.pedido(cupom="VIP")
        e = self.evento(p)
        check.return_value = self.resposta(10500)
        processar_pagamento(e.pk)
        processar_pagamento(e.pk)
        p.refresh_from_db()
        c.refresh_from_db()
        self.produto.refresh_from_db()
        self.assertEqual(p.status, Pedido.Status.PAGO)
        self.assertEqual(c.usos, 1)
        self.assertEqual(self.produto.estoque, 4)
        self.assertEqual(p.pagamentos.count(), 1)
        self.assertEqual(p.notificacoes.filter(evento="pagamento_confirmado").count(), 2)

    @patch("loja.services.pedidos.InfinitePay.verificar")
    def test_pagamento_com_valor_incorreto_nao_e_confirmado(self, check):
        e = self.evento()
        check.return_value = self.resposta(1)
        with self.assertRaises(IntegracaoErro):
            processar_pagamento(e.pk)
        self.assertEqual(Pagamento.objects.count(), 0)

    @patch("loja.services.pedidos.InfinitePay.verificar")
    def test_paid_false_nao_confirma(self, check):
        e = self.evento()
        check.return_value = dict(success=True, paid=False)
        with self.assertRaises(IntegracaoErro):
            processar_pagamento(e.pk)
        self.assertEqual(Pagamento.objects.count(), 0)

    @patch("loja.services.pedidos.InfinitePay.verificar")
    def test_taxa_do_cartao_pode_aumentar_valor_pago(self, check):
        e = self.evento()
        check.return_value = self.resposta()
        processar_pagamento(e.pk)
        self.assertEqual(Pagamento.objects.get().valor_pago, Decimal("115.10"))

    @patch("loja.services.pedidos.InfinitePay.verificar")
    def test_pagamento_tardio_reserva_novamente_se_houver_estoque(self, check):
        p = self.pedido()
        Pedido.objects.filter(pk=p.pk).update(reserva_ate=timezone.now() - timedelta(minutes=1))
        expirar_reservas()
        check.return_value = self.resposta()
        processar_pagamento(self.evento(p).pk)
        p.refresh_from_db()
        self.produto.refresh_from_db()
        self.assertEqual(p.status, Pedido.Status.PAGO)
        self.assertEqual(self.produto.estoque, 4)

    @patch("loja.services.pedidos.InfinitePay.verificar")
    def test_pagamento_tardio_sem_estoque_pede_revisao(self, check):
        p = self.pedido()
        Pedido.objects.filter(pk=p.pk).update(reserva_ate=timezone.now() - timedelta(minutes=1))
        expirar_reservas()
        Produto.objects.filter(pk=self.produto.pk).update(estoque=0)
        check.return_value = self.resposta()
        processar_pagamento(self.evento(p).pk)
        p.refresh_from_db()
        self.assertEqual(p.status, Pedido.Status.REVISAO)
        self.assertIsNotNone(p.pago_em)
        self.assertFalse(p.estoque_reservado)

    @patch("loja.services.pedidos.InfinitePay.verificar")
    def test_segundo_pagamento_real_fica_registrado_para_revisao(self, check):
        p = self.pedido()
        check.return_value = self.resposta()
        processar_pagamento(self.evento(p).pk)
        processar_pagamento(self.evento(p, "transacao-2").pk)
        self.assertEqual(Pagamento.objects.count(), 2)
        self.assertEqual(p.notificacoes.filter(evento="pagamento_duplicado").count(), 1)

    @override_settings(MELHOR_ENVIO_TOKEN="token", MELHOR_ENVIO_USER_AGENT="Hellengace (dev@example.com)")
    @patch("loja.services.integracoes.post_json")
    def test_cotacao_usa_custom_price_e_descarta_servico_com_erro(self, post):
        post.return_value = [
            {
                "id": 1,
                "name": "PAC",
                "price": "10.00",
                "custom_price": "12.90",
                "delivery_time": 3,
                "custom_delivery_time": 4,
                "company": {"name": "Correios"},
            },
            {"id": 2, "error": "Não disponível"},
        ]
        options = MelhorEnvio().cotar(self.linhas(2), "02020000", self.config)
        self.assertEqual(options[0]["preco"], "12.90")
        self.assertEqual(options[0]["prazo"], 4)
        payload = post.call_args.args[1]
        self.assertEqual(payload["products"][0]["quantity"], 2)
        self.assertEqual(payload["products"][0]["weight"], 0.3)

    def test_checkout_sem_cotacao_volta_para_sacola(self):
        self.client.post(reverse("loja:adicionar", args=[self.produto.pk]), {"quantidade": 1})
        self.assertRedirects(self.client.get("/checkout/"), "/sacola/")

    def test_checkout_com_cotacao_renderiza(self):
        self.cotacao_session()
        response = self.client.get("/checkout/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Selecione a entrega")

    def test_cotacao_expirada_impede_checkout(self):
        self.cotacao_session()
        s = self.client.session
        c = s["cotacao"]
        c["criada"] -= 601
        s["cotacao"] = c
        s.save()
        self.assertRedirects(self.client.get("/checkout/"), "/sacola/")

    @patch("loja.views.gerar_link", return_value="https://checkout.infinitepay.io/test")
    def test_checkout_ignora_total_enviado_e_reutiliza_pedido(self, link):
        key = self.cotacao_session()
        data = {**self.dados, "chave": key, "servico": "1", "termos": "on", "total": ".01", "frete": ".01"}
        response = self.client.post("/checkout/", data)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.url.startswith("https://checkout.infinitepay.io/"))
        self.assertEqual(Pedido.objects.get().total, Decimal("115.00"))
        self.client.post("/checkout/", data)
        self.assertEqual(Pedido.objects.count(), 1)
        self.assertFalse(Assinante.objects.exists())

    def test_checkout_cep_diferente_e_frete_forjado_sao_rejeitados(self):
        key = self.cotacao_session()
        response = self.client.post(
            "/checkout/", {**self.dados, "chave": key, "servico": "999", "termos": "on"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Pedido.objects.exists())
        response = self.client.post(
            "/checkout/", {**self.dados, "cep": "01001000", "chave": key, "servico": "1", "termos": "on"}
        )
        self.assertContains(response, "difere da cotação")
        self.assertFalse(Pedido.objects.exists())

    def test_newsletter_exige_consentimento_e_normaliza_telefone(self):
        self.client.post("/novidades/", {"email": "novo@example.com"})
        self.assertFalse(Assinante.objects.exists())
        data = {
            "nome": "Teste",
            "email": "NOVO@example.com",
            "telefone": "(11) 98888-7777",
            "consentimento": "on",
        }
        self.client.post("/novidades/", data)
        self.client.post("/novidades/", data)
        a = Assinante.objects.get()
        self.assertEqual(a.telefone, "5511988887777")
        self.assertEqual(a.email, "novo@example.com")
        self.assertTrue(a.consentimento)

    def test_descadastro_precisa_confirmacao_post(self):
        a = Assinante.objects.create(email="novo@example.com", consentimento=True)
        url = reverse("loja:descadastrar", args=[a.token])
        self.client.get(url)
        a.refresh_from_db()
        self.assertTrue(a.ativo)
        self.client.post(url)
        a.refresh_from_db()
        self.assertFalse(a.ativo)

    def test_paginas_pedido_sao_privadas_por_token(self):
        p = self.pedido()
        self.assertEqual(self.client.get(reverse("loja:pedido", args=[p.pk])).status_code, 404)
        response = self.client.get(p.get_absolute_url())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Referrer-Policy"], "no-referrer")
        self.assertNotContains(response, self.dados["email"])

    def test_dashboard_e_relatorios_exigem_permissoes(self):
        self.assertEqual(self.client.get("/painel/").status_code, 302)
        user = User.objects.create_user("atendimento", password="test-password")
        self.client.force_login(user)
        self.assertEqual(self.client.get("/painel/relatorios/").status_code, 403)
        user.user_permissions.add(Permission.objects.get(codename="ver_dashboard"))
        self.assertEqual(self.client.get("/painel/").status_code, 200)
        self.assertEqual(self.client.get("/painel/relatorios/").status_code, 403)

    def test_dashboard_relatorios_e_csv_contam_somente_pagos(self):
        user = User.objects.create_superuser("gestor", "gestor@example.com", "test-password")
        self.client.force_login(user)
        p = self.pedido()
        Pedido.objects.filter(pk=p.pk).update(pago_em=timezone.now(), status="pago")
        self.pedido()
        response = self.client.get("/painel/")
        self.assertEqual(response.context["vendas"], 1)
        self.assertEqual(response.context["receita"], Decimal("115.00"))
        self.assertEqual(self.client.get("/painel/relatorios/").status_code, 200)
        csv_response = self.client.get("/painel/relatorios/?exportar=vendas")
        self.assertIn("text/csv", csv_response["Content-Type"])
        self.assertIn("Cliente Teste", csv_response.content.decode("utf-8-sig"))
        self.assertEqual(csv_response.content.decode("utf-8-sig").count("Cliente Teste"), 1)

    @override_settings(DAPI_TOKEN="test-key", DAPI_INSTANCE_ID="sessao-1")
    @patch("loja.services.integracoes.post_json", return_value={"success": True})
    def test_dapi_endpoint_auth_e_payload_oficiais(self, post):
        DAPI().enviar("5511988887777", "Pedido confirmado")
        self.assertEqual(post.call_args.args[0], "https://api.d-api.cloud/api/v1/messages/send/text")
        self.assertEqual(post.call_args.args[1]["sessionId"], "sessao-1")
        self.assertEqual(post.call_args.args[2]["Authorization"], "test-key")

    @patch("loja.services.integracoes.DAPI.enviar", side_effect=IntegracaoErro("temporário"))
    def test_fila_preserva_falhas_e_agenda_nova_tentativa(self, enviar):
        self.pedido()
        call_command("processar_filas", verbosity=0)
        self.assertEqual(Notificacao.objects.filter(tentativas=1, enviada_em=None).count(), 2)
        self.assertEqual(Notificacao.objects.filter(ultimo_erro="temporário").count(), 2)

    @patch("loja.services.integracoes.DAPI.enviar", return_value={"success": True})
    def test_fila_nao_reenvia_avisos_entregues(self, enviar):
        self.pedido()
        call_command("processar_filas", verbosity=0)
        call_command("processar_filas", verbosity=0)
        self.assertEqual(enviar.call_count, 2)

    def test_csrf_necessario_no_carrinho_mas_webhook_aceita_servidor(self):
        client = Client(enforce_csrf_checks=True)
        self.assertEqual(
            client.post(reverse("loja:adicionar", args=[self.produto.pk]), {"quantidade": 1}).status_code, 403
        )
        p = self.pedido()
        payload = {"order_nsu": str(p.pk), "invoice_slug": "invoice", "transaction_nsu": "tx"}
        self.assertEqual(
            client.post(
                "/webhooks/infinitepay/", json.dumps(payload), content_type="application/json"
            ).status_code,
            200,
        )

    def test_pagamento_antigo_nao_apaga_sacola_nova(self):
        p = self.pedido()
        Pedido.objects.filter(pk=p.pk).update(pago_em=timezone.now(), status="pago")
        s = self.client.session
        s["carrinho"] = {
            f"{self.produto.pk}:0": {"produto": self.produto.pk, "variacao": None, "quantidade": 1}
        }
        s["pedido_checkout"] = str(p.pk)
        s["checkout_nonce"] = str(uuid.uuid4())
        s.save()
        self.client.get(p.get_absolute_url())
        self.assertTrue(self.client.session.get("carrinho"))

    def test_pagamento_atual_limpa_apenas_a_sua_sacola(self):
        p = self.pedido()
        Pedido.objects.filter(pk=p.pk).update(pago_em=timezone.now(), status="pago")
        s = self.client.session
        s["carrinho"] = {
            f"{self.produto.pk}:0": {"produto": self.produto.pk, "variacao": None, "quantidade": 1}
        }
        s["pedido_checkout"] = str(p.pk)
        s["checkout_nonce"] = str(p.chave_checkout)
        s.save()
        self.client.get(p.get_absolute_url())
        self.assertFalse(self.client.session.get("carrinho"))

    def test_remover_cupom_invalida_checkout_anterior(self):
        s = self.client.session
        s["cupom"] = "VIP"
        s["checkout_nonce"] = str(uuid.uuid4())
        s["pedido_checkout"] = str(uuid.uuid4())
        s.save()
        self.client.post("/sacola/cupom/", {"codigo": ""})
        self.assertNotIn("cupom", self.client.session)
        self.assertNotIn("checkout_nonce", self.client.session)
        self.assertNotIn("pedido_checkout", self.client.session)

    def test_ranking_agrupa_produto_mesmo_apos_alterar_nome(self):
        user = User.objects.create_superuser("relatorios", "relatorios@example.com", "test-password")
        p1 = self.pedido()
        self.produto.titulo = "Vestido Aurora Renomeado"
        self.produto.save()
        p2 = self.pedido(quantidade=2)
        Pedido.objects.filter(pk__in=[p1.pk, p2.pk]).update(pago_em=timezone.now(), status="pago")
        self.client.force_login(user)
        response = self.client.get("/painel/relatorios/")
        produtos = list(response.context["produtos"])
        self.assertEqual(len(produtos), 1)
        self.assertEqual(produtos[0]["unidades"], 3)
        self.assertEqual(p1.itens.get().nome, "Vestido Aurora")
