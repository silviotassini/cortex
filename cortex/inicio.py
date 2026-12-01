"""`cortex init` e `cortex google login`: configurar o cortex do zero, com ou sem vault (F5)."""

from __future__ import annotations

import datetime as dt
import json
import os
import sys
from pathlib import Path

from . import config as cfg

PASTAS_PADRAO = {"diario": "01-Diario", "entretenimento": "06-Entretenimento", "projetos": "04-Projetos",
                 "templates": "99-Templates"}


def _fuso_do_sistema() -> str:
    try:
        alvo = os.path.realpath("/etc/localtime")
        if "zoneinfo/" in alvo:
            return alvo.split("zoneinfo/", 1)[1]
    except OSError:
        pass
    return "America/Sao_Paulo"


def _perguntar(texto: str, padrao: str, interativo: bool) -> str:
    if not interativo:
        return padrao
    r = input(f"{texto} [{padrao}]: ").strip()
    return r or padrao


def _sim(texto: str, padrao: bool, interativo: bool) -> bool:
    if not interativo:
        return padrao
    r = input(f"{texto} [{'S/n' if padrao else 's/N'}]: ").strip().lower()
    return padrao if not r else r in ("s", "sim", "y", "yes")


def _pasta_do_diario(vault: Path) -> str | None:
    """Pasta das notas diárias configurada no próprio Obsidian (plugin Daily notes)."""
    try:
        return json.loads((vault / ".obsidian/daily-notes.json").read_text()).get("folder") or None
    except (OSError, ValueError):
        return None


def montar_toml(fuso: str, vault: Path | None, pastas: dict, google: bool, token: Path) -> str:
    q = lambda s: json.dumps(str(s), ensure_ascii=False)  # noqa: E731  (string TOML básica)
    linhas = [f"# cortex — criado por `cortex init` em {dt.date.today().isoformat()}.",
              "# Todas as opções: deploy/cortex.toml.exemplo. Ver a configuração em uso: cortex config", "",
              f"fuso = {q(fuso)}", "", "[vault]"]
    if vault:
        linhas += ["ativo = true", f"caminho = {q(vault)}", "", "[vault.pastas]",
                   *(f"{k} = {q(v)}" for k, v in pastas.items())]
    else:
        linhas += ["ativo = false                      # sem vault: o texto livre fica no banco (web → + nota)"]
    linhas += ["", "[google]", f"ativo = {'true' if google else 'false'}", f"token = {q(token)}",
               f"credenciais = {q(cfg.GOOGLE_CREDENCIAIS)}", ""]
    return "\n".join(linhas)


def init(vault: str | None = None, sem_vault: bool = False, google: bool | None = None, fuso: str | None = None,
         substituir: bool = False, sim: bool = False) -> int:
    interativo = sys.stdin.isatty() and not sim
    destino = cfg.CONFIG_FILE
    if destino.exists() and not substituir:
        print(f"Já existe configuração em {destino}. Use `cortex config` para vê-la, ou `cortex init --substituir`.")
        return 1
    print("Configurando o cortex. Enter aceita o valor entre colchetes.\n")
    fuso = fuso or _perguntar("Fuso horário", _fuso_do_sistema(), interativo)
    try:
        from zoneinfo import ZoneInfo
        ZoneInfo(fuso)
    except Exception:
        print(f"fuso desconhecido: {fuso!r} (ex.: America/Sao_Paulo)")
        return 1

    caminho = None
    if not sem_vault:
        padrao = vault or (str(cfg.VAULT) if cfg.VAULT.is_dir() else "")
        resposta = vault or _perguntar("Vault do Obsidian (vazio = não uso Obsidian)", padrao, interativo)
        caminho = Path(resposta).expanduser().resolve() if resposta else None
        if caminho and not caminho.is_dir():
            print(f"pasta não encontrada: {caminho}")
            return 1
    pastas = dict(PASTAS_PADRAO)
    if caminho:
        pastas["diario"] = _pasta_do_diario(caminho) or pastas["diario"]
        for k in pastas:
            pastas[k] = _perguntar(f"  pasta de {k} no vault", pastas[k], interativo)

    if google is None:
        google = _sim("Copiar Agenda e Tarefas do Google?", False, interativo)
    token = cfg.GOOGLE_TOKEN

    if destino.exists():
        copia = destino.with_name(f"{destino.name}.bak-{dt.datetime.now():%Y%m%d-%H%M%S}")
        destino.rename(copia)
        print(f"configuração anterior guardada em {copia}")
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(montar_toml(fuso, caminho, pastas, google, token), encoding="utf-8")
    destino.chmod(0o600)

    from . import db
    con = db.conectar()
    con.close()
    print(f"\n✓ configuração: {destino}\n✓ banco: {cfg.DB_PATH}\n\nPróximos passos:")
    if google and not token.exists():
        print(f"  cortex google login        # autoriza Agenda e Tarefas (credenciais OAuth em {cfg.GOOGLE_CREDENCIAIS})")
    print("  cortex atualizar           # primeira sincronização")
    print("  cortex web                 # http://127.0.0.1:8765 (deploy/instalar.sh deixa rodando no systemd)")
    print("  python -m cortex.diario --help   # registrar sono, gastos, treinos, leituras…")
    return 0


AJUDA_CREDENCIAIS = """\
Falta o arquivo de credenciais OAuth do Google em {arquivo}.
Para criá-lo (uma vez):
  1. https://console.cloud.google.com → crie um projeto.
  2. "APIs e serviços" → ative "Google Calendar API" e "Google Tasks API".
  3. "Tela de consentimento OAuth" → tipo Externo, em modo de teste; adicione o seu e-mail como usuário de teste.
  4. "Credenciais" → "Criar credenciais" → "ID do cliente OAuth" → tipo "App para computador".
  5. Baixe o JSON e salve em {arquivo} (ou passe --credenciais ARQUIVO)."""


def google_login(credenciais: str | None = None, token: str | None = None, substituir: bool = False) -> int:
    from .conectores.google import ESCOPOS

    origem = Path(credenciais).expanduser() if credenciais else cfg.GOOGLE_CREDENCIAIS
    destino = Path(token).expanduser() if token else cfg.GOOGLE_TOKEN
    if not origem.is_file():
        print(AJUDA_CREDENCIAIS.format(arquivo=origem))
        return 1
    if destino.exists() and not substituir:
        print(f"Já existe um token em {destino}. Para trocar por um novo: cortex google login --substituir")
        return 1
    from google_auth_oauthlib.flow import InstalledAppFlow
    flow = InstalledAppFlow.from_client_secrets_file(str(origem), ESCOPOS)
    print("Abrindo o navegador para autorizar o acesso à Agenda e às Tarefas…")
    creds = flow.run_local_server(port=0, open_browser=True, prompt="consent",
                                  authorization_prompt_message="Se o navegador não abrir, visite: {url}",
                                  success_message="Pronto: pode fechar esta aba e voltar ao terminal.")
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(creds.to_json(), encoding="utf-8")
    destino.chmod(0o600)
    print(f"✓ token salvo em {destino}")
    if destino != cfg.GOOGLE_TOKEN:
        print(f"  aponte o cortex para ele: [google] token = \"{destino}\" no {cfg.CONFIG_FILE}")
    print("  agora: cortex atualizar")
    return 0
