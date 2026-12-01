"""CLI do cortex.

  cortex atualizar [--forcar] [--so vault] [--sem-google] [--sem-vetores]   # conectores (usado pelo timer)
  cortex atualizar --simular [--diff]                         # mostra o que gravaria, sem gravar nada
  cortex conectores                                            # quais conectores rodam e por quê
  cortex buscar "texto" [--tipo filme] [--limite 5]
  cortex perguntar "pergunta" [--tipo diario]                # resposta do GLM com fontes
  cortex mcp                                                   # servidor MCP (stdio)
  cortex web [--porta 8765]                                    # web app em http://127.0.0.1:8765
  cortex validar                                               # = python -m cortex.schema
  cortex backup [--manter 14]                                  # cópia do banco em <dados>/backups
  cortex config                                                # configuração em uso e de onde veio
  cortex init [--sem-vault | --vault CAMINHO] [--google]       # configura do zero (pergunta o que faltar)
  cortex google login [--credenciais ARQ] [--substituir]       # autoriza Agenda e Tarefas (OAuth)
  cortex exportar [--pasta DIR] [--sem-markdown] [--git]       # JSONL + markdown, contra o aprisionamento
  cortex fatura importar ARQ.pdf [--simular]                   # fatura do cartão: concilia com os gastos lançados
  cortex fatura revisar | incluir ID [--categoria C] | descartar ID | mesmo ID | diferente ID | incluir-novos
"""

from __future__ import annotations

import argparse
import json
import sys


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="cortex", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("atualizar")
    a.add_argument("--forcar", action="store_true", help="reprocessa todas as notas")
    a.add_argument("--so", action="append", metavar="CONECTOR", help="só este conector (pode repetir)")
    a.add_argument("--sem-google", action="store_true")
    a.add_argument("--sem-vetores", action="store_true")
    a.add_argument("--simular", action="store_true", help="não grava nada; mostra o que mudaria no vault")
    a.add_argument("--diff", action="store_true", help="com --simular: imprime o diff de cada arquivo")
    b = sub.add_parser("buscar")
    b.add_argument("consulta")
    b.add_argument("--tipo")
    b.add_argument("--limite", type=int, default=6)
    pg = sub.add_parser("perguntar")
    pg.add_argument("pergunta")
    pg.add_argument("--tipo")
    sub.add_parser("mcp")
    w = sub.add_parser("web")
    w.add_argument("--host", default="127.0.0.1")
    w.add_argument("--porta", type=int, default=8765)
    sub.add_parser("validar")
    bk = sub.add_parser("backup")
    bk.add_argument("--manter", type=int, help="quantas cópias manter (padrão: backup.manter do toml, 14)")
    sub.add_parser("config")
    it = sub.add_parser("init", help="cria ~/.config/cortex/cortex.toml e o banco")
    it.add_argument("--vault", help="caminho do vault do Obsidian")
    it.add_argument("--sem-vault", action="store_true", help="não usa Obsidian: o texto livre fica no banco")
    it.add_argument("--google", action=argparse.BooleanOptionalAction, default=None,
                    help="liga/desliga a cópia da Agenda e Tarefas")
    it.add_argument("--fuso")
    it.add_argument("--substituir", action="store_true", help="refaz a configuração (guarda a anterior)")
    it.add_argument("--sim", action="store_true", help="não pergunta nada: usa as opções e os padrões")
    gg = sub.add_parser("google")
    gsub = gg.add_subparsers(dest="acao", required=True)
    gl = gsub.add_parser("login", help="autoriza o acesso à Agenda e às Tarefas e grava o token")
    gl.add_argument("--credenciais", help="JSON do cliente OAuth (padrão: google.credenciais do toml)")
    gl.add_argument("--token", help="onde gravar o token (padrão: google.token do toml)")
    gl.add_argument("--substituir", action="store_true")
    fa = sub.add_parser("fatura", help="fatura do cartão (PDF): importar e revisar")
    fsub = fa.add_subparsers(dest="acao", required=True)
    fi = fsub.add_parser("importar")
    fi.add_argument("arquivo")
    fi.add_argument("--simular", action="store_true", help="mostra o resumo sem gravar")
    fi.add_argument("--senha", help="senha do PDF protegido (não é guardada)")
    fsub.add_parser("listar")
    fsub.add_parser("revisar", help="itens novos e prováveis, com o id curto de cada um")
    for nome in ("incluir", "descartar", "mesmo", "diferente", "desfazer"):
        x = fsub.add_parser(nome)
        x.add_argument("item", help="id do item (basta o começo, como no `revisar`)")
        if nome == "incluir":
            x.add_argument("--categoria")
    fsub.add_parser("incluir-novos", help="inclui todos os novos da última fatura com a categoria sugerida")
    ex = sub.add_parser("exportar", help="exporta tudo em JSONL e markdown")
    ex.add_argument("--pasta", help="destino (padrão: <dados>/exportacao)")
    ex.add_argument("--sem-markdown", action="store_true")
    ex.add_argument("--git", action="store_true", help="faz da pasta um repositório e commita cada exportação")
    sub.add_parser("conectores")
    args = p.parse_args(argv)

    if args.cmd == "mcp":
        from .mcp_server import main as servir
        servir()
        return 0
    if args.cmd == "web":
        from .web.app import main as web
        web(args.host, args.porta)
        return 0
    if args.cmd == "validar":
        from .schema import main as validar
        return validar()

    if args.cmd == "init":
        from .inicio import init
        return init(vault=args.vault, sem_vault=args.sem_vault, google=args.google, fuso=args.fuso,
                    substituir=args.substituir, sim=args.sim)
    if args.cmd == "google":
        from .inicio import google_login
        return google_login(args.credenciais, args.token, args.substituir)

    if args.cmd == "config":
        from . import config as c
        print(json.dumps({
            "arquivo_toml": f"{c.CONFIG_FILE} ({'existe' if c.CONFIG_FILE.is_file() else 'não existe'})",
            "arquivo_env": f"{c.ENV_FILE} ({'existe' if c.ENV_FILE.is_file() else 'não existe'})",
            "fuso": c.FUSO_NOME, "banco": str(c.DB_PATH), "vault": str(c.VAULT),
            "pastas_vault": {"diario": c.PASTA_DIARIO, "entretenimento": c.PASTA_ENTRETENIMENTO,
                             "projetos": c.PASTA_PROJETOS, "templates": c.PASTA_TEMPLATES},
            "google_token": str(c.GOOGLE_TOKEN), "google_credenciais": str(c.GOOGLE_CREDENCIAIS), "google_dias": [c.GOOGLE_DIAS_ANTES, c.GOOGLE_DIAS_DEPOIS],
            "backup": {"pasta": str(c.BACKUP_PASTA), "manter": c.BACKUP_MANTER},
            "embed": [c.EMBED_URL, c.EMBED_MODEL], "llm": [c.LLM_URL, c.LLM_MODEL],
        }, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "conectores":
        from . import conectores
        for nome in conectores.NOMES:
            rodar, rel = conectores.estado(nome)
            print(f"{nome:8} {'roda' if rodar else ('ERRO' if 'erro' in rel else 'desligado')}"
                  + ("" if rodar else f"  ({next(iter(rel.values()))})"))
        return 0

    from . import db
    if args.cmd == "atualizar" and args.simular:
        con = db.conectar(db.copia_temporaria())  # nem a migração do banco é gravada
    else:
        con = db.conectar()
    if args.cmd == "fatura":
        from .faturas import cli
        return cli(con, args)
    if args.cmd == "exportar":
        from pathlib import Path

        from .config import DADOS
        from .exportar import exportar
        r = exportar(con, Path(args.pasta) if args.pasta else DADOS / "exportacao",
                     markdown=not args.sem_markdown, git=args.git)
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "backup":
        from .config import BACKUP_MANTER, BACKUP_PASTA
        manter = BACKUP_MANTER if args.manter is None else args.manter
        print(json.dumps(db.backup(con, BACKUP_PASTA, manter), ensure_ascii=False))
        return 0
    if args.cmd == "atualizar":
        from . import conectores
        r = conectores.atualizar(con, so=args.so, pular=("google",) if args.sem_google else (),
                                 forcar=args.forcar, vetores=not args.sem_vetores, simular=args.simular)
        if args.simular:
            exportaria = (r.get("vault") or {}).pop("exportaria", [])
            r["vault"]["arquivos"] = [x["arquivo"] for x in exportaria] if "vault" in r else []
            if args.diff:
                for x in exportaria:
                    print(x["diff"])
        print(json.dumps(r, ensure_ascii=False, indent=2 if args.simular else None))
        return 1 if conectores.houve_erro(r) else 0
    if args.cmd == "buscar":
        from .consultas import buscar
        r = buscar(con, args.consulta, tipo=args.tipo, limite=args.limite)
        if r.get("aviso"):
            print(f"[{r['aviso']}]")
        for x in r["resultados"]:
            print(f"{x['relevancia']:5.2f}  {x['nota']}  › {x['secao']}\n       {x['trecho'][:160].replace(chr(10), ' ')}")
        return 0
    if args.cmd == "perguntar":
        from .perguntar import perguntar
        r = perguntar(con, args.pergunta, tipo=args.tipo)
        for chave in ("erro", "aviso"):
            if r.get(chave):
                print(f"[{chave}: {r[chave]}]", file=sys.stderr)
        if r.get("resposta"):
            print(r["resposta"])
        if r.get("fontes"):
            print("\nFontes:")
            for f in r["fontes"]:
                print(f"  [{f['n']}] {f['nota']}  › {f['secao']}")
        return 1 if r.get("erro") else 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
