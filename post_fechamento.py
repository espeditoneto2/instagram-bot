#!/usr/bin/env python3
"""
Post automático de fechamento do mercado (B3 + dólar + crypto) no Instagram.

Instalação:
    pip install requests pillow boto3 anthropic

Variáveis de ambiente (.env ou GitHub Secrets):
    BRAPI_TOKEN          token da brapi.dev
    ANTHROPIC_API_KEY    chave da API Claude
    IG_USER_ID           ID da conta Instagram Business
    IG_ACCESS_TOKEN      token de longa duração da Graph API
    R2_ENDPOINT          ex.: https://<account>.r2.cloudflarestorage.com
    R2_ACCESS_KEY, R2_SECRET_KEY, R2_BUCKET
    R2_PUBLIC_BASE       ex.: https://pub-xxxx.r2.dev  (URL pública do bucket)
    TELEGRAM_TOKEN, TELEGRAM_CHAT_ID   (opcional, avisos)

Agendamento: cron em dias úteis às 18h30 (horário de Brasília), ex.:
    30 18 * * 1-5  cd /caminho && python post_fechamento.py
"""
import json
import os
import sys
import time
from datetime import datetime, date
from zoneinfo import ZoneInfo

import requests
from PIL import Image, ImageDraw, ImageFont

TZ = ZoneInfo("America/Sao_Paulo")
HOJE = datetime.now(TZ).date()
LOG_FILE = "posts_log.json"
TICKERS = ["PETR4", "VALE3", "ITUB4", "BBDC4", "WEGE3"]
MAX_VARIACAO_SANIDADE = 15.0  # % acima disso = não posta, avisa para revisão

DISCLAIMER = "Conteúdo informativo. Não é recomendação de investimento."


# ---------- utilidades ----------
def env(nome, obrigatoria=True):
    v = (os.environ.get(nome) or "").strip()  # remove espaços/quebras de linha coladas sem querer
    if obrigatoria and not v:
        sys.exit(f"Variável de ambiente ausente: {nome}")
    return v


def avisar(msg):
    token, chat = env("TELEGRAM_TOKEN", False), env("TELEGRAM_CHAT_ID", False)
    print(msg)
    if token and chat:
        try:
            requests.post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                data={"chat_id": chat, "text": msg},
                timeout=15,
            )
        except requests.RequestException:
            pass


def ja_postou_hoje():
    if not os.path.exists(LOG_FILE):
        return False
    with open(LOG_FILE) as f:
        return any(p["data"] == HOJE.isoformat() for p in json.load(f))


def registrar(post_id, legenda):
    log = []
    if os.path.exists(LOG_FILE):
        with open(LOG_FILE) as f:
            log = json.load(f)
    log.append({"data": HOJE.isoformat(), "post_id": post_id, "legenda": legenda})
    with open(LOG_FILE, "w") as f:
        json.dump(log, f, ensure_ascii=False, indent=2)


# ---------- dados ----------
def brapi(simbolo):
    dados = get_json(
        f"https://brapi.dev/api/quote/{simbolo}",
        {"token": env("BRAPI_TOKEN")},
    )
    return dados["results"][0]


def get_json(url, params=None, tentativas=3, headers=None):
    """GET com novas tentativas: as APIs públicas às vezes falham de forma passageira."""
    ultimo_erro = None
    cab = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
    if headers:
        cab.update(headers)
    for i in range(tentativas):
        try:
            r = requests.get(url, params=params, headers=cab, timeout=20)
            r.raise_for_status()
            return r.json()
        except Exception as e:  # noqa: BLE001
            ultimo_erro = e
            if i < tentativas - 1:
                time.sleep(3 * (i + 1))
    raise RuntimeError(f"Falha ao consultar {url}: {ultimo_erro}")


def bcb(serie, tentativas=2):
    dados = get_json(
        f"https://api.bcb.gov.br/dados/serie/bcdata.sgs.{serie}/dados/ultimos/1",
        {"formato": "json"},
        tentativas=tentativas,
    )
    return float(dados[0]["valor"])


def dolar():
    """Dólar em reais. Tenta várias fontes, na ordem, até uma responder."""
    token = env("BRAPI_TOKEN")

    def via_brapi():
        d = get_json(
            "https://brapi.dev/api/v2/currency",
            {"currency": "USD-BRL", "token": token},
            tentativas=2,
            headers={"Authorization": f"Bearer {token}"},
        )
        return float(d["currency"][0]["bidPrice"])

    def via_bcb():
        return bcb(1)

    def via_frankfurter():
        d = get_json(
            "https://api.frankfurter.dev/v1/latest",
            {"base": "USD", "symbols": "BRL"},
            tentativas=2,
        )
        return float(d["rates"]["BRL"])

    def via_awesomeapi():
        d = get_json("https://economia.awesomeapi.com.br/last/USD-BRL", tentativas=2)
        return float(d["USDBRL"]["bid"])

    erros = []
    for nome, fonte_dolar in (
        ("brapi", via_brapi),
        ("bcb", via_bcb),
        ("frankfurter", via_frankfurter),
        ("awesomeapi", via_awesomeapi),
    ):
        try:
            valor = fonte_dolar()
            if valor > 0:
                print(f"Dólar obtido via {nome}")
                return valor
        except Exception as e:  # noqa: BLE001
            erros.append(f"{nome}: {str(e)[:80]}")
    raise RuntimeError("Nenhuma fonte de dólar respondeu: " + " | ".join(erros))


def selic():
    try:
        return bcb(432)
    except Exception:  # noqa: BLE001
        return None  # não bloqueia o post: o campo some da imagem e da legenda


def coletar_dados():
    ibov = brapi("^BVSP")

    # Mercado fechado (feriado)? A data do último pregão precisa ser hoje.
    data_pregao = datetime.fromisoformat(
        ibov["regularMarketTime"].replace("Z", "+00:00")
    ).astimezone(TZ).date()
    if data_pregao != HOJE:
        return None

    acoes = []
    for t in TICKERS:
        q = brapi(t)
        acoes.append(
            {
                "ticker": t,
                "preco": q["regularMarketPrice"],
                "var": q["regularMarketChangePercent"],
            }
        )

    cg = get_json(
        "https://api.coingecko.com/api/v3/simple/price",
        {
            "ids": "bitcoin,ethereum",
            "vs_currencies": "brl",
            "include_24hr_change": "true",
        },
    )

    return {
        "ibov": {"pontos": ibov["regularMarketPrice"], "var": ibov["regularMarketChangePercent"]},
        "dolar": dolar(),
        "selic": selic(),
        "acoes": acoes,
        "btc": {"brl": cg["bitcoin"]["brl"], "var": cg["bitcoin"]["brl_24h_change"]},
        "eth": {"brl": cg["ethereum"]["brl"], "var": cg["ethereum"]["brl_24h_change"]},
    }


def validar(d):
    variacoes = [d["ibov"]["var"], d["btc"]["var"], d["eth"]["var"]] + [a["var"] for a in d["acoes"]]
    if any(abs(v) > MAX_VARIACAO_SANIDADE for v in variacoes):
        return False
    return d["ibov"]["pontos"] > 0 and d["dolar"] > 0


# ---------- imagem ----------
def fonte(tam, negrito=False):
    caminhos = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if negrito else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/Library/Fonts/Arial Bold.ttf" if negrito else "/Library/Fonts/Arial.ttf",
        "C:/Windows/Fonts/arialbd.ttf" if negrito else "C:/Windows/Fonts/arial.ttf",
    ]
    for c in caminhos:
        if os.path.exists(c):
            return ImageFont.truetype(c, tam)
    return ImageFont.load_default()


def fmt_brl(v):
    return f"R$ {v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def fmt_pct(v):
    return f"{'+' if v >= 0 else ''}{v:.2f}%".replace(".", ",")


def cor(v):
    return (46, 204, 113) if v >= 0 else (231, 76, 60)


def gerar_imagem(d, caminho="post.jpg"):
    W, H = 1080, 1350  # 4:5
    img = Image.new("RGB", (W, H), (13, 17, 23))
    dr = ImageDraw.Draw(img)

    dr.text((70, 70), "FECHAMENTO DO MERCADO", font=fonte(54, True), fill=(255, 255, 255))
    dr.text((70, 140), HOJE.strftime("%d/%m/%Y"), font=fonte(34), fill=(150, 160, 170))

    # Ibovespa
    y = 230
    dr.text((70, y), "Ibovespa", font=fonte(36), fill=(150, 160, 170))
    dr.text((70, y + 50), f"{d['ibov']['pontos']:,.0f} pts".replace(",", "."), font=fonte(78, True), fill=(255, 255, 255))
    dr.text((70, y + 150), fmt_pct(d["ibov"]["var"]), font=fonte(52, True), fill=cor(d["ibov"]["var"]))

    # Dólar / Selic
    y = 520
    dr.text((70, y), "Dólar", font=fonte(32), fill=(150, 160, 170))
    dr.text((70, y + 42), fmt_brl(d["dolar"]), font=fonte(46, True), fill=(255, 255, 255))
    dr.text((560, y), "Selic meta", font=fonte(32), fill=(150, 160, 170))
    dr.text((560, y + 42), (f"{d['selic']:.2f}%".replace(".", ",") + " a.a.") if d["selic"] is not None else "indisponível", font=fonte(46, True), fill=(255, 255, 255))

    # Ações
    y = 680
    dr.text((70, y), "Blue chips", font=fonte(32), fill=(150, 160, 170))
    for i, a in enumerate(d["acoes"]):
        yy = y + 55 + i * 62
        dr.text((70, yy), a["ticker"], font=fonte(36, True), fill=(255, 255, 255))
        dr.text((400, yy), fmt_brl(a["preco"]), font=fonte(36), fill=(255, 255, 255))
        dr.text((800, yy), fmt_pct(a["var"]), font=fonte(36, True), fill=cor(a["var"]))

    # Crypto
    y = 1080
    dr.text((70, y), "Crypto (24h)", font=fonte(32), fill=(150, 160, 170))
    for i, (nome, c) in enumerate([("BTC", d["btc"]), ("ETH", d["eth"])]):
        yy = y + 55 + i * 62
        dr.text((70, yy), nome, font=fonte(36, True), fill=(255, 255, 255))
        dr.text((400, yy), fmt_brl(c["brl"]), font=fonte(36), fill=(255, 255, 255))
        dr.text((800, yy), fmt_pct(c["var"]), font=fonte(36, True), fill=cor(c["var"]))

    dr.text((70, 1285), DISCLAIMER, font=fonte(24), fill=(110, 120, 130))
    img.save(caminho, "JPEG", quality=92)  # a Graph API exige JPEG
    return caminho


# ---------- legenda ----------
HASHTAGS = "#bolsadevalores #ibovespa #investimentos #bitcoin #financaspessoais"

ABERTURAS = [
    "Fechamento do mercado de hoje",
    "Como foi o dia na bolsa",
    "Resumo do pregão",
    "O que aconteceu hoje no mercado",
    "Balanço do dia nos mercados",
]


def gerar_legenda_template(d):
    """Legenda 100% gratuita, montada só com os números do dia (sem IA)."""
    ibov = d["ibov"]["var"]
    if abs(ibov) < 0.05:
        movimento, emoji = "ficou praticamente estável", "➖"
    elif ibov > 0:
        movimento, emoji = "fechou em alta", "📈"
    else:
        movimento, emoji = "fechou em queda", "📉"

    melhor = max(d["acoes"], key=lambda a: a["var"])
    pior = min(d["acoes"], key=lambda a: a["var"])
    pontos = f"{d['ibov']['pontos']:,.0f}".replace(",", ".")
    abertura = ABERTURAS[HOJE.toordinal() % len(ABERTURAS)]
    selic = f"{d['selic']:.2f}%".replace(".", ",") if d["selic"] is not None else None

    linhas = [
        f"{emoji} {abertura} ({HOJE.strftime('%d/%m')}):",
        f"O Ibovespa {movimento} aos {pontos} pontos ({fmt_pct(ibov)}).",
        f"Entre as blue chips, o destaque positivo foi {melhor['ticker']} ({fmt_pct(melhor['var'])}) "
        f"e o negativo foi {pior['ticker']} ({fmt_pct(pior['var'])}).",
        f"Dólar: {fmt_brl(d['dolar'])}" + (f" | Selic meta: {selic} a.a." if selic else ""),
        f"Bitcoin: {fmt_brl(d['btc']['brl'])} ({fmt_pct(d['btc']['var'])} em 24h) | "
        f"Ether: {fmt_brl(d['eth']['brl'])} ({fmt_pct(d['eth']['var'])}).",
        "",
        DISCLAIMER,
        "",
        HASHTAGS,
    ]
    return "\n".join(linhas)


def gerar_legenda(d):
    # Padrão: gratuito. Para usar o Claude, defina USE_CLAUDE=1 (exige saldo na API).
    if os.environ.get("USE_CLAUDE") == "1":
        return gerar_legenda_claude(d)
    return gerar_legenda_template(d)


def gerar_legenda_claude(d):
    import anthropic

    client = anthropic.Anthropic()
    prompt = f"""Escreva a legenda de um post de Instagram com o fechamento do mercado de hoje
({HOJE.strftime('%d/%m/%Y')}) para investidores brasileiros.

REGRAS OBRIGATÓRIAS:
- Use SOMENTE os números dos dados abaixo. Não invente nenhum número, notícia ou motivo para as variações.
- Não dê recomendação de compra, venda ou preço-alvo. Apenas descreva o que aconteceu.
- Tom claro e direto, 3 a 5 linhas curtas, no máximo 2 emojis.
- Termine com a linha: "{DISCLAIMER}"
- Depois, uma linha com 5 hashtags (#bolsadevalores #ibovespa #investimentos #bitcoin #financaspessoais).

DADOS (JSON):
{json.dumps(d, ensure_ascii=False)}
"""
    resp = client.messages.create(
        model="claude-sonnet-5-5",
        max_tokens=600,
        messages=[{"role": "user", "content": prompt}],
    )
    legenda = resp.content[0].text.strip()
    if DISCLAIMER not in legenda:  # trava: garante o aviso sempre
        legenda += f"\n\n{DISCLAIMER}"
    return legenda


# ---------- upload (Cloudflare R2) ----------
def subir_imagem(caminho):
    import boto3

    s3 = boto3.client(
        "s3",
        endpoint_url=env("R2_ENDPOINT"),
        aws_access_key_id=env("R2_ACCESS_KEY"),
        aws_secret_access_key=env("R2_SECRET_KEY"),
        region_name="auto",
    )
    # Diagnóstico seguro: mostra só o TAMANHO das chaves (o certo é 32 e 64).
    print(
        f"Tamanho R2_ACCESS_KEY: {len(env('R2_ACCESS_KEY'))} (esperado 32) | "
        f"Tamanho R2_SECRET_KEY: {len(env('R2_SECRET_KEY'))} (esperado 64)"
    )
    chave = f"fechamento/{HOJE.isoformat()}.jpg"
    s3.upload_file(caminho, env("R2_BUCKET"), chave, ExtraArgs={"ContentType": "image/jpeg"})
    return f"{env('R2_PUBLIC_BASE').rstrip('/')}/{chave}"


# ---------- Instagram Graph API ----------
def checar_meta(r, etapa):
    """Mostra a mensagem de erro da Meta (sem o token) em vez de só '400 Bad Request'."""
    if r.ok:
        return
    try:
        err = r.json().get("error", {})
        detalhe = (
            f"{err.get('message')} | type={err.get('type')} | code={err.get('code')} "
            f"| subcode={err.get('error_subcode')} | {err.get('error_user_msg', '')}"
        )
    except Exception:  # noqa: BLE001
        detalhe = r.text[:300]
    raise RuntimeError(f"Meta recusou ({etapa}, HTTP {r.status_code}): {detalhe}")


def publicar_instagram(url_imagem, legenda):
    base = f"https://graph.facebook.com/v21.0/{env('IG_USER_ID').strip()}"
    token = env("IG_ACCESS_TOKEN").strip()

    # 1) A Meta precisa conseguir baixar a imagem por um link público.
    print(f"Link da imagem: {url_imagem}")
    try:
        teste = requests.get(url_imagem, timeout=20)
        print(f"Teste do link: HTTP {teste.status_code}, tipo {teste.headers.get('Content-Type')}")
        if teste.status_code != 200:
            raise RuntimeError(
                f"A imagem não está pública (HTTP {teste.status_code}). "
                "Confira o Secret R2_PUBLIC_BASE e se o 'Public Development URL' do bucket está ativado."
            )
    except requests.RequestException as e:
        raise RuntimeError(f"Não consegui abrir o link da imagem: {e}")

    # 2) Cria o container do post.
    r = requests.post(
        f"{base}/media",
        data={"image_url": url_imagem, "caption": legenda, "access_token": token},
        timeout=30,
    )
    checar_meta(r, "criar mídia")
    creation_id = r.json()["id"]

    # aguarda o container ficar pronto
    for _ in range(10):
        s = requests.get(
            f"https://graph.facebook.com/v21.0/{creation_id}",
            params={"fields": "status_code", "access_token": token},
            timeout=20,
        ).json()
        if s.get("status_code") == "FINISHED":
            break
        time.sleep(3)

    r = requests.post(
        f"{base}/media_publish",
        data={"creation_id": creation_id, "access_token": token},
        timeout=30,
    )
    checar_meta(r, "publicar")
    return r.json()["id"]


# ---------- principal ----------
def main():
    if HOJE.weekday() >= 5:
        return print("Fim de semana: sem post de fechamento.")
    if ja_postou_hoje():
        return print("Já postou hoje.")

    dados = coletar_dados()
    if dados is None:
        return print("Mercado não abriu hoje (feriado?): sem post.")
    if not validar(dados):
        return avisar("⚠️ Dados fora do esperado, post NÃO publicado. Revisar manualmente.")

    legenda = gerar_legenda(dados)
    imagem = gerar_imagem(dados)

    # Modo teste: gera imagem e legenda, mas NÃO sobe nem publica nada.
    if os.environ.get("DRY_RUN") == "1":
        print("=== MODO TESTE (nada foi publicado) ===")
        print(legenda)
        return

    url = subir_imagem(imagem)
    post_id = publicar_instagram(url, legenda)
    registrar(post_id, legenda)
    avisar(f"✅ Post publicado ({HOJE.isoformat()}), id {post_id}")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        avisar(f"❌ Erro no agente de Instagram: {e}")
        raise
