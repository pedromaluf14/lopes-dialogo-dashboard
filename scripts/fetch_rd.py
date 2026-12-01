"""Busca no RD Station Marketing os números dos e-mails (réguas e disparos) e grava rd.json.

ATENÇÃO (dez/2026): aplicativos privados do RD não têm a permissão "Estatísticas de ações do
RD Station Marketing", então hoje este script fica parado (sem Secrets) e quem atualiza o rd.json
é a tarefa agendada diária do Claude, via conector do RD + scripts/rd_merge.py.
Se o RD liberar essa permissão, basta criar os Secrets abaixo que este script volta a valer.

Roda no GitHub Action logo depois do fetch_windsor.py. Precisa de três Secrets do repositório:
  RD_CLIENT_ID, RD_CLIENT_SECRET e RD_REFRESH_TOKEN  (aplicativo criado na RD Station App Store).
Sem eles, o script só avisa e sai sem erro, para não travar a atualização do Meta.

Como o RD conta:
- A API de analytics agrupa pela DATA DE ENVIO do e-mail e devolve os totais acumulados
  (entregues, aberturas, cliques...) dos e-mails enviados naquele intervalo.
- Por isso as réguas são buscadas dia a dia (um dia por chamada) e os últimos REFRESH_DAYS dias
  são buscados de novo a cada execução, para as aberturas e os cliques que chegam depois entrarem.
- Disparos avulsos (campanhas de e-mail) vêm numa chamada só, com a data de envio de cada um.
- O plano Pro só deixa consultar até 45 dias para trás; usamos 44.
"""
import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

API = "https://api.rd.services"
OUT = "rd.json"
TZ = ZoneInfo("America/Sao_Paulo")
MAX_BACK = 44          # limite do plano (45 dias)
REFRESH_DAYS = 14      # dias rebuscados a cada execução
FIRST_DAY = "2026-11-01"

# [entregues, aberturas, cliques, bounces, descadastros, contatos]
FIELDS = ("delivered", "opened", "clicked", "bounced", "unsubscribed")


def http(method, url, token=None, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Accept", "application/json")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read().decode() or "{}")
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503) and attempt < 3:
                time.sleep(20 if e.code == 429 else 5)
                continue
            raise RuntimeError(f"RD {e.code} em {url.split('?')[0]}: {e.read().decode()[:300]}") from None


def access_token():
    cid, secret, refresh = (os.environ.get(k, "").strip() for k in ("RD_CLIENT_ID", "RD_CLIENT_SECRET", "RD_REFRESH_TOKEN"))
    if not (cid and secret and refresh):
        return None
    r = http("POST", f"{API}/auth/token?token_by=refresh_token",
             body={"client_id": cid, "client_secret": secret, "refresh_token": refresh})
    return r["access_token"]


def count(row, name):
    for k in (f"email_{name}_unique_count", f"email_{name}_count"):
        if row.get(k) is not None:
            return int(row[k] or 0)
    return 0


def nums(row):
    return [count(row, f) for f in FIELDS] + [int(row.get("contacts_count") or 0)]


def analytics(token, path, a, b):
    q = urllib.parse.urlencode({"start_date": a, "end_date": b})
    return http("GET", f"{API}/platform/analytics/{path}?{q}", token)


def main():
    token = access_token()
    if not token:
        print("RD: Secrets RD_CLIENT_ID / RD_CLIENT_SECRET / RD_REFRESH_TOKEN não configurados; pulando.")
        return

    today = dt.datetime.now(TZ).date()
    start = max(today - dt.timedelta(days=MAX_BACK), dt.date.fromisoformat(FIRST_DAY))

    try:
        with open(OUT, encoding="utf-8") as f:
            old = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        old = {}

    # réguas: {régua: {e-mail: {data: [..]}}}, mantendo o que já foi buscado antes
    workflows = old.get("workflows", {})
    have = {d for emails in workflows.values() for days in emails.values() for d in days}
    refresh_from = today - dt.timedelta(days=REFRESH_DAYS - 1)
    day = start
    while day <= today:
        ds = day.isoformat()
        if day >= refresh_from or ds not in have:
            for emails in workflows.values():
                for days in emails.values():
                    days.pop(ds, None)
            rows = analytics(token, "workflow_emails", ds, ds).get("workflow_email_statistics", [])
            for r in rows:
                wf = r.get("workflow_name") or "Régua sem nome"
                em = r.get("email_name") or r.get("workflow_action_name") or "E-mail"
                n = nums(r)
                if any(n):
                    cell = workflows.setdefault(wf, {}).setdefault(em, {})
                    prev = cell.get(ds, [0] * len(n))
                    cell[ds] = [x + y for x, y in zip(prev, n)]
        day += dt.timedelta(days=1)

    # disparos avulsos: data de envio + totais acumulados
    campaigns = {c["name"]: c for c in old.get("campaigns", [])}
    for r in analytics(token, "emails", start.isoformat(), today.isoformat()).get("emails", []):
        name = r.get("campaign_name") or "Disparo"
        sent = (r.get("send_at") or "")[:10] or today.isoformat()
        campaigns[name] = {"name": name, "sentAt": sent, "n": nums(r)}

    out = {
        "updatedAt": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "today": today.isoformat(),
        "start": start.isoformat(),
        "fields": list(FIELDS) + ["contacts"],
        "workflows": workflows,
        "campaigns": sorted(campaigns.values(), key=lambda c: c["sentAt"], reverse=True),
    }
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    n_emails = sum(len(e) for e in workflows.values())
    print(f"RD: {len(workflows)} réguas, {n_emails} e-mails de régua, {len(campaigns)} disparos.")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # não derruba a atualização do Meta
        print(f"RD: falhou ({e}). Mantendo o rd.json anterior.", file=sys.stderr)
        sys.exit(0)
