"""Perguntas ao vault (RAG): a busca híbrida escolhe os trechos, o LLM (GLM na DGX01) responde
citando as fontes como [1], [2]… Os dados só vão para o servidor configurado em CORTEX_LLM_URL.
"""

from __future__ import annotations

import json
import os
import re
import ssl
import time
import urllib.error
import urllib.request

from . import consultas as c
from .config import LLM_CA, LLM_KEY_ENV, LLM_MAX_TOKENS, LLM_MODEL, LLM_URL
from .embed import resumo_http

_SSL = ssl.create_default_context(cafile=LLM_CA) if LLM_CA else None
MAX_TRECHO = 2500  # caracteres por fonte enviada ao modelo

SISTEMA = """Você é o assistente do segundo cérebro do Silvio (vault Obsidian: diário, filmes, séries,
livros, projetos, estudos). Responda em português do Brasil, de forma direta e curta.
Use SOMENTE as fontes fornecidas. Cite cada afirmação com o número da fonte entre colchetes, ex.: [2].
Se as fontes não bastarem para responder, diga claramente o que falta em vez de inventar.
Hoje é {hoje}. Datas das fontes estão no formato AAAA-MM-DD."""


class LLMIndisponivel(Exception):
    pass


def configurado() -> bool:
    return bool(LLM_URL and LLM_MODEL)


def _chat(mensagens: list[dict], timeout: int = 600) -> dict:
    corpo = json.dumps({"model": LLM_MODEL, "messages": mensagens, "max_tokens": LLM_MAX_TOKENS,
                        "stream": False}).encode()
    headers = {"Content-Type": "application/json"}
    if LLM_KEY_ENV and os.environ.get(LLM_KEY_ENV):
        headers["Authorization"] = f"Bearer {os.environ[LLM_KEY_ENV]}"
    req = urllib.request.Request(f"{LLM_URL.rstrip('/')}/chat/completions", data=corpo, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_SSL) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise LLMIndisponivel(f"{LLM_URL} ({LLM_MODEL}): {resumo_http(e)}") from e
    except Exception as e:
        raise LLMIndisponivel(f"{LLM_URL} ({LLM_MODEL}): {e}") from e


def _fontes(con, pergunta: str, tipo: str | None, de: str | None, ate: str | None, limite: int):
    r = c.buscar(con, pergunta, tipo=tipo, de=de, ate=ate, limite=limite)
    fontes = []
    for i, x in enumerate(r["resultados"], 1):
        texto = con.execute("SELECT texto FROM trechos WHERE id = ?", (x["trecho_id"],)).fetchone()[0]
        fontes.append({"n": i, "nota": x["nota"], "titulo": x["titulo"], "tipo": x["tipo"],
                       "data": x["data"], "secao": x["secao"], "texto": texto[:MAX_TRECHO]})
    return fontes, r.get("aviso")


def perguntar(con, pergunta: str, tipo: str | None = None, de: str | None = None,
              ate: str | None = None, limite: int = 8) -> dict:
    pergunta = pergunta.strip()
    if not pergunta:
        return {"pergunta": "", "resposta": "", "fontes": []}
    if not configurado():
        return {"pergunta": pergunta, "resposta": "", "fontes": [],
                "erro": "LLM não configurado (CORTEX_LLM_URL / CORTEX_LLM_MODEL em ~/.config/cortex/env)"}
    t0 = time.time()
    fontes, aviso = _fontes(con, pergunta, tipo, de, ate, limite)
    publicas = [{k: v for k, v in f.items() if k != "texto"} for f in fontes]
    if not fontes:
        return {"pergunta": pergunta, "resposta": "Não encontrei nada no vault sobre isso.", "fontes": [],
                "aviso": aviso}
    contexto = "\n\n".join(
        f"[{f['n']}] {f['titulo']} — {f['secao']} (tipo: {f['tipo']}, data: {f['data'] or 's/d'}, "
        f"nota: {f['nota']})\n{f['texto']}" for f in fontes)
    mensagens = [{"role": "system", "content": SISTEMA.format(hoje=c.hoje().isoformat())},
                 {"role": "user", "content": f"Fontes:\n\n{contexto}\n\nPergunta: {pergunta}"}]
    try:
        dados = _chat(mensagens)
    except LLMIndisponivel as e:
        return {"pergunta": pergunta, "resposta": "", "fontes": publicas, "erro": str(e), "aviso": aviso}
    escolha = dados["choices"][0]
    texto = escolha["message"].get("content") or ""
    texto = re.sub(r"<think>.*?</think>", "", texto, flags=re.S).strip()  # raciocínio embutido, se vier
    out = {"pergunta": pergunta, "resposta": texto, "fontes": publicas,
           "citadas": sorted({int(n) for n in re.findall(r"\[(\d+)\]", texto) if 0 < int(n) <= len(fontes)}),
           "segundos": round(time.time() - t0, 1), "uso": dados.get("usage")}
    if escolha.get("finish_reason") == "length":
        out["aviso"] = ("resposta cortada: o modelo atingiu o limite de geração (o raciocínio conta); "
                        "aumente CORTEX_LLM_MAX_TOKENS")
        if not texto:
            out["erro"] = "o modelo não chegou a escrever a resposta final"
    elif aviso:
        out["aviso"] = aviso
    return out
