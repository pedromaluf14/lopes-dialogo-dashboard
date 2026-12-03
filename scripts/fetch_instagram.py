"""Busca no Windsor.ai os números do Instagram @lopesdialogosp (Apê Certo) e grava instagram.json.

Roda no GitHub Action junto com o fetch_windsor.py (mesma chave WINDSOR_API_KEY, conector "instagram").
Se falhar, só avisa e mantém o instagram.json anterior: não derruba a atualização do Meta.

O que vai no arquivo:
- daily: por dia, alcance, visualizações, contas engajadas, interações, curtidas, comentários,
  compartilhamentos, salvamentos, toques nos botões do perfil e novos seguidores.
  (Novos seguidores: a Meta só entrega os últimos 30 dias; dias antigos ficam guardados.)
- profile: seguidores e número de posts de hoje.
- posts: posts e reels publicados nos últimos POSTS_DAYS dias, com alcance, views, engajamento,
  salvamentos e compartilhamentos. As miniaturas expiram, então são salvas em assets/ig/.
"""
import datetime as dt
import hashlib
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

ACCOUNT = "17841413296529996"   # Apê Certo (@lopesdialogosp)
OUT = "instagram.json"
THUMBS = "assets/ig"
TZ = ZoneInfo("America/Sao_Paulo")
DAYS_BACK = 92
POSTS_DAYS = 180

DAY_FIELDS = ["reach"]
TOTAL_FIELDS = ["views", "accounts_engaged", "total_interactions", "likes", "comments", "shares", "saves", "profile_links_taps"]
# ordem das colunas em daily[data]
COLS = ["reach", "views", "accounts_engaged", "total_interactions", "likes", "comments", "shares", "saves", "profile_links_taps", "follower_count"]
POST_FIELDS = ["date", "timestamp", "media_id", "media_type", "media_product_type", "media_permalink", "media_thumbnail_url",
               "media_url", "media_caption", "media_reach", "media_views", "media_engagement", "media_saved", "media_shares",
               "media_total_like_count", "media_total_comments_count"]


def windsor(api_key, fields, date_from=None, date_to=None):
    q = {"api_key": api_key, "fields": ",".join(fields), "select_accounts": ACCOUNT}
    if date_from:
        q.update(date_from=date_from, date_to=date_to)
    url = "https://connectors.windsor.ai/instagram?" + urllib.parse.urlencode(q)
    try:
        with urllib.request.urlopen(url, timeout=300) as r:
            payload = json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:400]}") from None
    rows = payload.get("data", payload) if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        raise RuntimeError(f"resposta inesperada: {str(payload)[:300]}")
    return rows


def num(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def save_thumb(url, key, keep):
    if not url:
        return None
    os.makedirs(THUMBS, exist_ok=True)
    name = hashlib.sha1(key.encode()).hexdigest()[:16] + ".jpg"
    path = f"{THUMBS}/{name}"
    keep.add(name)
    if os.path.exists(path):
        return path
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=60) as r:
            data = r.read()
        if len(data) < 500:
            return None
        with open(path, "wb") as f:
            f.write(data)
        return path
    except Exception:
        keep.discard(name)
        return None


def main():
    api_key = (os.environ.get("WINDSOR_API_KEY") or "").strip()
    if not api_key:
        print("Instagram: WINDSOR_API_KEY não definido; pulando.")
        return
    today = dt.datetime.now(TZ).date()
    yday = today - dt.timedelta(days=1)
    start = (today - dt.timedelta(days=DAYS_BACK)).isoformat()

    try:
        with open(OUT, encoding="utf-8") as f:
            old = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        old = {}
    daily = old.get("daily", {})

    fresh = {}
    f30 = (today - dt.timedelta(days=29)).isoformat()   # a Meta só entrega novos seguidores dos últimos 30 dias
    for fields, a in ((DAY_FIELDS, start), (TOTAL_FIELDS, start), (["follower_count"], f30)):
        for r in windsor(api_key, ["date"] + fields, a, yday.isoformat()):
            d = str(r.get("date") or "")[:10]
            if not d:
                continue
            row = fresh.setdefault(d, {})
            for k in fields:
                if r.get(k) is not None:
                    row[k] = row.get(k, 0) + num(r[k])
    for d, row in fresh.items():
        prev = daily.get(d, [0] * len(COLS))
        # novos seguidores: só os últimos 30 dias vêm da Meta; não apaga o que já estava salvo
        daily[d] = [int(round(row[c])) if c in row else (prev[i] if c == "follower_count" else 0) for i, c in enumerate(COLS)]
    daily = {d: v for d, v in daily.items() if d >= (today - dt.timedelta(days=400)).isoformat()}

    prof = windsor(api_key, ["username", "followers_count", "media_count"])
    p = prof[0] if prof else {}
    profile = {"username": p.get("username") or "lopesdialogosp",
               "followers": int(num(p.get("followers_count"))), "media": int(num(p.get("media_count")))}

    keep = set()
    posts = []
    pstart = (today - dt.timedelta(days=POSTS_DAYS)).isoformat()
    seen = set()
    for r in windsor(api_key, POST_FIELDS, pstart, today.isoformat()):
        mid = r.get("media_id")
        if not mid or mid in seen:
            continue
        seen.add(mid)
        thumb = r.get("media_thumbnail_url") or (r.get("media_url") if r.get("media_type") != "VIDEO" else None)
        cap = (r.get("media_caption") or "").strip().split("\n")[0][:120]
        posts.append({
            "id": mid, "date": str(r.get("date") or "")[:10], "type": r.get("media_type") or "", "surface": r.get("media_product_type") or "",
            "link": r.get("media_permalink") or "", "caption": cap, "thumb": save_thumb(thumb, mid, keep),
            "reach": int(num(r.get("media_reach"))), "views": int(num(r.get("media_views"))),
            "eng": int(num(r.get("media_engagement"))), "saved": int(num(r.get("media_saved"))), "shares": int(num(r.get("media_shares"))),
            "likes": int(num(r.get("media_total_like_count"))), "comments": int(num(r.get("media_total_comments_count"))),
        })
    if os.path.isdir(THUMBS):
        for name in os.listdir(THUMBS):
            if name not in keep:
                os.remove(os.path.join(THUMBS, name))

    out = {"updatedAt": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "today": today.isoformat(),
           "cols": COLS, "profile": profile, "daily": dict(sorted(daily.items())),
           "posts": sorted(posts, key=lambda x: x["date"], reverse=True)}
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    print(f"Instagram: {len(daily)} dias, {len(posts)} posts, {profile['followers']} seguidores.")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"Instagram: falhou ({e}). Mantendo o instagram.json anterior.", file=sys.stderr)
        sys.exit(0)
