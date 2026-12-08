import re

from django import forms
from django.core.exceptions import ValidationError

from .models import Assinante, Cliente

ESTADOS = "AC AL AP AM BA CE DF ES GO MA MT MS MG PA PB PR PE PI RJ RN RS RO RR SC SP SE TO".split()


def normalizar_telefone(value):
    value = re.sub(r"[^\d]", "", value)
    if len(value) in (10, 11):
        value = "55" + value
    if not re.fullmatch(r"[1-9]\d{9,14}", value):
        raise ValidationError("Informe um telefone válido com DDD.")
    return value


class CheckoutForm(forms.Form):
    nome = forms.CharField(
        label="Nome completo", max_length=150, widget=forms.TextInput(attrs={"autocomplete": "name"})
    )
    email = forms.EmailField(label="E-mail", widget=forms.EmailInput(attrs={"autocomplete": "email"}))
    telefone = forms.CharField(
        label="WhatsApp com DDD",
        max_length=24,
        widget=forms.TextInput(attrs={"autocomplete": "tel", "inputmode": "tel"}),
    )
    tamanho = forms.CharField(label="Seu tamanho (opcional)", max_length=20, required=False)
    cor_preferencia = forms.CharField(label="Cor preferida (opcional)", max_length=50, required=False)
    cep = forms.CharField(
        label="CEP",
        max_length=9,
        widget=forms.TextInput(attrs={"autocomplete": "postal-code", "inputmode": "numeric"}),
    )
    rua = forms.CharField(
        label="Rua / avenida", max_length=180, widget=forms.TextInput(attrs={"autocomplete": "address-line1"})
    )
    numero = forms.CharField(label="Número", max_length=20)
    complemento = forms.CharField(label="Complemento", max_length=100, required=False)
    bairro = forms.CharField(label="Bairro", max_length=80)
    cidade = forms.CharField(
        label="Cidade", max_length=80, widget=forms.TextInput(attrs={"autocomplete": "address-level2"})
    )
    estado = forms.ChoiceField(label="Estado", choices=[("", "Selecione")] + [(s, s) for s in ESTADOS])
    servico = forms.ChoiceField(label="Entrega", widget=forms.RadioSelect)
    chave = forms.UUIDField(widget=forms.HiddenInput)
    novidades = forms.BooleanField(label="Quero receber novidades e campanhas da loja.", required=False)
    termos = forms.BooleanField(label="Li e aceito os termos de compra e a política de privacidade.")

    def __init__(self, *args, opcoes=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["servico"].choices = [
            (o["id"], f"{o['nome']} · R$ {o['preco'].replace('.', ',')} · até {o['prazo']} dias úteis")
            for o in opcoes
        ]

    def clean_email(self):
        return self.cleaned_data["email"].lower().strip()

    def clean_telefone(self):
        return normalizar_telefone(self.cleaned_data["telefone"])

    def clean_cep(self):
        value = re.sub(r"[-\s]", "", self.cleaned_data["cep"])
        if not re.fullmatch(r"\d{8}", value):
            raise ValidationError("Informe o CEP com 8 números.")
        return value

    def dados_cliente(self):
        return {
            f.name: self.cleaned_data[f.name] for f in Cliente._meta.fields if f.name in self.cleaned_data
        }


class NewsletterForm(forms.ModelForm):
    consentimento = forms.BooleanField(label="Aceito receber novidades e ofertas da Hellengace.")

    class Meta:
        model = Assinante
        fields = ["nome", "email", "telefone", "consentimento"]

    def clean_email(self):
        return self.cleaned_data["email"].lower().strip()

    def clean_telefone(self):
        value = self.cleaned_data.get("telefone")
        return normalizar_telefone(value) if value else ""

    def validate_unique(self):
        # A resposta pública é a mesma para e-mails novos ou já cadastrados.
        pass
