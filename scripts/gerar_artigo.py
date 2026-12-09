"""
Pipeline completo de publicação de artigos — Universo Aquarismo
===============================================================
Fluxo:
  1. Carrega variáveis de ambiente (suporta .env na raiz do projeto)
  2. Busca a próxima keyword pendente no Supabase
  3. Gera artigo completo via Claude API
  4. Busca imagem de destaque no Unsplash e salva em public/images/blog/
  5. Injeta heroImage no frontmatter e salva src/content/blog/<slug>.md
  6. Faz git add → commit → push (dispara deploy automático no Vercel)
  7. Atualiza status para 'publicado' no Supabase

Uso local:
  python scripts/gerar_artigo.py

Uso via GitHub Actions:
  Defina os secrets no repositório e o workflow chama este mesmo script.

Variáveis de ambiente obrigatórias:
  ANTHROPIC_API_KEY, SUPABASE_URL, SUPABASE_KEY

Variáveis opcionais:
  UNSPLASH_ACCESS_KEY  — sem ela a imagem é pulada
  GIT_USER_NAME        — nome para o commit (padrão: "github-actions[bot]")
  GIT_USER_EMAIL       — e-mail para o commit
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path

# Garante suporte a emojis/UTF-8 no terminal Windows
os.environ.setdefault("PYTHONUTF8", "1")
if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]

import httpx
import anthropic


# ─── Logging ──────────────────────────────────────────────────────────────────

def log(msg: str) -> None:
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


# ─── Carregamento de .env ─────────────────────────────────────────────────────

def _carregar_dotenv() -> None:
    """Lê o .env na raiz do projeto e injeta no os.environ (sem dependência externa)."""
    env_path = Path(__file__).parent.parent / ".env"
    if not env_path.exists():
        return
    log(f"📄 Carregando variáveis de {env_path}")
    with open(env_path, encoding="utf-8") as f:
        for linha in f:
            linha = linha.strip()
            if not linha or linha.startswith("#") or "=" not in linha:
                continue
            chave, _, valor = linha.partition("=")
            chave = chave.strip()
            valor = valor.strip().strip('"').strip("'")
            os.environ.setdefault(chave, valor)


_carregar_dotenv()


# ─── Configuração ─────────────────────────────────────────────────────────────

def _env(nome: str, obrigatorio: bool = True) -> str:
    valor = os.environ.get(nome, "")
    if obrigatorio and not valor:
        log(f"❌ Variável de ambiente obrigatória não definida: {nome}")
        sys.exit(1)
    return valor


ANTHROPIC_API_KEY   = _env("ANTHROPIC_API_KEY")
SUPABASE_URL        = _env("SUPABASE_URL")
SUPABASE_KEY        = _env("SUPABASE_KEY")
UNSPLASH_ACCESS_KEY = _env("UNSPLASH_ACCESS_KEY", obrigatorio=False)

GIT_USER_NAME  = os.environ.get("GIT_USER_NAME",  "github-actions[bot]")
GIT_USER_EMAIL = os.environ.get("GIT_USER_EMAIL", "github-actions[bot]@users.noreply.github.com")

SUPABASE_HEADERS = {
    "apikey": SUPABASE_KEY,
    "Authorization": f"Bearer {SUPABASE_KEY}",
    "Content-Type": "application/json",
    "Prefer": "return=representation",
}

# Raiz do projeto (um nível acima de scripts/)
PROJETO_ROOT = Path(__file__).parent.parent

# Arquivo que persiste os IDs de fotos já usadas do Unsplash (commitado no git)
UNSPLASH_USED_FILE = Path(__file__).parent / "unsplash_used.json"
# Imagem padrão usada como fallback quando o Unsplash falha ou não encontra nova foto
IMAGEM_PADRAO = PROJETO_ROOT / "public" / "images" / "blog" / "default.jpg"

# Imagens de artigo ficam em src/assets/blog (processadas pelo pipeline de imagem
# do Astro via schema.image() em content/config.ts) — NÃO em public/images/blog.
DESTINO_IMAGENS = PROJETO_ROOT / "src" / "assets" / "blog"


# ─── Supabase ─────────────────────────────────────────────────────────────────

def buscar_keyword() -> dict | None:
    """Retorna a próxima keyword com status != 'publicado', ordenada por id, ou None."""
    log("🔍 Buscando palavra-chave pendente no Supabase...")
    resp = httpx.get(
        f"{SUPABASE_URL}/rest/v1/palavras_chave_aquario",
        headers=SUPABASE_HEADERS,
        params={"status": "neq.publicado", "order": "id.asc", "limit": "1"},
        timeout=15,
    )
    resp.raise_for_status()
    rows = resp.json()
    return rows[0] if rows else None


def contar_pendentes() -> int:
    """Quantas keywords ainda não foram publicadas."""
    resp = httpx.get(
        f"{SUPABASE_URL}/rest/v1/palavras_chave_aquario",
        headers={**SUPABASE_HEADERS, "Prefer": "count=exact"},
        params={"status": "neq.publicado", "select": "id", "limit": "1"},
        timeout=15,
    )
    resp.raise_for_status()
    return int(resp.headers.get("content-range", "*/0").split("/")[-1])


def gh_aviso(nivel: str, msg: str) -> None:
    """Anotação do GitHub Actions (aparece no resumo da execução)."""
    log(msg)
    if os.environ.get("GITHUB_ACTIONS"):
        print(f"::{nivel}::{msg}", flush=True)


# Abaixo desse número de keywords pendentes, o workflow emite um aviso
LIMITE_FILA_BAIXA = 5


def marcar_publicado(row_id: int) -> None:
    """Atualiza status → 'publicado' e define publicado_em com a data atual."""
    resp = httpx.patch(
        f"{SUPABASE_URL}/rest/v1/palavras_chave_aquario",
        headers=SUPABASE_HEADERS,
        params={"id": f"eq.{row_id}"},
        json={"status": "publicado", "publicado_em": date.today().isoformat()},
        timeout=15,
    )
    resp.raise_for_status()
    log(f"✅ Supabase: id={row_id} marcado como 'publicado'")


# ─── Geração do artigo (Claude) ───────────────────────────────────────────────

_PROMPT_SISTEMA = """
Você é um redator editorial sênior especializado em aquarismo.
Escreva artigos completos, profundos e prontos para publicação,
alinhados com E-E-A-T e políticas do Google AdSense.

Regras obrigatórias:
- Nunca use keyword stuffing
- Nunca use clickbait ou promessas falsas
- Escreva em português brasileiro natural
- Varie o ritmo: alterne frases curtas e longas
- Parágrafos com no máximo 4 linhas
- Use tabelas para comparações sempre que relevante
- O site não tem seção de comentários: nunca peça para o leitor comentar,
  deixar dúvidas ou compartilhar experiências "nos comentários". Para dúvidas,
  indique a página de contato (/contato)
- Não use H1 (# ) no corpo: o título já vem do frontmatter. Use ## e ###
- Não invente estatísticas, pesquisas, levantamentos, depoimentos ou
  experiência pessoal ("em 20 anos de aquarismo..."). Não cite lojas,
  ferramentas, aplicativos ou especificações de produtos (PAR, watts, preço)
  que você não tenha certeza de que existem e estão corretos
- Trate como opcionais, com resultados discutidos, técnicas sem consenso
  (por exemplo, a "siesta" no fotoperíodo)

Valores de referência do site (os artigos-pilar usam estes números; não
contradiga, e se precisar citar um valor, use exatamente estas faixas):
- PAR no substrato em aquário plantado: 15 a 30 µmol/m²/s (plantas de luz
  baixa, CO2 dispensável); 30 a 50 (luz média, carbono líquido ou CO2
  recomendado); 50 a 100 ou mais (luz alta, CO2 injetado necessário)
- Horas de luz: plantado 6 a 8 h por dia (6 h em aquário recém-montado,
  subindo no máximo 30 min por semana); só peixes 8 a 10 h de luz fraca a
  moderada; marinho com corais 8 a 10 h no total, com 4 a 6 h de pico e rampas
- PAR de corais: moles e zoantídeos 50 a 150; LPS 100 a 200; SPS 200 a 400
- Temperatura de cor: plantado 6.500 a 7.000 K; só peixes 6.500 a 7.500 K;
  marinho com corais 10.000 a 20.000 K
- LED é cerca de 1,5 a 2 vezes mais eficiente que fluorescente (35 a 50% menos
  energia para a mesma luz). Fluorescentes T5/T8 estão saindo do mercado
- Para água doce, prefira IRC (índice de reprodução de cor) acima de 80
- Watts e lúmens por litro são só estimativas; o que decide é o PAR na
  profundidade do aquário

Retorne SOMENTE o conteúdo do arquivo Markdown, começando com o frontmatter YAML (---).
Não inclua nenhum texto antes ou depois do arquivo .md.
""".strip()


# Categorias aceitas no site (src/utils/categories.ts)
CATEGORIAS_VALIDAS = ("Iluminação LED", "Plantas Aquáticas", "Aquário Marinho", "Peixes")

# Artigo-pilar de cada categoria: todo artigo novo deve linkar o da sua categoria
PILARES = {
    "Iluminação LED": "melhor-iluminacao-para-aquario",
    "Plantas Aquáticas": "iluminacao-para-aquario-plantado",
    "Aquário Marinho": "iluminacao-para-aquario-marinho",
    "Peixes": "iluminacao-para-aquario-de-peixes",
}
BLOG_DIR = PROJETO_ROOT / "src" / "content" / "blog"


def _artigos_existentes() -> list[tuple[str, str, str]]:
    """(slug, título, categoria) dos artigos publicados, para os links internos."""
    artigos = []
    for md in sorted(BLOG_DIR.glob("*.md")):
        texto = md.read_text(encoding="utf-8")
        titulo = re.search(r'^title:\s*"?(.*?)"?\s*$', texto, re.MULTILINE)
        cat = re.search(r'^category:\s*"?(.*?)"?\s*$', texto, re.MULTILINE)
        if re.search(r'^draft:\s*true', texto, re.MULTILINE):
            continue
        artigos.append((md.stem, titulo.group(1) if titulo else md.stem, cat.group(1) if cat else ""))
    return artigos


def _bloco_links(categoria: str | None) -> str:
    artigos = _artigos_existentes()
    lista = "\n".join(f"- /blog/{slug} — {titulo} ({cat})" for slug, titulo, cat in artigos)
    if categoria in PILARES:
        pilar = f"/blog/{PILARES[categoria]}"
        regra_pilar = f"Inclua obrigatoriamente um link para o artigo-pilar da categoria: {pilar}"
    else:
        regra_pilar = ("Inclua obrigatoriamente um link para o artigo-pilar da categoria escolhida: "
                       + "; ".join(f"{c}: /blog/{s}" for c, s in PILARES.items()))
    return f"""Links internos:
- {regra_pilar}, de preferência na introdução ou na conclusão.
- Inclua mais 2 a 4 links contextuais para artigos relacionados desta lista,
  em Markdown, no formato [texto descritivo](/blog/slug), sem barra no final.
- Use SOMENTE endereços desta lista. Não invente outros.

Artigos publicados:
{lista}"""


def _limpar_artigo(conteudo: str) -> str:
    """Remove H1 do corpo e links internos para artigos que não existem."""
    partes = conteudo.split("---", 2)
    if len(partes) == 3:
        corpo = re.sub(r"^# .*\n+", "", partes[2], flags=re.MULTILINE)
        conteudo = "---".join([partes[0], partes[1], corpo])
    existentes = {slug for slug, _, _ in _artigos_existentes()}

    def _link(m: re.Match) -> str:
        slug = m.group(2).strip("/")
        if slug in existentes:
            return f"[{m.group(1)}](/blog/{slug})"
        log(f"⚠️  Link para artigo inexistente removido: /blog/{slug}")
        return m.group(1)

    return re.sub(r"\[([^\]]+)\]\(/blog/([^)#\s]+)\)", _link, conteudo)


def _montar_prompt(keyword: str, intencao: str, categoria: str | None) -> str:
    hoje = date.today().isoformat()
    return f"""
Crie um artigo SEO completo para o blog Universo Aquarismo.

Palavra-chave principal: "{keyword}"
Intenção de busca: {intencao}
Data de publicação: {hoje}

O arquivo deve começar com frontmatter YAML exatamente neste formato:
---
title: "[Título atrativo com a keyword, máximo 60 caracteres]"
description: "[Meta description com keyword, 120-155 caracteres]"
pubDate: {hoje}
category: "{categoria or '[uma destas, exatamente como escrito: ' + ' | '.join(CATEGORIAS_VALIDAS) + ']'}"
tags: [lista de 5-7 tags relevantes em kebab-case]
readTime: [número estimado de minutos de leitura]
featured: false
draft: false
---

Depois do frontmatter, escreva o artigo completo com:
1. Introdução direta (sem "Neste artigo veremos...")
2. Seções H2 com conteúdo substancial
3. Ao menos uma tabela comparativa quando relevante
4. Seção ## Perguntas Frequentes com 4-5 perguntas reais
5. Conclusão com CTA natural

Tamanho: 1.500 a 2.500 palavras.

{_bloco_links(categoria)}
""".strip()


def gerar_artigo(keyword: str, intencao: str, categoria: str | None) -> str:
    log(f"🤖 Gerando artigo via Claude para: '{keyword}'...")
    client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
    # Streaming: com o pensamento adaptativo, o raciocínio também conta em
    # max_tokens, e respostas longas sem streaming estouram o timeout HTTP.
    # fallbacks="default": se o modelo recusar o pedido, a API refaz no modelo
    # de reserva dentro da mesma chamada.
    with client.beta.messages.stream(
        model="claude-sonnet-5-5",
        max_tokens=64000,
        system=_PROMPT_SISTEMA,
        messages=[{"role": "user", "content": _montar_prompt(keyword, intencao, categoria)}],
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    ) as stream:
        message = stream.get_final_message()

    if message.stop_reason == "max_tokens":
        # Não publica artigo cortado no meio (foi o que gerou os posts truncados)
        raise RuntimeError("Artigo truncado: a resposta atingiu o limite de max_tokens.")
    if message.stop_reason == "refusal":
        raise RuntimeError(f"O modelo recusou gerar o artigo: {message.stop_details}")
    # A resposta pode começar com um bloco de pensamento: junta só os blocos de texto
    conteudo = "".join(b.text for b in message.content if b.type == "text").strip()
    if not conteudo:
        raise RuntimeError("Resposta sem texto — artigo não gerado.")
    if categoria:
        # Garante a categoria da fila mesmo que o modelo escolha outra
        conteudo = re.sub(r'^category:.*$', f'category: "{categoria}"', conteudo,
                          count=1, flags=re.MULTILINE)
    conteudo = _limpar_artigo(conteudo)
    pilar = PILARES.get(categoria or "")
    if pilar and f"/blog/{pilar})" not in conteudo:
        gh_aviso("warning", f"O artigo não tem link para o pilar /blog/{pilar}.")
    log(f"✍️  Artigo gerado ({len(conteudo.split())} palavras aprox.)")
    return conteudo


# ─── Imagem de destaque (Unsplash) ────────────────────────────────────────────

_TERMOS_EN: dict[str, str] = {
    "aquário": "aquarium", "peixe": "fish", "peixes": "fish",
    "planta": "plant", "plantas": "plants", "iluminação": "lighting",
    "lâmpada": "lamp", "luminária": "light fixture", "led": "led",
    "tropical": "tropical", "coral": "coral reef", "água": "water",
    "filtro": "filter", "bomba": "pump", "algas": "algae",
    "temperatura": "temperature", "ph": "ph water",
}


def _keyword_en(keyword: str) -> str:
    resultado = keyword.lower()
    for pt, en in _TERMOS_EN.items():
        resultado = resultado.replace(pt, en)
    return resultado


def _carregar_ids_usados() -> set[str]:
    """Retorna o conjunto de IDs de fotos do Unsplash já utilizadas."""
    if UNSPLASH_USED_FILE.exists():
        return set(json.loads(UNSPLASH_USED_FILE.read_text(encoding="utf-8")))
    return set()


def _registrar_id_usado(photo_id: str) -> None:
    """Adiciona o photo_id ao arquivo de controle e salva."""
    ids = _carregar_ids_usados()
    ids.add(photo_id)
    UNSPLASH_USED_FILE.write_text(
        json.dumps(sorted(ids), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def _buscar_foto_nova(query: str, usados: set[str]) -> dict | None:
    """Busca até 10 fotos no Unsplash e retorna a primeira ainda não utilizada."""
    resp = httpx.get(
        "https://api.unsplash.com/search/photos",
        headers={"Authorization": f"Client-ID {UNSPLASH_ACCESS_KEY}"},
        params={"query": query, "per_page": 10, "orientation": "landscape"},
        timeout=15,
    )
    resp.raise_for_status()
    for foto in resp.json().get("results", []):
        if foto["id"] not in usados:
            return foto
    return None


def _usar_imagem_padrao(slug: str) -> str:
    """Copia a imagem padrão para o slug e retorna o caminho de import relativo."""
    DESTINO_IMAGENS.mkdir(parents=True, exist_ok=True)
    shutil.copy2(IMAGEM_PADRAO, DESTINO_IMAGENS / f"{slug}.jpg")
    log("🖼️  Usando imagem padrão (fallback).")
    return f"../../assets/blog/{slug}.jpg"


def buscar_imagem_unsplash(keyword: str, slug: str) -> str:
    """Busca foto inédita no Unsplash e salva em src/assets/blog/{slug}.jpg.
    Garante sempre um caminho de retorno — usa imagem padrão se o Unsplash falhar."""
    destino = DESTINO_IMAGENS
    destino.mkdir(parents=True, exist_ok=True)

    if not UNSPLASH_ACCESS_KEY:
        log("⚠️  UNSPLASH_ACCESS_KEY não definido — usando imagem padrão.")
        return _usar_imagem_padrao(slug)

    log("🖼️  Buscando imagem inédita no Unsplash...")
    try:
        usados = _carregar_ids_usados()
        query  = _keyword_en(keyword)

        # Tenta com a keyword traduzida; se não achar, usa fallback genérico
        foto = _buscar_foto_nova(query, usados)
        if not foto:
            log(f"⚠️  Nenhuma foto nova para '{query}' — tentando fallback genérico...")
            foto = _buscar_foto_nova("aquarium fish nature", usados)

        if not foto:
            log("⚠️  Todas as fotos do Unsplash já foram usadas — usando imagem padrão.")
            return _usar_imagem_padrao(slug)

        img_bytes = httpx.get(
            foto["urls"]["regular"], timeout=30, follow_redirects=True
        ).content

        arquivo = destino / f"{slug}.jpg"
        arquivo.write_bytes(img_bytes)
        _registrar_id_usado(foto["id"])

        autor  = foto["user"]["name"]
        perfil = foto["user"]["links"]["html"]
        log(f"🖼️  Imagem salva: src/assets/blog/{slug}.jpg  (foto: {autor} — {perfil})")
        return f"../../assets/blog/{slug}.jpg"

    except Exception as exc:
        log(f"⚠️  Erro no Unsplash ({exc}) — usando imagem padrão.")
        return _usar_imagem_padrao(slug)


def injetar_hero_image(conteudo: str, hero_path: str) -> str:
    """Insere heroImage no frontmatter gerado pelo Claude."""
    partes = conteudo.split("---", 2)
    if len(partes) >= 3:
        partes[1] = partes[1].rstrip("\n") + f'\nheroImage: "{hero_path}"\n'
        return "---".join(partes)
    return conteudo


# ─── Slug e arquivo ───────────────────────────────────────────────────────────

_ACENTOS = str.maketrans(
    "áàãâéêíóõôúüç",
    "aaaaeeiooouuc",
)


def keyword_para_slug(keyword: str) -> str:
    slug = keyword.lower().translate(_ACENTOS)
    return re.sub(r"[^a-z0-9]+", "-", slug).strip("-")


def salvar_artigo(slug: str, conteudo: str) -> Path:
    caminho = PROJETO_ROOT / "src" / "content" / "blog" / f"{slug}.md"
    caminho.write_text(conteudo, encoding="utf-8")
    log(f"💾 Artigo salvo: src/content/blog/{slug}.md")
    return caminho


# ─── Git: add → commit → push ────────────────────────────────────────────────

def _git(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=PROJETO_ROOT,
        capture_output=True,
        text=True,
        check=check,
    )


def git_publicar(slug: str, keyword: str) -> bool:
    """Faz git add, commit e push. Retorna True se o push foi realizado."""
    log("📦 Preparando commit no git...")

    # Configura identidade (necessário em ambientes CI sem config global)
    _git("config", "user.name",  GIT_USER_NAME,  check=False)
    _git("config", "user.email", GIT_USER_EMAIL, check=False)

    # Adiciona artigo, imagem e controle de IDs do Unsplash
    arquivos: list[str] = [f"src/content/blog/{slug}.md"]
    img = DESTINO_IMAGENS / f"{slug}.jpg"
    if img.exists():
        arquivos.append(f"src/assets/blog/{slug}.jpg")
    if UNSPLASH_USED_FILE.exists():
        arquivos.append(f"scripts/unsplash_used.json")

    _git("add", *arquivos)

    # Verifica se há algo staged
    diff = _git("diff", "--staged", "--quiet", check=False)
    if diff.returncode == 0:
        log("ℹ️  Nenhuma mudança staged — artigo pode já estar publicado.")
        return False

    # Commit
    msg = f"feat: artigo '{slug}' publicado automaticamente"
    resultado = _git("commit", "-m", msg)
    log(f"✅ Commit: {resultado.stdout.strip().splitlines()[0]}")

    # Push
    push = _git("push")
    if push.returncode == 0:
        log("🚀 Push realizado — deploy no Vercel será iniciado automaticamente.")
        return True

    # Tenta setar upstream e fazer push novamente
    _git("push", "--set-upstream", "origin", "main")
    log("🚀 Push realizado (upstream configurado).")
    return True


# ─── Deploy Vercel ────────────────────────────────────────────────────────────

def vercel_deploy() -> bool:
    """Executa 'npx vercel deploy --prod --yes' para forçar o deploy em produção.
    Retorna True se o deploy foi confirmado como READY."""
    token = os.environ.get("VERCEL_TOKEN", "")
    if not token:
        log("⚠️  VERCEL_TOKEN não definido — pulando deploy automático.")
        return False
    log("🚀 Iniciando deploy no Vercel...")
    try:
        resultado = subprocess.run(
            ["npx", "vercel", "deploy", "--prod", "--yes", "--token", token],
            cwd=PROJETO_ROOT,
            capture_output=True,
            text=True,
            timeout=300,
        )
        saida = resultado.stdout + resultado.stderr
        if resultado.returncode == 0 and ("READY" in saida or "Deployment completed" in saida):
            log("✅ Deploy Vercel concluído com sucesso.")
            return True
        log(f"⚠️  Deploy Vercel retornou código {resultado.returncode}:\n{saida[-500:]}")
        return False
    except FileNotFoundError:
        log("⚠️  npx/vercel não encontrado — pulando deploy automático.")
        return False
    except subprocess.TimeoutExpired:
        log("⚠️  Deploy Vercel excedeu o tempo limite (5 min).")
        return False
    except Exception as exc:
        log(f"⚠️  Erro no deploy Vercel: {exc}")
        return False


# ─── Pipeline principal ───────────────────────────────────────────────────────

def main() -> None:
    log("=" * 60)
    log("🐠 Universo Aquarismo — Pipeline de publicação de artigos")
    log("=" * 60)

    # 1. Buscar keyword
    row = buscar_keyword()
    if not row:
        # Falha de propósito: com a fila vazia o site para de publicar,
        # e um "sucesso" silencioso escondeu isso por meses.
        gh_aviso("error", "Fila vazia: nenhuma palavra-chave pendente em "
                 "palavras_chave_aquario. Adicione novas keywords no Supabase.")
        sys.exit(1)

    keyword  = row["keyword"]
    intencao = row.get("intencao", "Informacional")
    categoria = row.get("categoria")
    if categoria not in CATEGORIAS_VALIDAS:
        categoria = None  # categoria fora da lista: o modelo escolhe
    row_id   = row["id"]
    log(f"🔑 Keyword: '{keyword}'  (id={row_id}, intenção={intencao})")

    slug = keyword_para_slug(keyword)
    log(f"🔗 Slug: {slug}")

    # 2. Gerar artigo
    conteudo = gerar_artigo(keyword, intencao, categoria)

    # 3. Buscar imagem (sempre retorna um caminho — usa fallback se necessário)
    hero_path = buscar_imagem_unsplash(keyword, slug)
    conteudo = injetar_hero_image(conteudo, hero_path)

    # 4. Salvar arquivo
    salvar_artigo(slug, conteudo)

    # 5. Git commit + push (se falhar, aborta antes de marcar no Supabase)
    try:
        publicado = git_publicar(slug, keyword)
    except subprocess.CalledProcessError as exc:
        log(f"❌ Erro no git: {exc.stderr.strip()}")
        log("   O arquivo foi salvo localmente, mas NÃO foi publicado.")
        log("   Status no Supabase NÃO foi atualizado.")
        sys.exit(1)

    if not publicado:
        gh_aviso("error", f"Nada foi commitado para '{slug}' — a keyword "
                 f"id={row_id} continua pendente e seria repetida amanhã.")
        sys.exit(1)

    # 6. Atualizar Supabase (só após push bem-sucedido)
    falhou = False
    try:
        marcar_publicado(row_id)
    except Exception as exc:
        gh_aviso("error", f"Artigo publicado, mas falhou ao marcar id={row_id} "
                 f"como publicado no Supabase ({exc}). Marque manualmente, senão "
                 "o mesmo artigo será gerado de novo.")
        falhou = True

    try:
        restantes = contar_pendentes()
        if restantes == 0:
            gh_aviso("warning", "Esta foi a última palavra-chave da fila. "
                     "Adicione novas antes da próxima execução.")
        elif restantes <= LIMITE_FILA_BAIXA:
            gh_aviso("warning", f"Fila quase vazia: restam {restantes} "
                     "palavra(s)-chave pendente(s).")
        else:
            log(f"📋 Restam {restantes} palavras-chave na fila.")
    except Exception as exc:
        log(f"⚠️  Não foi possível contar a fila: {exc}")

    # 7. Deploy no Vercel via CLI
    vercel_ok = vercel_deploy()

    log("=" * 60)
    log(f"✅ Pipeline concluído para '{keyword}'")
    log(f"   URL: https://universoaquarista.com/blog/{slug}/")
    if not vercel_ok:
        log("   ℹ️  Deploy via CLI não feito — a Vercel publica pelo push no main.")
    log("=" * 60)

    if falhou:
        sys.exit(1)


if __name__ == "__main__":
    main()
