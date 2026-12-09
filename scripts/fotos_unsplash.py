"""Busca e aplica fotos do Unsplash para as imagens de destaque dos artigos.

Roda no GitHub Actions (fotos-unsplash.yml), que tem o segredo UNSPLASH_ACCESS_KEY.

Modo "buscar": para cada "slug=busca1|busca2" (separados por ";"), baixa miniaturas
das candidatas em candidatas/<slug>/ e grava candidatas/<slug>/lista.json com autor,
descrição e página de cada foto, para escolher depois.

Modo "aplicar": para cada "slug=id_da_foto" (separados por ";"), baixa a foto em
1600 px para src/assets/blog/<slug>.jpg, avisa o Unsplash do download (exigência da
API), registra o id em scripts/unsplash_used.json e apaga candidatas/<slug>/.

Uso: python scripts/fotos_unsplash.py buscar "slug=planted aquarium|aquascape"
     python scripts/fotos_unsplash.py aplicar "slug=AbC123xyz"
"""

import json
import os
import shutil
import sys
from pathlib import Path

import httpx

RAIZ = Path(__file__).resolve().parent.parent
USADOS = RAIZ / "scripts" / "unsplash_used.json"
CANDIDATAS = RAIZ / "candidatas"
DESTINO = RAIZ / "src" / "assets" / "blog"
POR_BUSCA = 6

CHAVE = os.environ.get("UNSPLASH_ACCESS_KEY")
if not CHAVE:
    sys.exit("::error::Defina UNSPLASH_ACCESS_KEY.")
API = httpx.Client(
    base_url="https://api.unsplash.com",
    headers={"Authorization": f"Client-ID {CHAVE}", "Accept-Version": "v1"},
    timeout=30,
)


def usados() -> set[str]:
    return set(json.loads(USADOS.read_text(encoding="utf-8"))) if USADOS.exists() else set()


def pares(arg: str) -> list[tuple[str, str]]:
    out = []
    for item in arg.split(";"):
        if item.strip():
            slug, _, valor = item.partition("=")
            if not slug.strip() or not valor.strip():
                sys.exit(f"::error::Item inválido: '{item}' (use slug=valor).")
            out.append((slug.strip(), valor.strip()))
    return out


def baixar(url: str, destino: Path) -> None:
    r = httpx.get(url, timeout=60, follow_redirects=True)
    r.raise_for_status()
    destino.write_bytes(r.content)


def buscar(arg: str) -> None:
    ja_usadas = usados()
    for slug, buscas in pares(arg):
        pasta = CANDIDATAS / slug
        shutil.rmtree(pasta, ignore_errors=True)
        pasta.mkdir(parents=True)
        lista, vistos = [], set()
        for busca in [b.strip() for b in buscas.split("|") if b.strip()]:
            r = API.get("/search/photos", params={
                "query": busca, "per_page": 15, "orientation": "landscape", "content_filter": "high"})
            r.raise_for_status()
            achadas = 0
            for f in r.json().get("results", []):
                if f["id"] in ja_usadas or f["id"] in vistos:
                    continue
                vistos.add(f["id"])
                baixar(f["urls"]["small"], pasta / f"{f['id']}.jpg")
                lista.append({
                    "id": f["id"], "busca": busca,
                    "descricao": f.get("alt_description") or f.get("description") or "",
                    "autor": f["user"]["name"], "pagina": f["links"]["html"],
                    "largura": f["width"], "altura": f["height"],
                })
                achadas += 1
                if achadas == POR_BUSCA:
                    break
            print(f"{slug}: {achadas} candidatas para '{busca}'")
        (pasta / "lista.json").write_text(json.dumps(lista, indent=2, ensure_ascii=False), encoding="utf-8")
        if not lista:
            print(f"::warning::{slug}: nenhuma candidata encontrada.")


def aplicar(arg: str) -> None:
    ids = usados()
    for slug, foto_id in pares(arg):
        r = API.get(f"/photos/{foto_id}")
        r.raise_for_status()
        f = r.json()
        API.get(f["links"]["download_location"]).raise_for_status()
        DESTINO.mkdir(parents=True, exist_ok=True)
        url = f["urls"]["raw"] + "&w=1600&q=80&fm=jpg&fit=max"
        baixar(url, DESTINO / f"{slug}.jpg")
        ids.add(foto_id)
        shutil.rmtree(CANDIDATAS / slug, ignore_errors=True)
        print(f"{slug}: foto {foto_id} de {f['user']['name']} aplicada.")
    USADOS.write_text(json.dumps(sorted(ids), indent=2, ensure_ascii=False), encoding="utf-8")
    if CANDIDATAS.exists() and not any(CANDIDATAS.iterdir()):
        CANDIDATAS.rmdir()


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("buscar", "aplicar"):
        sys.exit(__doc__)
    {"buscar": buscar, "aplicar": aplicar}[sys.argv[1]](sys.argv[2])
