"""Compatibilidade opcional com descrições do catálogo antigo."""

import os


def _gerar(prompt):
    from google import genai  # Dependência opcional; não é necessária para a loja.

    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    return client.models.generate_content(
        model=os.getenv("GEMINI_MODEL", "gemini-2.0-flash"), contents=prompt
    ).text


def get_descricao(modelo, cor):
    return _gerar(f"Descreva para venda o sapato {modelo}, cor {cor}, em até 250 caracteres.")


def get_descricao_ternos(modelo):
    return _gerar(f"Descreva para venda o terno {modelo} em até 250 caracteres.")
