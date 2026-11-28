#!/usr/bin/env python3
"""
Reels automáticos de educação financeira (3 por dia) no Instagram, com narração.

Gera um vídeo vertical 1080x1920 com slides de texto e voz em português
(Microsoft Edge TTS, gratuito; reserva: Google TTS), hospeda no GitHub Pages
e publica como Reel pela Graph API.

Secrets usados: IG_USER_ID, IG_ACCESS_TOKEN (+ TELEGRAM_TOKEN, TELEGRAM_CHAT_ID opcionais).

Modo teste: DRY_RUN=1 gera o vídeo e a legenda, mas não sobe nem publica.
"""
import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import requests
from PIL import Image, ImageDraw, ImageFont

TZ = ZoneInfo("America/Sao_Paulo")
AGORA = datetime.now(TZ)
W, H = 1080, 1920
PAUSA = 0.6  # segundos de silêncio no fim de cada slide
VOZ = os.environ.get("VOZ_TTS", "pt-BR-AntonioNeural")  # ou pt-BR-FranciscaNeural

# siglas lidas letra por letra (ou por extenso) na narração
PRONUNCIA = {
    "FIIs": "fundos imobiliários", "IR": "Imposto de Renda", "B3": "B três",
    "CDB": "C D B", "LCI": "L C I", "LCA": "L C A", "FGC": "F G C", "CDI": "C D I",
    "CVM": "C V M", "CPF": "C P F", "PGBL": "P G B L", "VGBL": "V G B L",
}
ORDINAIS = ["Primeiro", "Segundo", "Terceiro", "Quarto"]
DISCLAIMER = "Conteúdo educativo. Não é recomendação de investimento."
HASHTAGS = "#educacaofinanceira #financaspessoais #investimentos #dinheiro #dicasfinanceiras"

# ---------- banco de dicas (título + 3 pontos) ----------
DICAS = [
    ("Reserva de emergência", [
        "É o dinheiro para imprevistos: saúde, carro, perda de renda.",
        "Referência comum: de 3 a 12 meses do seu custo de vida.",
        "Fica em aplicação segura e com resgate rápido.",
    ]),
    ("Regra 50-30-20", [
        "50% da renda para necessidades (moradia, contas, mercado).",
        "30% para desejos (lazer, compras, restaurantes).",
        "20% para poupar, investir ou quitar dívidas.",
    ]),
    ("Juros compostos", [
        "Você ganha juros sobre os juros já recebidos.",
        "O tempo é o maior aliado: começar cedo faz diferença.",
        "Também funcionam contra você nas dívidas!",
    ]),
    ("Cartão de crédito", [
        "O rotativo está entre os juros mais altos do país.",
        "Pague sempre a fatura inteira, não o mínimo.",
        "Use o cartão como meio de pagamento, não como renda extra.",
    ]),
    ("O que é o CDI?", [
        "É a taxa dos empréstimos entre bancos.",
        "Anda muito perto da Selic.",
        "Serve de referência para CDB, LCI, LCA e fundos.",
    ]),
    ("O que é a Selic?", [
        "É a taxa básica de juros da economia brasileira.",
        "Definida pelo Copom, do Banco Central.",
        "Influencia empréstimos, financiamentos e a renda fixa.",
    ]),
    ("Tesouro Direto", [
        "Você empresta dinheiro ao governo federal.",
        "Há títulos atrelados à Selic, à inflação ou prefixados.",
        "Dá para começar com valores baixos.",
    ]),
    ("O que é o FGC?", [
        "Fundo Garantidor de Créditos.",
        "Protege aplicações como CDB, LCI e LCA, até um limite por CPF e por instituição.",
        "Não cobre ações, fundos de investimento nem Tesouro Direto.",
    ]),
    ("Inflação", [
        "É o aumento geral dos preços ao longo do tempo.",
        "Ela reduz o poder de compra do dinheiro parado.",
        "Bom investimento é o que rende acima da inflação.",
    ]),
    ("Diversificação", [
        "Não coloque todos os ovos na mesma cesta.",
        "Misture classes: renda fixa, ações, fundos imobiliários...",
        "Reduz o impacto de um investimento que vá mal.",
    ]),
    ("Liquidez", [
        "É a facilidade de transformar o investimento em dinheiro.",
        "Liquidez diária: resgate em até um dia útil.",
        "Combine o prazo do investimento com o seu objetivo.",
    ]),
    ("O que são ações?", [
        "Pequenas partes de uma empresa negociadas na bolsa.",
        "Você pode ganhar com valorização e com dividendos.",
        "O preço oscila: é renda variável, com risco maior.",
    ]),
    ("Dividendos", [
        "Parte do lucro que a empresa distribui aos acionistas.",
        "Não é garantido: depende do resultado da empresa.",
        "Reinvestir os dividendos acelera os juros compostos.",
    ]),
    ("Fundos imobiliários (FIIs)", [
        "Investem em imóveis ou títulos do setor imobiliário.",
        "São negociados na bolsa, como ações.",
        "Costumam distribuir rendimentos mensais, mas eles variam.",
    ]),
    ("O que é o Ibovespa?", [
        "É o principal índice da bolsa brasileira, a B3.",
        "Reúne as ações mais negociadas.",
        "Mostra, em média, o humor do mercado.",
    ]),
    ("Renda fixa x variável", [
        "Renda fixa: regra de rendimento definida na aplicação.",
        "Renda variável: o retorno muda com o mercado.",
        "Mais retorno esperado costuma vir com mais risco.",
    ]),
    ("Perfil de investidor", [
        "Conservador, moderado ou arrojado.",
        "Depende do seu objetivo, prazo e tolerância a perdas.",
        "Corretoras aplicam um questionário (suitability).",
    ]),
    ("Taxas importam", [
        "Taxa de administração, performance e custódia.",
        "Pequenas taxas fazem grande diferença em muitos anos.",
        "Compare o custo antes de escolher um produto.",
    ]),
    ("Dívidas: por onde começar", [
        "Liste todas: valor, juros e prazo.",
        "Priorize quitar as de juros mais altos.",
        "Negocie: muitas empresas oferecem descontos à vista.",
    ]),
    ("Orçamento pessoal", [
        "Anote tudo o que entra e sai por um mês.",
        "Separe gastos fixos e variáveis.",
        "Você não controla o que não mede.",
    ]),
    ("Pague-se primeiro", [
        "Separe a parte de investir assim que receber.",
        "Viva com o que sobra, não invista o que sobra.",
        "Automatize a transferência para não esquecer.",
    ]),
    ("O que é Bitcoin?", [
        "Criptomoeda descentralizada, criada em 2009.",
        "Oferta máxima limitada a 21 milhões de unidades.",
        "Preço muito volátil: alto risco.",
    ]),
    ("Criptomoedas: cuidados", [
        "Desconfie de promessas de lucro garantido.",
        "Proteja senhas e frases de recuperação: quem tem, controla.",
        "Invista só o que você aceita ver oscilar muito.",
    ]),
    ("Golpes financeiros", [
        "Rentabilidade alta e garantida é sinal de alerta.",
        "Pirâmides dependem sempre de novos participantes.",
        "Confira se a empresa é autorizada pela CVM ou pelo Banco Central.",
    ]),
    ("CDB, LCI e LCA", [
        "Títulos emitidos por bancos.",
        "LCI e LCA são isentas de IR para pessoa física.",
        "Dentro do limite, contam com a garantia do FGC.",
    ]),
    ("Imposto de renda na renda fixa", [
        "Em vários produtos a alíquota cai com o tempo de aplicação.",
        "Quanto mais tempo investido, menor a alíquota nesses casos.",
        "Algumas aplicações são isentas: confira cada produto.",
    ]),
    ("Metas financeiras", [
        "Defina objetivo, valor e prazo.",
        "Curto, médio e longo prazo pedem investimentos diferentes.",
        "Meta clara facilita manter a disciplina.",
    ]),
    ("Aposentadoria", [
        "Quanto antes começar, menor o esforço mensal.",
        "Previdência privada: PGBL e VGBL têm regras diferentes.",
        "Revise o plano conforme a vida muda.",
    ]),
    ("Consumo consciente", [
        "Espere 24 horas antes de compras por impulso.",
        "Pergunte: eu preciso ou só quero agora?",
        "Pequenos gastos diários somam muito no ano.",
    ]),
    ("Efeito do tempo", [
        "Investir pouco por muitos anos pode superar muito por pouco tempo.",
        "Constância vale mais que tentar acertar o melhor momento.",
        "Comece com o que puder e aumente aos poucos.",
    ]),
]


# ---------- utilidades ----------
def env(nome, obrigatoria=True):
    v = (os.environ.get(nome) or "").strip()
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


def fonte(tam, negrito=False):
    nome = "DejaVuSans-Bold.ttf" if negrito else "DejaVuSans.ttf"
    for pasta in ("/usr/share/fonts/truetype/dejavu", "/Library/Fonts", "C:/Windows/Fonts"):
        caminho = os.path.join(pasta, nome)
        if os.path.exists(caminho):
            return ImageFont.truetype(caminho, tam)
    return ImageFont.load_default()


def quebrar(texto, fnt, largura, draw):
    linhas, atual = [], ""
    for palavra in texto.split():
        teste = f"{atual} {palavra}".strip()
        if draw.textlength(teste, font=fnt) <= largura:
            atual = teste
        else:
            linhas.append(atual)
            atual = palavra
    if atual:
        linhas.append(atual)
    return linhas


def escolher_dica():
    """3 vídeos por dia, sem repetir até passar por todas as dicas."""
    slot = 0 if AGORA.hour < 10 else (1 if AGORA.hour < 16 else 2)
    indice = (AGORA.date().toordinal() * 3 + slot) % len(DICAS)
    return DICAS[indice]


# ---------- vídeo ----------
CORES = [(13, 17, 23), (16, 42, 67), (20, 60, 50), (60, 30, 70)]
DESTAQUE = (46, 204, 113)


def slide(caminho, titulo_topo, texto, numero, total, fundo):
    img = Image.new("RGB", (W, H), fundo)
    d = ImageDraw.Draw(img)

    # barra de progresso
    d.rectangle([80, 160, W - 80, 172], fill=(60, 70, 80))
    d.rectangle([80, 160, 80 + (W - 160) * numero // total, 172], fill=DESTAQUE)

    d.text((80, 220), titulo_topo.upper(), font=fonte(42, True), fill=DESTAQUE)

    f = fonte(76, True)
    linhas = quebrar(texto, f, W - 160, d)
    altura = len(linhas) * 100
    y = (H - altura) // 2
    for linha in linhas:
        d.text((80, y), linha, font=f, fill=(255, 255, 255))
        y += 100

    d.text((80, H - 200), DISCLAIMER, font=fonte(30), fill=(150, 160, 170))
    img.save(caminho)


def para_fala(texto):
    for sigla, fala in PRONUNCIA.items():
        texto = re.sub(rf"\b{re.escape(sigla)}\b", fala, texto)
    return texto


def narrar(texto, caminho_mp3):
    """Gera a voz. Tenta Edge TTS (mais natural) e, se falhar, Google TTS."""
    fala = para_fala(texto)
    try:
        import edge_tts

        async def _gerar():
            await edge_tts.Communicate(fala, VOZ, rate="+5%").save(caminho_mp3)

        asyncio.run(_gerar())
        if os.path.getsize(caminho_mp3) > 1000:
            return
    except Exception as e:  # noqa: BLE001
        print(f"Edge TTS falhou ({str(e)[:80]}), usando Google TTS.")
    from gtts import gTTS

    gTTS(fala, lang="pt", tld="com.br").save(caminho_mp3)


def duracao_audio(caminho):
    saida = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", caminho],
        capture_output=True, text=True, check=True,
    ).stdout
    return float(json.loads(saida)["format"]["duration"])


def roteiro(titulo, pontos):
    """(texto do slide, texto falado) para cada slide."""
    itens = [(titulo, f"Dica de educação financeira: {titulo}.")]
    for i, p in enumerate(pontos):
        itens.append((p, f"{ORDINAIS[i]}: {p}"))
    itens.append((
        "Salve este vídeo e compartilhe com quem precisa!",
        "Lembrando: este conteúdo é educativo e não é recomendação de investimento. "
        "Salve este vídeo e siga o perfil para mais dicas.",
    ))
    return itens


def gerar_video(titulo, pontos, saida="reel.mp4"):
    if not shutil.which("ffmpeg"):
        sys.exit("ffmpeg não encontrado (o workflow instala automaticamente).")
    pasta = tempfile.mkdtemp()
    itens = roteiro(titulo, pontos)
    total = len(itens)
    segmentos = []
    for i, (texto, fala) in enumerate(itens):
        png = os.path.join(pasta, f"s{i:02d}.png")
        mp3 = os.path.join(pasta, f"s{i:02d}.mp3")
        seg = os.path.join(pasta, f"s{i:02d}.mp4")
        slide(png, "Educação financeira" if i == 0 else titulo, texto, i + 1, total, CORES[i % len(CORES)])
        narrar(fala, mp3)
        dur = duracao_audio(mp3) + PAUSA
        subprocess.run([
            "ffmpeg", "-y", "-loglevel", "error",
            "-loop", "1", "-framerate", "30", "-i", png, "-i", mp3,
            "-t", f"{dur:.2f}", "-af", "apad",
            "-c:v", "libx264", "-preset", "veryfast", "-tune", "stillimage",
            "-pix_fmt", "yuv420p", "-r", "30",
            "-c:a", "aac", "-ar", "44100", "-ac", "2", "-b:a", "128k",
            seg,
        ], check=True)
        segmentos.append(seg)

    lista = os.path.join(pasta, "lista.txt")
    with open(lista, "w") as f:
        f.writelines(f"file '{s}'\n" for s in segmentos)
    subprocess.run([
        "ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lista,
        "-c", "copy", "-movflags", "+faststart", saida,
    ], check=True)
    print(f"Vídeo gerado: {duracao_audio(saida):.1f} segundos")
    return saida


def gerar_legenda(titulo, pontos):
    corpo = "\n".join(f"✅ {p}" for p in pontos)
    return f"💡 {titulo}\n\n{corpo}\n\n{DISCLAIMER}\n\n{HASHTAGS}"


# ---------- upload (GitHub Pages, sem R2) ----------
def subir_video(caminho):
    from publicador import publicar_no_site

    return publicar_no_site(caminho, f"reels/{AGORA.strftime('%Y-%m-%d_%H%M')}.mp4")


# ---------- Instagram (Reels) ----------
def checar_meta(r, etapa):
    if r.ok:
        return
    try:
        err = r.json().get("error", {})
        detalhe = (
            f"{err.get('message')} | code={err.get('code')} | "
            f"subcode={err.get('error_subcode')} | {err.get('error_user_msg', '')}"
        )
    except Exception:  # noqa: BLE001
        detalhe = r.text[:300]
    raise RuntimeError(f"Meta recusou ({etapa}, HTTP {r.status_code}): {detalhe}")


def publicar_reel(url_video, legenda):
    base = f"https://graph.facebook.com/v21.0/{env('IG_USER_ID')}"
    token = env("IG_ACCESS_TOKEN")

    r = requests.post(
        f"{base}/media",
        data={
            "media_type": "REELS",
            "video_url": url_video,
            "caption": legenda,
            "share_to_feed": "true",
            "access_token": token,
        },
        timeout=60,
    )
    checar_meta(r, "criar reel")
    creation_id = r.json()["id"]

    # vídeo demora para processar: espera até ~5 minutos
    for _ in range(30):
        s = requests.get(
            f"https://graph.facebook.com/v21.0/{creation_id}",
            params={"fields": "status_code,status", "access_token": token},
            timeout=20,
        ).json()
        status = s.get("status_code")
        print(f"Processando vídeo: {status}")
        if status == "FINISHED":
            break
        if status == "ERROR":
            raise RuntimeError(f"A Meta não conseguiu processar o vídeo: {s.get('status')}")
        time.sleep(10)
    else:
        raise RuntimeError("O vídeo não terminou de processar a tempo.")

    r = requests.post(
        f"{base}/media_publish",
        data={"creation_id": creation_id, "access_token": token},
        timeout=60,
    )
    checar_meta(r, "publicar reel")
    return r.json()["id"]


# ---------- YouTube (Shorts) ----------
def token_youtube():
    """Troca o refresh token (permanente) por um access token (dura 1 hora)."""
    r = requests.post(
        "https://oauth2.googleapis.com/token",
        data={
            "client_id": env("YT_CLIENT_ID"),
            "client_secret": env("YT_CLIENT_SECRET"),
            "refresh_token": env("YT_REFRESH_TOKEN"),
            "grant_type": "refresh_token",
        },
        timeout=30,
    )
    if not r.ok:
        raise RuntimeError(f"Google recusou o token (HTTP {r.status_code}): {r.text[:300]}")
    return r.json()["access_token"]


def publicar_youtube(caminho_video, titulo, legenda):
    token = token_youtube()
    titulo_yt = f"{titulo} | Educação financeira #Shorts"[:100]
    metadados = {
        "snippet": {
            "title": titulo_yt,
            "description": legenda,
            "tags": ["educação financeira", "finanças pessoais", "investimentos", "dinheiro", "shorts"],
            "categoryId": "27",  # Educação
            "defaultLanguage": "pt-BR",
            "defaultAudioLanguage": "pt-BR",
        },
        "status": {
            "privacyStatus": os.environ.get("YT_PRIVACIDADE", "public"),
            "selfDeclaredMadeForKids": False,
            "containsSyntheticMedia": True,  # narração com voz sintética (transparência)
        },
    }
    tamanho = os.path.getsize(caminho_video)

    # 1) inicia o envio "resumable"
    r = requests.post(
        "https://www.googleapis.com/upload/youtube/v3/videos",
        params={"uploadType": "resumable", "part": "snippet,status"},
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json; charset=UTF-8",
            "X-Upload-Content-Type": "video/mp4",
            "X-Upload-Content-Length": str(tamanho),
        },
        json=metadados,
        timeout=60,
    )
    if not r.ok:
        raise RuntimeError(f"YouTube recusou (iniciar envio, HTTP {r.status_code}): {r.text[:400]}")
    url_envio = r.headers["Location"]

    # 2) envia o arquivo
    with open(caminho_video, "rb") as f:
        r = requests.put(
            url_envio,
            headers={"Content-Type": "video/mp4", "Content-Length": str(tamanho)},
            data=f,
            timeout=600,
        )
    if not r.ok:
        raise RuntimeError(f"YouTube recusou (enviar vídeo, HTTP {r.status_code}): {r.text[:400]}")
    dados = r.json()
    print(f"Privacidade no YouTube: {dados.get('status', {}).get('privacyStatus')}")
    return dados["id"]


# ---------- principal ----------
def main():
    titulo, pontos = escolher_dica()
    print(f"Tema: {titulo}")
    legenda = gerar_legenda(titulo, pontos)
    video = gerar_video(titulo, pontos)

    if os.environ.get("DRY_RUN") == "1":
        print("=== MODO TESTE (nada foi publicado) ===")
        print(legenda)
        return

    plataformas = [p.strip().lower() for p in os.environ.get("PLATAFORMAS", "youtube").split(",") if p.strip()]
    erros = []

    if "youtube" in plataformas:
        try:
            vid = publicar_youtube(video, titulo, legenda)
            avisar(f"✅ Short publicado no YouTube: https://youtube.com/shorts/{vid}")
        except Exception as e:  # noqa: BLE001
            erros.append(f"YouTube: {e}")

    if "instagram" in plataformas:
        try:
            url = subir_video(video)
            post_id = publicar_reel(url, legenda)
            avisar(f"✅ Reel publicado no Instagram: {titulo} (id {post_id})")
        except Exception as e:  # noqa: BLE001
            erros.append(f"Instagram: {e}")

    if erros:
        raise RuntimeError(" || ".join(erros))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        avisar(f"❌ Erro ao publicar o vídeo: {e}")
        raise
