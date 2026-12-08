import uuid
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, RegexValidator
from django.db import models
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

cep_validator = RegexValidator(r"^\d{8}$", "Informe o CEP com 8 números.")
phone_validator = RegexValidator(r"^\+?[1-9]\d{9,14}$", "Informe o telefone com DDD, apenas números.")
positive_money = [MinValueValidator(Decimal("0.01"))]


class ConfiguracaoLoja(models.Model):
    nome = models.CharField(max_length=70, default="Hellengace")
    slogan = models.CharField(max_length=150, default="Elegância que acompanha você.")
    whatsapp = models.CharField(
        max_length=16,
        blank=True,
        validators=[phone_validator],
        help_text="Número da loja com país e DDD. Ex.: 5511999999999",
    )
    whatsapp_gestor = models.CharField(max_length=16, blank=True, validators=[phone_validator])
    email = models.EmailField(blank=True)
    instagram = models.URLField(blank=True)
    cep_origem = models.CharField(max_length=8, blank=True, validators=[cep_validator])
    razao_social = models.CharField(max_length=150, blank=True)
    documento = models.CharField("CPF/CNPJ", max_length=20, blank=True)
    endereco_comercial = models.CharField(max_length=250, blank=True)
    aviso_topo = models.CharField(max_length=160, default="Peças especiais. Escolhas que ficam.")

    class Meta:
        verbose_name = "configuração da loja"
        verbose_name_plural = "configuração da loja"

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    def __str__(self):
        return self.nome


class Categoria(models.Model):
    nome = models.CharField(max_length=60)
    slug = models.SlugField(unique=True)
    descricao = models.CharField(max_length=200, blank=True)
    ordem = models.PositiveSmallIntegerField(default=0)
    ativa = models.BooleanField(default=True)

    class Meta:
        ordering = ["ordem", "nome"]

    def __str__(self):
        return self.nome


class Produto(models.Model):
    titulo = models.CharField("nome do produto", max_length=150)
    slug = models.SlugField(unique=True, max_length=170)
    categoria = models.ForeignKey(Categoria, on_delete=models.PROTECT, related_name="produtos")
    descricao = models.TextField(blank=True)
    composicao = models.CharField("composição e cuidados", max_length=400, blank=True)
    preco = models.DecimalField("valor", max_digits=10, decimal_places=2, validators=positive_money)
    preco_anterior = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True, validators=positive_money
    )
    estoque = models.PositiveIntegerField(default=0, help_text="Para produtos sem variações.")
    img = models.ImageField("foto 1", upload_to="loja/produtos/", blank=True)
    img2 = models.ImageField("foto 2", upload_to="loja/produtos/", blank=True)
    img3 = models.ImageField("foto 3", upload_to="loja/produtos/", blank=True)
    img4 = models.ImageField("foto 4", upload_to="loja/produtos/", blank=True)
    imagem_demo = models.CharField(max_length=180, blank=True, editable=False)
    ativo = models.BooleanField(default=True)
    destaque = models.BooleanField(default=False)
    etiqueta = models.CharField(max_length=30, blank=True)
    peso = models.DecimalField(
        "peso (kg)", max_digits=7, decimal_places=3, default=Decimal("0.300"), validators=positive_money
    )
    altura = models.PositiveSmallIntegerField("altura (cm)", default=4, validators=[MinValueValidator(1)])
    largura = models.PositiveSmallIntegerField("largura (cm)", default=20, validators=[MinValueValidator(1)])
    comprimento = models.PositiveSmallIntegerField(
        "comprimento (cm)", default=25, validators=[MinValueValidator(1)]
    )
    origem_legado = models.CharField(max_length=70, unique=True, null=True, blank=True, editable=False)
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-destaque", "-criado_em"]
        constraints = [models.CheckConstraint(condition=Q(preco__gt=0), name="produto_preco_positivo")]

    def __str__(self):
        return self.titulo

    def get_absolute_url(self):
        return reverse("loja:produto", args=[self.slug])

    @property
    def estoque_disponivel(self):
        variants = list(self.variacoes.all())
        return sum(v.estoque for v in variants if v.ativa) if variants else self.estoque

    @property
    def fotos(self):
        return [img for img in (self.img, self.img2, self.img3, self.img4) if img]


class Variacao(models.Model):
    produto = models.ForeignKey(Produto, on_delete=models.CASCADE, related_name="variacoes")
    tamanho = models.CharField(max_length=20, blank=True)
    cor = models.CharField(max_length=50, blank=True)
    estoque = models.PositiveIntegerField(default=0)
    sku = models.CharField(max_length=80, unique=True, null=True, blank=True)
    ativa = models.BooleanField(default=True)

    class Meta:
        verbose_name = "variação"
        verbose_name_plural = "variações"
        constraints = [models.UniqueConstraint(fields=["produto", "tamanho", "cor"], name="variacao_unica")]
        ordering = ["id"]

    def __str__(self):
        return " · ".join(v for v in [self.tamanho, self.cor] if v) or "Único"


class Cliente(models.Model):
    nome = models.CharField(max_length=150)
    email = models.EmailField(unique=True)
    telefone = models.CharField(max_length=16, validators=[phone_validator])
    tamanho = models.CharField(max_length=20, blank=True)
    cor_preferencia = models.CharField("cor de preferência", max_length=50, blank=True)
    cep = models.CharField(max_length=8, validators=[cep_validator])
    rua = models.CharField(max_length=180)
    numero = models.CharField(max_length=20)
    complemento = models.CharField(max_length=100, blank=True)
    bairro = models.CharField(max_length=80)
    cidade = models.CharField(max_length=80)
    estado = models.CharField(max_length=2, validators=[RegexValidator(r"^[A-Z]{2}$")])
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["nome"]

    def __str__(self):
        return self.nome


class Cupom(models.Model):
    class Tipo(models.TextChoices):
        PERCENTUAL = "percentual", "Percentual (%)"
        VALOR = "valor", "Valor em reais"

    codigo = models.CharField(
        max_length=32,
        unique=True,
        validators=[RegexValidator(r"^[A-Z0-9_-]+$", "Use letras maiúsculas, números, _ ou -.")],
    )
    tipo = models.CharField(max_length=12, choices=Tipo.choices, default=Tipo.PERCENTUAL)
    valor = models.DecimalField(max_digits=10, decimal_places=2, validators=positive_money)
    minimo = models.DecimalField(
        "compra mínima", max_digits=10, decimal_places=2, default=0, validators=[MinValueValidator(0)]
    )
    inicio = models.DateTimeField(default=timezone.now)
    fim = models.DateTimeField(null=True, blank=True)
    limite_uso = models.PositiveIntegerField(null=True, blank=True, validators=[MinValueValidator(1)])
    usos = models.PositiveIntegerField(default=0, editable=False)
    ativo = models.BooleanField(default=True)

    def clean(self):
        if self.tipo == self.Tipo.PERCENTUAL and self.valor and self.valor > 100:
            raise ValidationError({"valor": "O percentual máximo é 100."})
        if self.fim and self.fim <= self.inicio:
            raise ValidationError({"fim": "O fim deve ser posterior ao início."})

    def save(self, *args, **kwargs):
        self.codigo = self.codigo.upper().strip()
        super().save(*args, **kwargs)

    def desconto(self, subtotal):
        value = subtotal * self.valor / 100 if self.tipo == self.Tipo.PERCENTUAL else self.valor
        return min(subtotal, value).quantize(Decimal("0.01"))

    @property
    def disponivel(self):
        now = timezone.now()
        return (
            self.ativo
            and self.inicio <= now
            and (not self.fim or self.fim > now)
            and (self.limite_uso is None or self.usos < self.limite_uso)
        )

    def __str__(self):
        return self.codigo


class Campanha(models.Model):
    nome = models.CharField(max_length=100)
    titulo = models.CharField(max_length=150)
    texto = models.TextField(blank=True)
    imagem = models.ImageField(upload_to="loja/campanhas/", blank=True)
    cupom = models.ForeignKey(Cupom, on_delete=models.SET_NULL, null=True, blank=True)
    inicio = models.DateTimeField(default=timezone.now)
    fim = models.DateTimeField(null=True, blank=True)
    ativa = models.BooleanField(default=True)
    exibir_popup = models.BooleanField(default=False)

    def clean(self):
        if self.fim and self.fim <= self.inicio:
            raise ValidationError({"fim": "O fim deve ser posterior ao início."})

    def __str__(self):
        return self.nome


class Destaque(models.Model):
    titulo = models.CharField(max_length=120)
    subtitulo = models.CharField(max_length=220, blank=True)
    imagem = models.ImageField(upload_to="loja/destaques/", blank=True)
    texto_botao = models.CharField(max_length=40, default="Descobrir a coleção")
    link = models.CharField(
        max_length=250,
        default="/colecao/",
        validators=[RegexValidator(r"^(/(?!/)|https://)", "Use um caminho da loja ou uma URL HTTPS.")],
    )
    ordem = models.PositiveSmallIntegerField(default=0)
    ativo = models.BooleanField(default=True)

    class Meta:
        ordering = ["ordem", "id"]

    def __str__(self):
        return self.titulo


class Assinante(models.Model):
    nome = models.CharField(max_length=100, blank=True)
    email = models.EmailField(unique=True)
    telefone = models.CharField(max_length=16, blank=True, validators=[phone_validator])
    consentimento = models.BooleanField(default=False)
    ativo = models.BooleanField(default=True)
    token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    origem = models.CharField(max_length=60, default="site")
    criado_em = models.DateTimeField(auto_now_add=True)
    consentido_em = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = "assinante de novidades"
        verbose_name_plural = "lista de novidades"

    def __str__(self):
        return self.email


class Pedido(models.Model):
    class Status(models.TextChoices):
        PENDENTE = "pendente", "Aguardando pagamento"
        PAGO = "pago", "Pagamento confirmado"
        ENVIADO = "enviado", "Enviado"
        ENTREGUE = "entregue", "Entregue"
        EXPIRADO = "expirado", "Reserva expirada"
        REVISAO = "revisao", "Pagamento recebido · revisar estoque"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    chave_checkout = models.UUIDField(unique=True, editable=False)
    cliente = models.ForeignKey(Cliente, on_delete=models.PROTECT, related_name="pedidos")
    dados_cliente = models.JSONField(default=dict, editable=False)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDENTE)
    subtotal = models.DecimalField(max_digits=12, decimal_places=2)
    desconto = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    frete = models.DecimalField(max_digits=10, decimal_places=2)
    total = models.DecimalField(max_digits=12, decimal_places=2)
    cupom = models.ForeignKey(Cupom, on_delete=models.PROTECT, null=True, blank=True)
    codigo_cupom = models.CharField(max_length=32, blank=True)
    frete_servico = models.CharField(max_length=100)
    frete_cotacao = models.JSONField(default=dict, editable=False)
    link_pagamento = models.URLField(max_length=700, blank=True)
    rastreio = models.CharField(max_length=100, blank=True)
    estoque_reservado = models.BooleanField(default=True, editable=False)
    reserva_ate = models.DateTimeField()
    criado_em = models.DateTimeField(auto_now_add=True)
    pago_em = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-criado_em"]
        permissions = [
            ("ver_dashboard", "Pode visualizar dashboard e saldo de vendas"),
            ("ver_relatorios", "Pode visualizar e exportar relatórios"),
        ]
        constraints = [models.CheckConstraint(condition=Q(total__gte=0), name="pedido_total_nao_negativo")]

    @property
    def numero(self):
        return str(self.pk).split("-")[0].upper()

    def get_absolute_url(self):
        return reverse("loja:pedido", args=[self.token])

    def __str__(self):
        return f"#{self.numero}"


class ItemPedido(models.Model):
    pedido = models.ForeignKey(Pedido, on_delete=models.CASCADE, related_name="itens")
    produto = models.ForeignKey(Produto, on_delete=models.PROTECT)
    variacao = models.ForeignKey(Variacao, on_delete=models.PROTECT, null=True, blank=True)
    nome = models.CharField(max_length=150)
    opcao = models.CharField(max_length=100, blank=True)
    preco = models.DecimalField(max_digits=10, decimal_places=2)
    quantidade = models.PositiveIntegerField(validators=[MinValueValidator(1)])

    @property
    def total(self):
        return self.preco * self.quantidade


class Pagamento(models.Model):
    pedido = models.ForeignKey(Pedido, on_delete=models.PROTECT, related_name="pagamentos")
    transaction_nsu = models.CharField(max_length=120, unique=True)
    invoice_slug = models.CharField(max_length=120)
    valor = models.DecimalField("valor original", max_digits=12, decimal_places=2)
    valor_pago = models.DecimalField(max_digits=12, decimal_places=2)
    metodo = models.CharField(max_length=30)
    parcelas = models.PositiveSmallIntegerField(default=1)
    resposta_verificada = models.JSONField(default=dict, editable=False)
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-criado_em"]

    def __str__(self):
        return self.transaction_nsu


class Notificacao(models.Model):
    pedido = models.ForeignKey(Pedido, on_delete=models.CASCADE, related_name="notificacoes")
    evento = models.CharField(max_length=40)
    destinatario = models.CharField(max_length=16)
    publico = models.CharField(max_length=12, choices=[("cliente", "Cliente"), ("gestor", "Gestor")])
    mensagem = models.TextField()
    tentativas = models.PositiveSmallIntegerField(default=0)
    enviada_em = models.DateTimeField(null=True, blank=True)
    proxima_tentativa = models.DateTimeField(default=timezone.now)
    ultimo_erro = models.CharField(max_length=250, blank=True)
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "aviso de WhatsApp"
        verbose_name_plural = "avisos de WhatsApp"
        constraints = [models.UniqueConstraint(fields=["pedido", "evento", "publico"], name="aviso_unico")]


class WebhookPagamento(models.Model):
    pedido = models.ForeignKey(Pedido, on_delete=models.CASCADE)
    transaction_nsu = models.CharField(max_length=120)
    invoice_slug = models.CharField(max_length=120)
    processado_em = models.DateTimeField(null=True, blank=True)
    tentativas = models.PositiveIntegerField(default=0)
    ultimo_erro = models.CharField(max_length=250, blank=True)
    proxima_tentativa = models.DateTimeField(default=timezone.now)
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "evento de pagamento"
        constraints = [
            models.UniqueConstraint(
                fields=["pedido", "transaction_nsu", "invoice_slug"], name="webhook_pagamento_unico"
            )
        ]
