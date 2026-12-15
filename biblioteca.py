#!/usr/bin/env python3
"""
Margem — sua fila de leitura acadêmica local.

Uso:
    python3 biblioteca.py

Isso cria (se não existir) o banco SQLite `biblioteca.db` ao lado deste
script, sobe um servidor só no seu PC e abre o navegador em
http://127.0.0.1:8765

Sem nenhuma dependência externa: só a biblioteca padrão do Python 3.
Os dados ficam no arquivo biblioteca.db — não precisa importar JSON
para usar no dia a dia. Exportar/importar é só backup opcional. Também fala BibTeX: importa o
references.bib do artigo e exporta a fila de volta pra .bib, pela página ou
com --import-bib / --export-bib, sem importar JSON no dia a dia.

Descoberta de artigos: busca no Semantic Scholar (API gratuita do Allen
Institute for AI) direto da página — por termos ou colando um DOI — e
adiciona o resultado à fila com um clique, sem duplicar o que já existe.
Funciona sem chave; se quiser limites maiores, peça uma chave gratuita
da API e coloque no arquivo `.env` ao lado deste script, numa linha
`SEMANTIC_SCHOLAR_API_KEY=sua_chave` (ou defina a variável de ambiente
de mesmo nome). Nunca cole a chave dentro do código: o `.env` fica fora
do Git pelo .gitignore, o código não. Se o
Semantic Scholar limitar a busca (comum sem chave), ela cai para o
OpenAlex e, em último caso, para o Crossref, com a fonte marcada no
resultado.

Opções:
    python3 biblioteca.py --port 8000
    python3 biblioteca.py --no-browser
    python3 biblioteca.py --db /caminho/para/minha.db
    python3 biblioteca.py --host 0.0.0.0   # acessível na rede local (cuidado)
"""

import argparse
import json
import os
import re
import unicodedata
import sqlite3
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlencode, urlparse

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DB = BASE_DIR / "biblioteca.db"


def _load_dotenv():
    """Lê o .env ao lado do script (CHAVE=valor por linha), sem dependências.

    É onde mora a SEMANTIC_SCHOLAR_API_KEY: fora do código e fora do Git
    (o .gitignore ignora o .env). Variável de ambiente de verdade tem
    prioridade sobre o arquivo.
    """
    env_file = BASE_DIR / ".env"
    try:
        lines = env_file.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip().removeprefix("export ").strip()
        value = value.strip().strip('"').strip("'")
        if key:
            os.environ.setdefault(key, value)


_load_dotenv()

FIELDS = [
    "title", "authors", "year", "type", "theme", "project", "link",
    "status", "progress", "usefulness", "notes", "ideas", "doubts",
]

# Fila inicial de uma biblioteca nova: um tutorial em cards, na ordem de
# leitura. Quem clonar o projeto aprende usando a própria fila — e pode
# excluir os cards conforme for pegando o jeito. (Só entra em banco novo;
# biblioteca.db existente não é alterado.)
SEED = [
    {
        "title": "Tutorial · Como usar a Margem — comece por aqui",
        "authors": "Davi Lemos", "type": "Outro", "theme": "Tutorial",
        "project": "Guia da Margem", "usefulness": 5,
        "notes": "Esta é a sua fila de leitura: cada card é um artigo, livro ou material, na ordem em que você pretende ler. O primeiro da fila é o seu ★ Principal agora.\n\nPara adicionar algo manualmente, use o botão “+ Adicionar material” e preencha título, autores, ano, tema e projeto. Tudo fica salvo no arquivo biblioteca.db, ao lado do script — sem nuvem, sem login, sem importar nada no dia a dia.\n\nLeia os próximos cards deste tutorial na ordem e vá excluindo cada um quando terminar. No fim, a fila é só sua.",
        "ideas": "Fluxo básico: descobrir → adicionar à fila → priorizar → ler e anotar → marcar como lido.",
    },
    {
        "title": "Tutorial · Descobrir artigos no Semantic Scholar",
        "authors": "Davi Lemos", "type": "Outro", "theme": "Tutorial",
        "project": "Guia da Margem", "usefulness": 5,
        "notes": "Na caixa “Descobrir no Semantic Scholar”, no topo da página, busque por termos (em inglês rende mais) ou cole um DOI. Você pode filtrar por ano e já informar tema/projeto para o artigo entrar classificado.\n\nCada resultado mostra citações, citações influentes, resumo e PDF aberto quando existe. Achou algo bom? “+ Adicionar à fila” salva já preenchido, sem duplicar o que já está na biblioteca.\n\nSem chave de API a busca funciona, mas pode ser limitada (erro 429); nesse caso ela cai automaticamente para o OpenAlex/Crossref, com a fonte marcada. Para usar só o Semantic Scholar com limite próprio, peça uma chave gratuita em semanticscholar.org/product/api e coloque no arquivo .env ao lado do script: SEMANTIC_SCHOLAR_API_KEY=sua_chave — nunca cole a chave dentro do código.",
        "doubts": "Relevância na busca não é utilidade para o seu projeto: confira resumo e citações antes de adicionar.",
    },
    {
        "title": "Tutorial · Organizar a fila sem clicar cem vezes",
        "authors": "Davi Lemos", "type": "Outro", "theme": "Tutorial",
        "project": "Guia da Margem", "usefulness": 4,
        "notes": "O artigo da posição 100 precisa virar o principal agora? Clique em “⤒ Principal agora” e ele vai direto para o topo. “⤓ Fim” manda para o fim da fila sem excluir.\n\nTambém dá para arrastar o card pela alça ⠿ ao lado do título, digitar uma posição exata no campo numérico e clicar em “Mover pra posição”, ou usar as setas ↑↓ para ajuste fino de uma posição.\n\nO número em cada card é sempre a posição real na fila — mesmo com busca e filtros ativos.",
    },
    {
        "title": "Tutorial · Ler, anotar e acompanhar o progresso",
        "authors": "Davi Lemos", "type": "Outro", "theme": "Tutorial",
        "project": "Guia da Margem", "usefulness": 4,
        "notes": "“Começar a ler” muda o status para Lendo; “Marcar como lido” fecha o ciclo. Em Editar você registra progresso (%), utilidade (0–5 estrelas), anotações, ideias que ficam e dúvidas abertas — é essa ficha que transforma leitura em material reutilizável.\n\nUse a busca e os filtros de status/tipo para achar qualquer coisa, e o seletor de ordenação (fila, mais recentes, ano, utilidade, título) para enxergar a coleção de outro ângulo, sem perder a ordem manual da fila.\n\nO botão no cabeçalho alterna tema claro/escuro e lembra a sua escolha.",
    },
    {
        "title": "Tutorial · BibTeX: ponte com o seu artigo",
        "authors": "Davi Lemos", "type": "Outro", "theme": "Tutorial",
        "project": "Guia da Margem", "usefulness": 4,
        "notes": "Escrevendo em LaTeX? “Importar .bib” traz as referências do seu references.bib para a fila (pulando as que já existem), e “Exportar BibTeX (.bib)” devolve a biblioteca inteira em formato BibTeX, com DOI quando houver.\n\nNo terminal, sem subir o servidor: python3 biblioteca.py --import-bib references.bib e python3 biblioteca.py --export-bib biblioteca.bib.\n\nAssim a fila de leitura e a bibliografia do artigo nunca saem de sincronia.",
    },
    {
        "title": "Tutorial · Backup, GitHub e segurança da chave",
        "authors": "Davi Lemos", "type": "Outro", "theme": "Tutorial",
        "project": "Guia da Margem", "usefulness": 3,
        "notes": "Seus dados vivem em biblioteca.db. Para backup, copie esse arquivo ou use “Exportar backup (JSON)”.\n\nPara publicar o código no GitHub, suba biblioteca.py, README.md, .gitignore e .env.example. O .gitignore já deixa de fora o biblioteca.db (sua biblioteca pessoal) e o .env (sua chave da API) — quem clonar roda python3 biblioteca.py e ganha a própria biblioteca, com este tutorial na fila.\n\nRegra de ouro: chave de API nunca vai dentro do código nem para o GitHub. Ela mora só no .env local ou na variável de ambiente.",
        "ideas": "Terminou o tutorial? Exclua estes cards e monte sua fila de verdade. Boa leitura!",
    },
]


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, db_path):
        self.db_path = str(db_path)
        self.lock = threading.Lock()
        self._init_db()

    def _connect(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self):
        with self.lock, self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS materials (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    authors TEXT DEFAULT '',
                    year INTEGER,
                    type TEXT DEFAULT 'Artigo',
                    theme TEXT DEFAULT '',
                    project TEXT DEFAULT '',
                    link TEXT DEFAULT '',
                    status TEXT DEFAULT 'fila',
                    progress INTEGER DEFAULT 0,
                    usefulness INTEGER DEFAULT 0,
                    notes TEXT DEFAULT '',
                    ideas TEXT DEFAULT '',
                    doubts TEXT DEFAULT '',
                    position INTEGER DEFAULT 0,
                    created_at TEXT,
                    updated_at TEXT
                )
                """
            )
            count = conn.execute("SELECT COUNT(*) FROM materials").fetchone()[0]
            if count == 0:
                for i, item in enumerate(SEED, start=1):
                    self._insert(conn, item, position=i)

    def _clean(self, data):
        clean = {}
        for field in FIELDS:
            value = data.get(field, "")
            if field in ("year", "progress", "usefulness"):
                try:
                    value = int(value) if str(value).strip() != "" else None
                except (TypeError, ValueError):
                    value = None
                if field == "progress" and value is not None:
                    value = max(0, min(100, value))
                if field == "usefulness" and value is not None:
                    value = max(0, min(5, value))
            else:
                value = str(value or "").strip()
            clean[field] = value
        if clean["status"] not in ("fila", "lendo", "lido"):
            clean["status"] = "fila"
        if not clean["type"]:
            clean["type"] = "Artigo"
        return clean

    def _insert(self, conn, data, position=None):
        clean = self._clean(data)
        if not clean["title"]:
            raise ValueError("O título é obrigatório.")
        if position is None:
            row = conn.execute(
                "SELECT COALESCE(MAX(position), 0) + 1 FROM materials"
            ).fetchone()
            position = row[0]
        ts = now_iso()
        cur = conn.execute(
            """
            INSERT INTO materials
                (title, authors, year, type, theme, project, link, status,
                 progress, usefulness, notes, ideas, doubts, position,
                 created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                clean["title"], clean["authors"], clean["year"], clean["type"],
                clean["theme"], clean["project"], clean["link"], clean["status"],
                clean["progress"] or 0, clean["usefulness"] or 0,
                clean["notes"], clean["ideas"], clean["doubts"],
                position, ts, ts,
            ),
        )
        return cur.lastrowid

    def list_all(self):
        with self.lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM materials ORDER BY position ASC, id ASC"
            ).fetchall()
            return [dict(r) for r in rows]

    def create(self, data):
        with self.lock, self._connect() as conn:
            new_id = self._insert(conn, data)
            row = conn.execute(
                "SELECT * FROM materials WHERE id = ?", (new_id,)
            ).fetchone()
            return dict(row)

    def update(self, material_id, data):
        clean = self._clean(data)
        if not clean["title"]:
            raise ValueError("O título é obrigatório.")
        with self.lock, self._connect() as conn:
            conn.execute(
                """
                UPDATE materials SET
                    title=?, authors=?, year=?, type=?, theme=?, project=?,
                    link=?, status=?, progress=?, usefulness=?, notes=?,
                    ideas=?, doubts=?, updated_at=?
                WHERE id=?
                """,
                (
                    clean["title"], clean["authors"], clean["year"],
                    clean["type"], clean["theme"], clean["project"],
                    clean["link"], clean["status"], clean["progress"] or 0,
                    clean["usefulness"] or 0, clean["notes"], clean["ideas"],
                    clean["doubts"], now_iso(), material_id,
                ),
            )
            row = conn.execute(
                "SELECT * FROM materials WHERE id = ?", (material_id,)
            ).fetchone()
            return dict(row) if row else None

    def delete(self, material_id):
        with self.lock, self._connect() as conn:
            conn.execute("DELETE FROM materials WHERE id = ?", (material_id,))

    def _save_order(self, items):
        """Grava a ordem da fila renumerando as posições de 1 até N."""
        with self.lock, self._connect() as conn:
            for position, item in enumerate(items, start=1):
                conn.execute(
                    "UPDATE materials SET position=? WHERE id=?",
                    (position, item["id"]),
                )

    def move(self, material_id, direction):
        items = self.list_all()
        idx = next((i for i, m in enumerate(items) if m["id"] == material_id), None)
        if idx is None:
            return
        other = idx + (1 if direction > 0 else -1)
        if other < 0 or other >= len(items):
            return
        items[idx], items[other] = items[other], items[idx]
        self._save_order(items)

    def reorder(self, material_id, position=None, to=None, before_id=None):
        """Move um material na fila sem precisar clicar seta por seta.

        Aceita: to="top" (principal agora) ou "bottom" (fim da fila),
        position=N (posição exata, 1 = primeiro) ou before_id=X
        (colocar logo antes de outro material — usado no arrastar e soltar).
        """
        items = self.list_all()
        idx = next((i for i, m in enumerate(items) if m["id"] == material_id), None)
        if idx is None:
            return
        item = items.pop(idx)
        if to == "top":
            items.insert(0, item)
        elif to == "bottom":
            items.append(item)
        elif before_id is not None:
            target = next(
                (i for i, m in enumerate(items) if m["id"] == int(before_id)),
                len(items),
            )
            items.insert(target, item)
        elif position is not None:
            target = max(0, min(len(items), int(position) - 1))
            items.insert(target, item)
        else:
            items.insert(idx, item)
            return
        self._save_order(items)

    def import_bibtex(self, text):
        existing = {_norm(m["title"]) for m in self.list_all()}
        created = skipped = 0
        with self.lock, self._connect() as conn:
            for item in parse_bibtex(text):
                if _norm(item["title"]) in existing:
                    skipped += 1
                    continue
                self._insert(conn, item)
                existing.add(_norm(item["title"]))
                created += 1
        return {"imported": created, "skipped": skipped}

    def import_items(self, items):
        created = 0
        with self.lock, self._connect() as conn:
            for item in items:
                if isinstance(item, dict) and str(item.get("title", "")).strip():
                    self._insert(conn, item)
                    created += 1
        return created

    def add_semantic_scholar(self, paper, theme="", project=""):
        """Adiciona um resultado do Semantic Scholar à fila, sem duplicar.

        Duplicata = mesmo DOI (extraído do link) ou mesmo título normalizado.
        Retorna (material, criado): se já existia, devolve o existente.
        """
        material = paper_to_material(paper, theme=theme, project=project)
        doi = str(paper.get("doi") or "").strip().lower()
        for existing in self.list_all():
            existing_doi_match = re.search(
                r"10\.\d{4,9}/[^\s}]+", str(existing.get("link") or "")
            )
            existing_doi = (
                existing_doi_match.group(0).rstrip(".").lower()
                if existing_doi_match else ""
            )
            if (doi and doi == existing_doi) or (
                _norm(existing["title"]) == _norm(material["title"])
            ):
                return existing, False
        return self.create(material), True



# ---------- BibTeX: ponte com o references.bib do artigo ----------
BIB_TYPE_OUT = {"Artigo": "article", "Livro": "book", "Capítulo": "incollection",
                "Tese": "phdthesis", "Apostila": "misc", "Outro": "misc"}
BIB_TYPE_IN = {"article": "Artigo", "book": "Livro", "incollection": "Capítulo",
               "inproceedings": "Artigo", "phdthesis": "Tese", "mastersthesis": "Tese",
               "techreport": "Outro", "misc": "Outro", "unpublished": "Outro"}

def _norm(text):
    text = unicodedata.normalize("NFKD", str(text or ""))
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()

def _bib_key(item, used):
    authors = str(item.get("authors") or "").strip()
    surname = ""
    if authors:
        first = re.split(r"\s+(?:and|&)\s+|;", authors)[0].strip()
        surname = first.split(",")[0].split()[-1] if first else ""
    words = [w for w in _norm(item.get("title")).split() if len(w) > 3]
    base = _norm(surname).replace(" ", "") or (words[0] if words else "ref")
    year = str(item.get("year") or "")
    key = f"{base}{year}" + (words[0] if surname and words else "")
    key, n = key or "ref", 2
    while key in used:
        key = f"{key}{n}"; n += 1
    used.add(key)
    return key

def _bib_escape(value):
    return str(value).replace("\\", "").replace("&", r"\&").replace("%", r"\%").replace("#", r"\#")

def to_bibtex(items):
    used, out = set(), []
    for item in items:
        if not str(item.get("title") or "").strip():
            continue
        fields = [("title", item["title"])]
        if item.get("authors"):
            fields.append(("author", re.sub(r"\s*&\s*", " and ", str(item["authors"]))))
        if item.get("year"):
            fields.append(("year", item["year"]))
        link = str(item.get("link") or "").strip()
        doi = re.search(r"10\.\d{4,9}/[^\s}]+", link)
        if doi:
            fields.append(("doi", doi.group(0).rstrip(".")))
        elif link:
            fields.append(("url", link))
        if item.get("theme"):
            fields.append(("keywords", item["theme"]))
        if item.get("notes"):
            fields.append(("note", item["notes"]))
        body = ",\n".join(f"  {k} = {{{_bib_escape(v)}}}" for k, v in fields)
        out.append(f"@{BIB_TYPE_OUT.get(item.get('type'), 'misc')}{{{_bib_key(item, used)},\n{body}\n}}")
    return "\n\n".join(out) + ("\n" if out else "")

def _bib_value(raw):
    raw = raw.strip().rstrip(",").strip()
    if raw.startswith("{") and raw.endswith("}"):
        raw = raw[1:-1]
    elif raw.startswith('"') and raw.endswith('"'):
        raw = raw[1:-1]
    raw = raw.replace("{", "").replace("}", "")
    raw = re.sub(r"\\([&%#_])", r"\1", raw)
    return re.sub(r"\s+", " ", raw).strip()

def parse_bibtex(text):
    items = []
    for m in re.finditer(r"@(\w+)\s*\{\s*([^,\s]+)\s*,", text):
        start, depth, i = m.end(), 1, m.end()
        while i < len(text) and depth:
            depth += {"{": 1, "}": -1}.get(text[i], 0)
            i += 1
        body = text[start:i - 1]
        fields = {}
        for fm in re.finditer(r"(\w+)\s*=\s*(\{(?:[^{}]|\{[^{}]*\})*\}|\"[^\"]*\"|[^,\n]+)", body):
            fields[fm.group(1).lower()] = _bib_value(fm.group(2))
        if not fields.get("title"):
            continue
        link = fields.get("url", "")
        if fields.get("doi"):
            link = "https://doi.org/" + fields["doi"]
        items.append({
            "title": fields["title"],
            "authors": fields.get("author", "").replace(" and ", " & "),
            "year": fields.get("year", ""),
            "type": BIB_TYPE_IN.get(m.group(1).lower(), "Artigo"),
            "theme": fields.get("keywords", ""),
            "link": link,
            "notes": fields.get("note", "") or fields.get("abstract", "")[:500],
        })
    return items


# ---------- Semantic Scholar: descoberta de artigos ----------
# API gratuita do Allen Institute for AI (https://www.semanticscholar.org/product/api).
# Sem chave funciona, com limite compartilhado; com SEMANTIC_SCHOLAR_API_KEY
# definida (arquivo .env ao lado do script ou variável de ambiente), usa a
# chave. Ela nunca fica salva no banco nem no código.
S2_API = "https://api.semanticscholar.org/graph/v1"
S2_FIELDS = (
    "title,abstract,authors,year,venue,externalIds,url,openAccessPdf,"
    "citationCount,influentialCitationCount,publicationTypes,tldr,fieldsOfStudy"
)

class SemanticScholarKeyError(RuntimeError):
    """A chave configurada foi recusada — erro para mostrar, sem fallback."""


def s2_key_configured():
    """True se há chave no .env/ambiente (sem expor o valor)."""
    return bool(os.environ.get("SEMANTIC_SCHOLAR_API_KEY", "").strip())


def _s2_get(path, params):
    url = f"{S2_API}{path}?{urlencode(params)}"
    headers = {
        "Accept": "application/json",
        "User-Agent": "margem-leitura/1.0",
    }
    api_key = os.environ.get("SEMANTIC_SCHOLAR_API_KEY", "").strip()
    if api_key:
        headers["x-api-key"] = api_key
    # Sem chave, o limite é compartilhado entre todo mundo e o 429 aparece
    # fácil; tenta de novo com espera curta antes de desistir.
    for attempt in range(3):
        request = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code == 429 and attempt < 2:
                time.sleep(1.5 * (attempt + 1))
                continue
            if exc.code == 429:
                raise RuntimeError(
                    "O Semantic Scholar limitou as buscas por agora (429). "
                    "Espere um pouco e tente de novo, ou coloque uma chave "
                    "gratuita da API no arquivo .env ao lado do script: "
                    "SEMANTIC_SCHOLAR_API_KEY=sua_chave"
                ) from exc
            if exc.code in (401, 403) and api_key:
                raise SemanticScholarKeyError(
                    "O Semantic Scholar recusou a chave da API "
                    f"(erro {exc.code}). Confira se a chave no arquivo .env "
                    "está completa e sem espaços, ou peça uma nova em "
                    "semanticscholar.org/product/api."
                ) from exc
            if exc.code == 404:
                raise RuntimeError("Não encontrado no Semantic Scholar.") from exc
            raise RuntimeError(
                f"O Semantic Scholar respondeu com erro {exc.code}. Tente de novo."
            ) from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise RuntimeError(
                "Não consegui falar com o Semantic Scholar. "
                "Confira a conexão com a internet e tente de novo."
            ) from exc

def _s2_paper(raw):
    external = raw.get("externalIds") or {}
    pdf = raw.get("openAccessPdf") or {}
    tldr = raw.get("tldr") or {}
    return {
        "paperId": raw.get("paperId", ""),
        "title": raw.get("title") or "",
        "authors": ", ".join(
            a.get("name", "") for a in (raw.get("authors") or []) if a.get("name")
        ),
        "year": raw.get("year"),
        "venue": raw.get("venue") or "",
        "abstract": raw.get("abstract") or "",
        "tldr": tldr.get("text") or "",
        "doi": external.get("DOI") or "",
        "url": raw.get("url") or "",
        "pdf": pdf.get("url") or "",
        "citationCount": raw.get("citationCount") or 0,
        "influentialCitationCount": raw.get("influentialCitationCount") or 0,
        "fieldsOfStudy": raw.get("fieldsOfStudy") or [],
        "publicationTypes": raw.get("publicationTypes") or [],
        "source": "Semantic Scholar",
    }

# Reserva: se o Semantic Scholar limitar (429 sem chave é comum), a busca
# cai para o OpenAlex, outra base acadêmica aberta e gratuita, e o
# resultado vem marcado com a fonte. Com chave do Semantic Scholar, a
# reserva quase nunca entra.
def _openalex_paper(raw):
    authors = ", ".join(
        (a.get("author") or {}).get("display_name", "")
        for a in (raw.get("authorships") or [])
        if (a.get("author") or {}).get("display_name")
    )
    abstract = ""
    inverted = raw.get("abstract_inverted_index") or {}
    if inverted:
        words = sorted(
            (pos, word) for word, positions in inverted.items() for pos in positions
        )
        abstract = " ".join(word for _, word in words)
    doi = re.sub(r"^https?://doi\.org/", "", raw.get("doi") or "")
    location = raw.get("primary_location") or {}
    venue = ((location.get("source") or {}).get("display_name")) or ""
    pdf = ((raw.get("open_access") or {}).get("oa_url")) or ""
    topics = [t.get("display_name", "") for t in (raw.get("topics") or [])]
    type_map = {"article": "JournalArticle", "book": "Book",
                "book-chapter": "BookSection", "proceedings-article": "Conference"}
    return {
        "paperId": raw.get("id", ""),
        "title": raw.get("display_name") or raw.get("title") or "",
        "authors": authors,
        "year": raw.get("publication_year"),
        "venue": venue,
        "abstract": abstract,
        "tldr": "",
        "doi": doi,
        "url": raw.get("id") or "",
        "pdf": pdf,
        "citationCount": raw.get("cited_by_count") or 0,
        "influentialCitationCount": 0,
        "fieldsOfStudy": [t for t in topics if t][:3],
        "publicationTypes": [type_map.get(raw.get("type"), "JournalArticle")],
        "source": "OpenAlex",
    }

def _search_openalex(query, limit, year_from=None, year_to=None):
    select = ("id,display_name,title,authorships,publication_year,primary_location,"
              "abstract_inverted_index,doi,open_access,cited_by_count,topics,type")
    doi_match = re.search(r"10\.\d{4,9}/[^\s]+", query)
    if doi_match and len(query.split()) == 1:
        doi = doi_match.group(0).rstrip(".")
        url = f"https://api.openalex.org/works/doi:{doi}?{urlencode({'select': select})}"
        request = urllib.request.Request(
            url, headers={"Accept": "application/json",
                          "User-Agent": "margem-leitura/1.0"})
        with urllib.request.urlopen(request, timeout=20) as response:
            return [_openalex_paper(json.loads(response.read().decode("utf-8")))]
    params = {"search": query, "per-page": limit, "select": select}
    filters = []
    if year_from:
        filters.append(f"from_publication_date:{int(year_from)}-01-01")
    if year_to:
        filters.append(f"to_publication_date:{int(year_to)}-12-31")
    if filters:
        params["filter"] = ",".join(filters)
    url = f"https://api.openalex.org/works?{urlencode(params)}"
    request = urllib.request.Request(
        url, headers={"Accept": "application/json",
                      "User-Agent": "margem-leitura/1.0"})
    with urllib.request.urlopen(request, timeout=20) as response:
        data = json.loads(response.read().decode("utf-8"))
    return [_openalex_paper(raw) for raw in (data.get("results") or [])]

def _crossref_paper(raw):
    authors = ", ".join(
        " ".join(p for p in [a.get("given", ""), a.get("family", "")] if p)
        for a in (raw.get("author") or [])
    )
    year = None
    for key in ("published", "published-print", "published-online", "issued"):
        parts = ((raw.get(key) or {}).get("date-parts") or [[]])[0]
        if parts:
            year = parts[0]
            break
    abstract = re.sub(r"<[^>]+>", " ", raw.get("abstract") or "")
    abstract = re.sub(r"\s+", " ", abstract).strip()
    type_map = {"journal-article": "JournalArticle", "book": "Book",
                "book-chapter": "BookSection", "proceedings-article": "Conference"}
    doi = raw.get("DOI") or ""
    return {
        "paperId": doi,
        "title": (raw.get("title") or [""])[0],
        "authors": authors,
        "year": year,
        "venue": (raw.get("container-title") or [""])[0],
        "abstract": abstract,
        "tldr": "",
        "doi": doi,
        "url": raw.get("URL") or (f"https://doi.org/{doi}" if doi else ""),
        "pdf": "",
        "citationCount": raw.get("is-referenced-by-count") or 0,
        "influentialCitationCount": 0,
        "fieldsOfStudy": [],
        "publicationTypes": [type_map.get(raw.get("type"), "JournalArticle")],
        "source": "Crossref",
    }

def _search_crossref(query, limit, year_from=None, year_to=None):
    select = ("DOI,title,author,published,published-print,published-online,"
              "container-title,is-referenced-by-count,abstract,type,URL")
    headers = {"Accept": "application/json",
               "User-Agent": "margem-leitura/1.0"}
    doi_match = re.search(r"10\.\d{4,9}/[^\s]+", query)
    if doi_match and len(query.split()) == 1:
        doi = doi_match.group(0).rstrip(".")
        url = f"https://api.crossref.org/works/{doi}?{urlencode({'select': select})}"
        request = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(request, timeout=20) as response:
            data = json.loads(response.read().decode("utf-8"))
        return [_crossref_paper(data.get("message") or {})]
    params = {"query.bibliographic": query, "rows": limit, "select": select}
    filters = []
    if year_from:
        filters.append(f"from-pub-date:{int(year_from)}-01-01")
    if year_to:
        filters.append(f"until-pub-date:{int(year_to)}-12-31")
    if filters:
        params["filter"] = ",".join(filters)
    url = f"https://api.crossref.org/works?{urlencode(params)}"
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=20) as response:
        data = json.loads(response.read().decode("utf-8"))
    items = (data.get("message") or {}).get("items") or []
    return [_crossref_paper(raw) for raw in items if (raw.get("title") or [""])[0]]

def search_semantic_scholar(query, limit=10, year_from=None, year_to=None):
    """Busca por termos ou, se a consulta for um DOI, traz o artigo direto."""
    query = str(query or "").strip()
    if not query:
        raise ValueError("Digite um termo de busca ou um DOI.")
    limit = max(1, min(50, int(limit or 10)))
    try:
        doi_match = re.search(r"10\.\d{4,9}/[^\s]+", query)
        if doi_match and len(query.split()) == 1:
            doi = doi_match.group(0).rstrip(".")
            raw = _s2_get(f"/paper/DOI:{doi}", {"fields": S2_FIELDS})
            return [_s2_paper(raw)]
        params = {"query": query, "limit": limit, "fields": S2_FIELDS}
        if year_from or year_to:
            params["year"] = f"{year_from or ''}-{year_to or ''}"
        data = _s2_get("/paper/search", params)
        return [_s2_paper(raw) for raw in (data.get("data") or [])]
    except SemanticScholarKeyError:
        raise  # chave recusada: avisar em vez de mascarar com o fallback
    except RuntimeError as s2_error:
        for fallback in (_search_openalex, _search_crossref):
            try:
                return fallback(query, limit, year_from, year_to)
            except Exception:
                continue
        raise s2_error

def paper_to_material(paper, theme="", project=""):
    types = paper.get("publicationTypes") or []
    if "Book" in types:
        material_type = "Livro"
    elif "BookSection" in types:
        material_type = "Capítulo"
    else:
        material_type = "Artigo"
    summary = str(paper.get("tldr") or paper.get("abstract") or "").strip()
    if len(summary) > 1000:
        summary = summary[:1000].rstrip() + "…"
    notes = [summary] if summary else []
    meta = []
    if paper.get("venue"):
        meta.append(str(paper["venue"]))
    citations = f"{paper.get('source') or 'Semantic Scholar'}: " \
                f"{paper.get('citationCount') or 0} citações"
    if paper.get("influentialCitationCount"):
        citations += f" ({paper['influentialCitationCount']} influentes)"
    meta.append(citations)
    notes.append(" · ".join(meta))
    if paper.get("pdf"):
        notes.append(f"PDF aberto: {paper['pdf']}")
    doi = str(paper.get("doi") or "").strip()
    return {
        "title": paper.get("title") or "",
        "authors": paper.get("authors") or "",
        "year": paper.get("year"),
        "type": material_type,
        "theme": theme or ", ".join((paper.get("fieldsOfStudy") or [])[:3]),
        "project": project or "",
        "link": f"https://doi.org/{doi}" if doi else (paper.get("url") or ""),
        "status": "fila",
        "notes": "\n".join(notes),
    }


HTML = r"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Margem</title>
<link rel="icon" type="image/png" href="/logo.png">
<script>
  // Aplica o tema salvo (ou o do sistema) antes de desenhar, sem piscar.
  (function () {
    var saved = null;
    try { saved = localStorage.getItem("biblioteca-theme"); } catch (e) {}
    var dark = saved ? saved === "dark"
      : window.matchMedia("(prefers-color-scheme: dark)").matches;
    document.documentElement.dataset.theme = dark ? "dark" : "light";
  })();
</script>
<style>
  :root, :root[data-theme="light"] {
    color-scheme: light;
    --bg:#f7f7f5; --card:#fff; --ink:#1c1c1a; --muted:#6b6b66; --line:#e3e3de;
    --accent:#166534; --accent-ink:#fff; --header-bg:#14532d; --header-ink:#fff;
    --badge-bg:#dcfce7; --badge-ink:#14532d;
    --badge-lendo-bg:#dbeafe; --badge-lendo-ink:#1e3a8a;
    --badge-lido-bg:#e5e7eb; --badge-lido-ink:#374151;
    --link:#1d4ed8; --drag-line:#166534;
  }
  :root[data-theme="dark"] {
    color-scheme: dark;
    --bg:#131512; --card:#1e201d; --ink:#eceee9; --muted:#a3a89e; --line:#343832;
    --accent:#025c36; --accent-ink:#fff; --header-bg:#025c36; --header-ink:#fff;
    --badge-bg:#173d26; --badge-ink:#86efac;
    --badge-lendo-bg:#1e3350; --badge-lendo-ink:#93c5fd;
    --badge-lido-bg:#2c2f2c; --badge-lido-ink:#c4c9c0;
    --link:#7dd3fc; --drag-line:#025c36;
  }
  * { box-sizing:border-box; }
  body { margin:0; font-family:system-ui,-apple-system,"Segoe UI",sans-serif; background:var(--bg); color:var(--ink); }
  a { color:var(--link); }
  header { background:var(--header-bg); color:var(--header-ink); padding:28px 20px; }
  .header-inner { max-width:980px; margin:0 auto; display:flex; align-items:flex-start; justify-content:space-between; gap:16px; }
  header h1 { margin:0 0 6px; font-size:28px; }
  .wordmark { height:54px; max-width:min(420px,70vw); display:block; }
  header p { margin:0; opacity:.85; }
  #btnTheme { flex:none; background:transparent; color:var(--header-ink); border:1px solid currentColor; border-radius:999px; padding:8px 14px; font:inherit; cursor:pointer; }
  .header-actions { flex:none; display:flex; align-items:center; gap:10px; }
  .github-link { display:inline-flex; align-items:center; justify-content:center; width:38px; height:38px; border:1px solid currentColor; border-radius:999px; color:var(--header-ink); text-decoration:none; }
  .github-link:hover { opacity:.8; }
  .github-link svg { width:20px; height:20px; fill:currentColor; }
  main { max-width:980px; margin:0 auto; padding:20px; }
  .toolbar { display:flex; flex-wrap:wrap; gap:10px; margin-bottom:16px; }
  .toolbar input, .toolbar select, button { font:inherit; padding:10px 12px; border:1px solid var(--line); border-radius:10px; background:var(--card); color:var(--ink); }
  .toolbar input[type=search] { flex:1 1 220px; }
  button { cursor:pointer; }
  button:disabled { opacity:.55; cursor:default; }
  button.primary { background:var(--accent); color:var(--accent-ink); border-color:var(--accent); font-weight:600; }
  button.ghost { background:transparent; }
  .card { background:var(--card); border:1px solid var(--line); border-radius:14px; padding:16px; margin-bottom:12px; }
  .card.dragging { opacity:.45; }
  .card.drop-before { box-shadow:0 -3px 0 0 var(--drag-line); }
  .card h2 { margin:0 0 6px; font-size:18px; line-height:1.35; }
  .drag-handle { cursor:grab; color:var(--muted); font-size:16px; margin-right:8px; user-select:none; }
  .drag-handle:active { cursor:grabbing; }
  .pos-input { width:64px; font:inherit; padding:7px 8px; border:1px solid var(--line); border-radius:10px; background:var(--card); color:var(--ink); }
  .meta { color:var(--muted); font-size:14px; margin-bottom:8px; }
  .authors { display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden; }
  .authors.expanded { display:block; -webkit-line-clamp:unset; }
  .authors-toggle { display:none; margin-top:4px; padding:2px 10px; border:1px solid var(--line); border-radius:999px; background:var(--badge-bg); color:var(--badge-ink); font:inherit; font-size:12px; font-weight:600; cursor:pointer; }
  .authors-toggle.visible { display:inline-block; }
  .badges { margin-bottom:8px; }
  .badge { display:inline-block; padding:2px 8px; border-radius:999px; background:var(--badge-bg); color:var(--badge-ink); font-size:12px; font-weight:600; margin-right:6px; }
  .badge.lendo { background:var(--badge-lendo-bg); color:var(--badge-lendo-ink); }
  .badge.lido { background:var(--badge-lido-bg); color:var(--badge-lido-ink); }
  .notes { white-space:pre-wrap; margin:8px 0; }
  .actions { display:flex; flex-wrap:wrap; gap:8px; margin-top:12px; }
  .actions button { padding:7px 10px; font-size:14px; }
  form { background:var(--card); border:1px solid var(--line); border-radius:14px; padding:16px; margin-bottom:16px; }
  form .grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(210px,1fr)); gap:10px; }
  label { display:block; font-size:13px; color:var(--muted); margin-bottom:4px; }
  form input, form select, form textarea { width:100%; font:inherit; padding:9px 10px; border:1px solid var(--line); border-radius:9px; background:var(--card); color:var(--ink); }
  form textarea { min-height:72px; resize:vertical; }
  .wide { grid-column:1 / -1; }
  .s2box { background:var(--card); border:1px solid var(--line); border-radius:14px; padding:16px; margin-bottom:16px; }
  .s2box h2 { margin:0 0 4px; font-size:18px; }
  .s2box .hint { color:var(--muted); font-size:13px; margin:0 0 12px; }
  .s2row { display:flex; flex-wrap:wrap; gap:10px; }
  .s2row input { font:inherit; padding:10px 12px; border:1px solid var(--line); border-radius:10px; background:var(--card); color:var(--ink); }
  .s2row input[type=search] { flex:1 1 260px; }
  .s2row input[type=number] { width:110px; }
  .s2msg { color:var(--muted); font-size:14px; margin:12px 0 0; }
  .hidden { display:none; }
  .empty { text-align:center; color:var(--muted); padding:36px 10px; }
  footer { color:var(--muted); font-size:13px; text-align:center; padding:10px 20px 28px; }
</style>
</head>
<body>
<header>
  <div class="header-inner">
    <div>
      <h1><img class="wordmark" src="/wordmark.png" alt="Margem" onerror="this.outerHTML='Margem'"></h1>
      <p>Sua fila de leitura acadêmica local.</p>
    </div>
    <div class="header-actions">
      <a class="github-link" href="https://github.com/davilemoss/margem-leitura" target="_blank" rel="noopener" title="Repositório no GitHub" aria-label="Repositório da Margem no GitHub"><svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27s1.36.09 2 .27c1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.01 8.01 0 0 0 16 8c0-4.42-3.58-8-8-8Z"/></svg></a>
      <button id="btnTheme" title="Alternar tema claro/escuro">☾ Escuro</button>
    </div>
  </div>
</header>
<main>
  <section class="s2box">
    <h2>Descobrir no Semantic Scholar <span class="badge lido" id="s2keystatus">verificando chave…</span></h2>
    <p class="hint">Busque por termos (em inglês rende mais) ou cole um DOI. Achou algo bom? Um clique e entra na fila, sem duplicar.</p>
    <div class="s2row">
      <input type="search" id="s2q" placeholder="Ex.: eddy covariance u-star threshold cerrado">
      <input type="number" id="s2from" placeholder="Ano de" min="1500" max="2100">
      <input type="number" id="s2to" placeholder="Ano até" min="1500" max="2100">
      <input type="text" id="s2theme" placeholder="Tema (opcional)">
      <input type="text" id="s2project" placeholder="Projeto (opcional)">
      <button class="primary" id="btnS2">Buscar</button>
    </div>
    <p class="s2msg hidden" id="s2msg"></p>
    <div id="s2results" style="margin-top:12px"></div>
  </section>

  <div class="toolbar">
    <input type="search" id="q" placeholder="Buscar por título, autor, tema, projeto...">
    <select id="fStatus">
      <option value="">Todos os status</option>
      <option value="fila">Na fila</option>
      <option value="lendo">Lendo</option>
      <option value="lido">Lido</option>
    </select>
    <select id="fType">
      <option value="">Todos os tipos</option>
      <option>Artigo</option><option>Livro</option><option>Capítulo</option>
      <option>Tese</option><option>Apostila</option><option>Outro</option>
    </select>
    <select id="fSort" title="Como ordenar a lista (a fila manual continua salva)">
      <option value="fila">Ordem da fila</option>
      <option value="recentes">Mais recentes primeiro</option>
      <option value="ano">Ano (mais novo)</option>
      <option value="utilidade">Utilidade</option>
      <option value="titulo">Título (A–Z)</option>
    </select>
    <button class="primary" id="btnNew">+ Adicionar material</button>
  </div>

  <form id="form" class="hidden">
    <h2 id="formTitle" style="margin-top:0">Novo material</h2>
    <input type="hidden" id="f_id">
    <div class="grid">
      <div class="wide"><label>Título *</label><input id="f_title" required></div>
      <div><label>Autores</label><input id="f_authors"></div>
      <div><label>Ano</label><input id="f_year" type="number" min="1500" max="2100"></div>
      <div><label>Tipo</label>
        <select id="f_type"><option>Artigo</option><option>Livro</option><option>Capítulo</option><option>Tese</option><option>Apostila</option><option>Outro</option></select>
      </div>
      <div><label>Tema</label><input id="f_theme"></div>
      <div><label>Projeto / disciplina</label><input id="f_project"></div>
      <div><label>Link / DOI</label><input id="f_link" placeholder="https://..."></div>
      <div><label>Status</label>
        <select id="f_status"><option value="fila">Na fila</option><option value="lendo">Lendo</option><option value="lido">Lido</option></select>
      </div>
      <div><label>Progresso (%)</label><input id="f_progress" type="number" min="0" max="100"></div>
      <div><label>Utilidade (0–5)</label><input id="f_usefulness" type="number" min="0" max="5"></div>
      <div class="wide"><label>Anotações</label><textarea id="f_notes"></textarea></div>
      <div class="wide"><label>Ideias que ficam</label><textarea id="f_ideas"></textarea></div>
      <div class="wide"><label>Dúvidas abertas</label><textarea id="f_doubts"></textarea></div>
    </div>
    <div class="actions">
      <button type="submit" class="primary">Salvar</button>
      <button type="button" id="btnCancel">Cancelar</button>
    </div>
  </form>

  <div id="list"></div>
  <div class="toolbar" style="margin-top:18px">
    <button id="btnExport">Exportar backup (JSON)</button>
    <button id="btnExportBib">Exportar BibTeX (.bib)</button>
    <label style="align-self:center">Importar .bib <input type="file" id="fileImportBib" accept=".bib,text/plain"></label>
    <label style="align-self:center">Importar backup <input type="file" id="fileImport" accept="application/json"></label>
  </div>
</main>
<footer>Arraste pelo ⠿ para reordenar, ou use “Principal agora”. Dados em biblioteca.db (SQLite), ao lado do script. Ctrl+C no terminal para parar.</footer>

<script>
let items = [];
const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const statusLabel = {fila:"Na fila", lendo:"Lendo", lido:"Lido"};

async function load() {
  const r = await fetch("/api/materials");
  items = await r.json();
  render();
}
function render() {
  const q = $("q").value.toLowerCase();
  const st = $("fStatus").value, tp = $("fType").value;
  const queuePos = new Map(items.map((m, i) => [m.id, i + 1]));
  let shown = items.filter(m =>
    (!st || m.status === st) && (!tp || m.type === tp) &&
    (!q || [m.title,m.authors,m.theme,m.project,m.notes].join(" ").toLowerCase().includes(q))
  );
  const sort = $("fSort").value;
  if (sort === "recentes") shown = [...shown].sort((a, b) => b.id - a.id);
  else if (sort === "ano") shown = [...shown].sort((a, b) => (b.year || 0) - (a.year || 0));
  else if (sort === "utilidade") shown = [...shown].sort((a, b) => (b.usefulness || 0) - (a.usefulness || 0));
  else if (sort === "titulo") shown = [...shown].sort((a, b) => a.title.localeCompare(b.title, "pt-BR"));
  $("list").innerHTML = shown.length ? shown.map(m => `
    <article class="card" data-id="${m.id}" ondragover="dragOver(event)" ondragleave="this.classList.remove('drop-before')" ondrop="dropOn(event, ${m.id})">
      <h2><span class="drag-handle" draggable="true" title="Arrastar para reordenar na fila" ondragstart="dragStart(event, ${m.id})" ondragend="dragEnd(event)">⠿</span>${queuePos.get(m.id)}. ${esc(m.title)}</h2>
      <div class="badges">
        <span class="badge ${esc(m.status)}">${esc(statusLabel[m.status] || m.status)}</span>
        <span class="badge">${esc(m.type)}</span>
        ${m.theme ? `<span class="badge">${esc(m.theme)}</span>` : ""}
        ${queuePos.get(m.id) === 1 ? `<span class="badge">★ Principal agora</span>` : ""}
      </div>
      <div class="meta">${m.authors ? `<span class="authors">${esc(m.authors)}</span><button type="button" class="authors-toggle" onclick="toggleAuthors(this)">ler mais</button>` : ""}${[m.year, m.project].filter(Boolean).length ? `<div>${esc([m.year, m.project].filter(Boolean).join(" · "))}</div>` : ""}</div>
      ${m.progress ? `<div class="meta">Progresso: ${esc(m.progress)}%</div>` : ""}
      ${m.usefulness ? `<div class="meta">Utilidade: ${"★".repeat(m.usefulness)}${"☆".repeat(5 - m.usefulness)}</div>` : ""}
      ${m.notes ? `<p class="notes">${esc(m.notes)}</p>` : ""}
      ${m.ideas ? `<p class="notes"><strong>Ideias:</strong> ${esc(m.ideas)}</p>` : ""}
      ${m.doubts ? `<p class="notes"><strong>Dúvidas:</strong> ${esc(m.doubts)}</p>` : ""}
      ${m.link ? `<p><a href="${esc(m.link)}" target="_blank" rel="noopener">${esc(m.link)}</a></p>` : ""}
      <div class="actions">
        ${m.status === "fila" ? `<button onclick="setStatus(${m.id},'lendo')">Começar a ler</button>` : ""}
        ${m.status === "lendo" ? `<button onclick="setStatus(${m.id},'lido')">Marcar como lido</button>` : ""}
        ${m.status !== "fila" ? `<button onclick="setStatus(${m.id},'fila')">Voltar pra fila</button>` : ""}
        <button class="primary" onclick="reorderItem(${m.id},{to:'top'})" title="Mover direto para o topo da fila">⤒ Principal agora</button>
        <button onclick="moveItem(${m.id},-1)" title="Subir uma posição">↑</button>
        <button onclick="moveItem(${m.id},1)" title="Descer uma posição">↓</button>
        <button onclick="reorderItem(${m.id},{to:'bottom'})" title="Mover para o fim da fila">⤓ Fim</button>
        <input class="pos-input" type="number" min="1" max="${items.length}" value="${queuePos.get(m.id)}" id="pos_${m.id}" title="Posição na fila (1 = primeiro)" onkeydown="if(event.key==='Enter')moveToPosition(${m.id})">
        <button onclick="moveToPosition(${m.id})">Mover pra posição</button>
        <button onclick="editItem(${m.id})">Editar</button>
        <button onclick="deleteItem(${m.id})">Excluir</button>
      </div>
    </article>`).join("")
    : `<div class="empty">Nada por aqui com esses filtros.</div>`;
  document.querySelectorAll(".authors").forEach(el => {
    const btn = el.nextElementSibling;
    if (btn && el.scrollHeight > el.clientHeight + 2) btn.classList.add("visible");
  });
}
window.toggleAuthors = btn => {
  const el = btn.previousElementSibling;
  const open = el.classList.toggle("expanded");
  btn.textContent = open ? "Ler menos" : "Ler mais";
};
async function api(path, method, body) {
  const r = await fetch(path, {method, headers:{"Content-Type":"application/json"}, body: body ? JSON.stringify(body) : undefined});
  if (!r.ok) { const e = await r.json().catch(() => ({})); alert(e.error || "Erro ao salvar."); throw new Error("api"); }
  return r.json().catch(() => ({}));
}
window.setStatus = async (id, status) => {
  const m = items.find(x => x.id === id);
  await api(`/api/materials/${id}`, "PUT", {...m, status, progress: status === "lido" ? 100 : m.progress});
  load();
};
window.moveItem = async (id, direction) => { await api(`/api/materials/${id}/move`, "POST", {direction}); load(); };
window.reorderItem = async (id, body) => { await api(`/api/materials/${id}/reorder`, "POST", body); load(); };
window.moveToPosition = async id => {
  const position = parseInt($("pos_" + id).value, 10);
  if (!position || position < 1) return;
  await reorderItem(id, {position});
};
let dragId = null;
window.dragStart = (event, id) => {
  dragId = id;
  const card = event.target.closest(".card");
  if (card) {
    card.classList.add("dragging");
    if (event.dataTransfer.setDragImage) event.dataTransfer.setDragImage(card, 24, 24);
  }
  event.dataTransfer.effectAllowed = "move";
  event.dataTransfer.setData("text/plain", String(id));
};
window.dragEnd = event => {
  dragId = null;
  document.querySelectorAll(".card.dragging,.card.drop-before")
    .forEach(c => c.classList.remove("dragging", "drop-before"));
};
window.dragOver = event => {
  if (dragId === null) return;
  event.preventDefault();
  event.dataTransfer.dropEffect = "move";
  event.currentTarget.classList.add("drop-before");
};
window.dropOn = async (event, targetId) => {
  event.preventDefault();
  const id = dragId;
  dragEnd(event);
  if (id === null || id === targetId) return;
  await reorderItem(id, {before_id: targetId});
};
function syncThemeButton() {
  const dark = document.documentElement.dataset.theme === "dark";
  $("btnTheme").textContent = dark ? "☀ Claro" : "☾ Escuro";
}
$("btnTheme").onclick = () => {
  const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = next;
  try { localStorage.setItem("biblioteca-theme", next); } catch (e) {}
  syncThemeButton();
};
syncThemeButton();
window.deleteItem = async id => { if (confirm("Excluir este material?")) { await api(`/api/materials/${id}`, "DELETE"); load(); } };
window.editItem = id => {
  const m = items.find(x => x.id === id);
  $("formTitle").textContent = "Editar material";
  for (const f of ["id","title","authors","year","type","theme","project","link","status","progress","usefulness","notes","ideas","doubts"]) {
    $("f_" + f).value = m[f] ?? "";
  }
  $("form").classList.remove("hidden");
  window.scrollTo({top: 0, behavior: "smooth"});
};
$("btnNew").onclick = () => {
  $("form").reset(); $("f_id").value = "";
  $("formTitle").textContent = "Novo material";
  $("form").classList.remove("hidden");
};
$("btnCancel").onclick = () => $("form").classList.add("hidden");
$("form").onsubmit = async e => {
  e.preventDefault();
  const data = {};
  for (const f of ["title","authors","year","type","theme","project","link","status","progress","usefulness","notes","ideas","doubts"]) data[f] = $("f_" + f).value;
  const id = $("f_id").value;
  if (id) await api(`/api/materials/${id}`, "PUT", data); else await api("/api/materials", "POST", data);
  $("form").classList.add("hidden");
  load();
};
for (const id of ["q","fStatus","fType","fSort"]) $(id).addEventListener("input", render);
$("btnExport").onclick = () => { window.location = "/api/export"; };
$("btnExportBib").onclick = () => { window.location = "/api/export.bib"; };
$("fileImportBib").onchange = async e => {
  const file = e.target.files[0]; if (!file) return;
  const r = await api("/api/import-bib", "POST", {bibtex: await file.text()});
  alert(r.imported + " importado(s), " + r.skipped + " já existia(m).");
  load();
};
$("fileImport").onchange = async e => {
  const file = e.target.files[0]; if (!file) return;
  const data = JSON.parse(await file.text());
  await api("/api/import", "POST", Array.isArray(data) ? data : data.materials || []);
  load();
};
let s2Results = [];
function s2AlreadyIn(paper) {
  const title = (paper.title || "").toLowerCase().trim();
  const doi = (paper.doi || "").toLowerCase();
  return items.some(m =>
    (m.title || "").toLowerCase().trim() === title ||
    (doi && (m.link || "").toLowerCase().includes(doi))
  );
}
function renderS2() {
  $("s2results").innerHTML = s2Results.map((p, i) => {
    const summary = p.tldr || p.abstract || "";
    const short = summary.length > 420 ? summary.slice(0, 420) + "…" : summary;
    const inside = s2AlreadyIn(p);
    return `
    <article class="card">
      <span class="badge">${esc(p.citationCount)} citações</span>
      ${p.influentialCitationCount ? `<span class="badge">${esc(p.influentialCitationCount)} influentes</span>` : ""}
      ${p.pdf ? `<span class="badge">PDF aberto</span>` : ""}
      ${p.source && p.source !== "Semantic Scholar" ? `<span class="badge lendo">via ${esc(p.source)}</span>` : ""}
      ${inside ? `<span class="badge lido">Já na biblioteca</span>` : ""}
      <h2>${esc(p.title)}</h2>
      <div class="meta">${esc([p.authors, p.year, p.venue].filter(Boolean).join(" · "))}</div>
      ${short ? `<p class="notes">${esc(short)}</p>` : ""}
      <div class="actions">
        <button class="primary" ${inside ? "disabled" : ""} onclick="addS2(${i})">${inside ? "Já na biblioteca" : "+ Adicionar à fila"}</button>
        ${p.url ? `<a href="${esc(p.url)}" target="_blank" rel="noopener">${esc(p.source || "Semantic Scholar")}</a>` : ""}
        ${p.doi ? `<a href="https://doi.org/${esc(p.doi)}" target="_blank" rel="noopener">DOI</a>` : ""}
        ${p.pdf ? `<a href="${esc(p.pdf)}" target="_blank" rel="noopener">PDF</a>` : ""}
      </div>
    </article>`;
  }).join("");
}
window.addS2 = async i => {
  const r = await api("/api/semantic-scholar/add", "POST", {
    paper: s2Results[i], theme: $("s2theme").value, project: $("s2project").value
  });
  await load();
  renderS2();
  const msg = $("s2msg");
  msg.textContent = r.created ? "Adicionado à fila: " + r.item.title : "Esse já estava na biblioteca.";
  msg.classList.remove("hidden");
};
async function searchS2() {
  const q = $("s2q").value.trim();
  const msg = $("s2msg");
  if (!q) { msg.textContent = "Digite um termo de busca ou um DOI."; msg.classList.remove("hidden"); return; }
  $("btnS2").disabled = true;
  msg.textContent = "Buscando no Semantic Scholar...";
  msg.classList.remove("hidden");
  try {
    const r = await api("/api/semantic-scholar/search", "POST", {
      query: q, limit: 10,
      year_from: $("s2from").value || null, year_to: $("s2to").value || null
    });
    s2Results = r.results || [];
    renderS2();
    const source = (s2Results[0] && s2Results[0].source) || "Semantic Scholar";
    msg.textContent = s2Results.length
      ? s2Results.length + " resultado(s) via " + source +
        (source === "Semantic Scholar"
          ? " — busca direta, sem fallback. "
          : " — o Semantic Scholar limitou e o fallback entrou. ") +
        "Confira antes de adicionar: relevância não é utilidade."
      : "Nada encontrado. Tente termos em inglês ou menos palavras.";
  } catch (e) {
    msg.textContent = "A busca falhou. Veja o aviso e tente de novo.";
  } finally {
    $("btnS2").disabled = false;
  }
}
$("btnS2").onclick = searchS2;
fetch("/api/semantic-scholar/status")
  .then(r => r.json())
  .then(s => {
    const el = $("s2keystatus");
    if (s.key_configured) {
      el.textContent = "🔑 Chave da API ativa";
      el.className = "badge";
      el.title = "A chave do .env foi carregada e vai em cada busca. Se ela for recusada, a busca avisa em vez de cair para o fallback.";
    } else {
      el.textContent = "sem chave — limite compartilhado";
      el.className = "badge lendo";
      el.title = "Sem chave no .env: a busca funciona, mas pode ser limitada (429) e cair para OpenAlex/Crossref.";
    }
  })
  .catch(() => { $("s2keystatus").textContent = ""; });
$("s2q").addEventListener("keydown", e => { if (e.key === "Enter") searchS2(); });
load();
</script>
</body>
</html>
"""


def make_handler(store):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _send_json(self, obj, status=200, download=False):
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            if download:
                self.send_header(
                    "Content-Disposition",
                    'attachment; filename="biblioteca-backup.json"',
                )
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self):
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b"{}"
            return json.loads(raw.decode("utf-8") or "{}")

        def do_GET(self):
            path = urlparse(self.path).path
            if path == "/":
                body = HTML.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif path in ("/logo.png", "/wordmark.png"):
                asset = BASE_DIR / path.lstrip("/")
                if asset.is_file():
                    body = asset.read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", "image/png")
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Cache-Control", "max-age=3600")
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self._send_json({"error": "Não encontrado."}, status=404)
            elif path == "/api/materials":
                self._send_json(store.list_all())
            elif path == "/api/semantic-scholar/status":
                self._send_json({"key_configured": s2_key_configured()})
            elif path == "/api/export":
                self._send_json(store.list_all(), download=True)
            elif path == "/api/export.bib":
                body = to_bibtex(store.list_all()).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/x-bibtex; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Content-Disposition", 'attachment; filename="biblioteca.bib"')
                self.end_headers()
                self.wfile.write(body)
            else:
                self._send_json({"error": "Não encontrado."}, status=404)

        def do_POST(self):
            path = urlparse(self.path).path
            try:
                data = self._read_json()
                if path == "/api/materials":
                    self._send_json(store.create(data), status=201)
                elif path == "/api/semantic-scholar/search":
                    results = search_semantic_scholar(
                        data.get("query", ""),
                        limit=data.get("limit", 10),
                        year_from=data.get("year_from"),
                        year_to=data.get("year_to"),
                    )
                    self._send_json({"results": results})
                elif path == "/api/semantic-scholar/add":
                    paper = data.get("paper") or {}
                    if not str(paper.get("title") or "").strip():
                        raise ValueError("Resultado sem título; não dá para adicionar.")
                    item, created = store.add_semantic_scholar(
                        paper,
                        theme=str(data.get("theme") or "").strip(),
                        project=str(data.get("project") or "").strip(),
                    )
                    self._send_json(
                        {"item": item, "created": created},
                        status=201 if created else 200,
                    )
                elif path == "/api/import-bib":
                    self._send_json(store.import_bibtex(str(data.get("bibtex", ""))))
                elif path == "/api/import":
                    items = data if isinstance(data, list) else data.get("materials", [])
                    self._send_json({"imported": store.import_items(items)})
                elif path.startswith("/api/materials/") and path.endswith("/move"):
                    material_id = int(path.split("/")[3])
                    store.move(material_id, int(data.get("direction", 0)))
                    self._send_json({"ok": True})
                elif path.startswith("/api/materials/") and path.endswith("/reorder"):
                    material_id = int(path.split("/")[3])
                    store.reorder(
                        material_id,
                        position=data.get("position"),
                        to=data.get("to"),
                        before_id=data.get("before_id"),
                    )
                    self._send_json({"ok": True})
                else:
                    self._send_json({"error": "Não encontrado."}, status=404)
            except RuntimeError as exc:
                self._send_json({"error": str(exc)}, status=502)
            except (ValueError, json.JSONDecodeError) as exc:
                self._send_json({"error": str(exc)}, status=400)

        def do_PUT(self):
            path = urlparse(self.path).path
            try:
                if path.startswith("/api/materials/"):
                    material_id = int(path.split("/")[3])
                    updated = store.update(material_id, self._read_json())
                    if updated is None:
                        self._send_json({"error": "Não encontrado."}, status=404)
                    else:
                        self._send_json(updated)
                else:
                    self._send_json({"error": "Não encontrado."}, status=404)
            except (ValueError, json.JSONDecodeError) as exc:
                self._send_json({"error": str(exc)}, status=400)

        def do_DELETE(self):
            path = urlparse(self.path).path
            if path.startswith("/api/materials/"):
                store.delete(int(path.split("/")[3]))
                self._send_json({"ok": True})
            else:
                self._send_json({"error": "Não encontrado."}, status=404)

    return Handler


def main():
    parser = argparse.ArgumentParser(description="Margem")
    parser.add_argument("--host", default="127.0.0.1",
                        help="Endereço para escutar (padrão: 127.0.0.1, só neste PC)")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--db", default=str(DEFAULT_DB),
                        help="Caminho do banco SQLite (padrão: biblioteca.db ao lado do script)")
    parser.add_argument("--import-bib", metavar="ARQUIVO",
                        help="Importa um .bib (ex.: references.bib do artigo) e sai, sem subir o servidor")
    parser.add_argument("--export-bib", metavar="ARQUIVO",
                        help="Exporta a biblioteca para um .bib e sai, sem subir o servidor")
    parser.add_argument("--s2-search", metavar="TERMO",
                        help="Busca no Semantic Scholar (termos ou DOI), imprime os resultados e sai")
    parser.add_argument("--s2-limit", type=int, default=10,
                        help="Quantos resultados o --s2-search mostra (padrão: 10)")
    parser.add_argument("--no-browser", action="store_true",
                        help="Não abrir o navegador automaticamente")
    args = parser.parse_args()

    store = Store(Path(args.db))
    if args.import_bib:
        result = store.import_bibtex(Path(args.import_bib).read_text(encoding="utf-8", errors="replace"))
        print(f"{result['imported']} importado(s), {result['skipped']} já existia(m).")
        return
    if args.export_bib:
        Path(args.export_bib).write_text(to_bibtex(store.list_all()), encoding="utf-8")
        print(f"BibTeX salvo em {args.export_bib}")
        return
    if args.s2_search:
        try:
            results = search_semantic_scholar(args.s2_search, limit=args.s2_limit)
        except (ValueError, RuntimeError) as exc:
            print(exc)
            return
        if not results:
            print("Nada encontrado. Tente termos em inglês ou menos palavras.")
            return
        for i, paper in enumerate(results, start=1):
            print(f"{i}. {paper['title']} ({paper['year'] or 's.d.'})")
            print(f"   {paper['authors']}")
            print(f"   {paper['citationCount']} citações"
                  + (f" ({paper['influentialCitationCount']} influentes)"
                     if paper["influentialCitationCount"] else "")
                  + f" · via {paper.get('source') or 'Semantic Scholar'}"
                  + (f" · DOI: {paper['doi']}" if paper["doi"] else "")
                  + (f" · PDF aberto: {paper['pdf']}" if paper["pdf"] else ""))
        return
    server = ThreadingHTTPServer((args.host, args.port), make_handler(store))
    url = f"http://{args.host}:{args.port}"
    print(f"Margem rodando em {url}")
    print(f"Banco de dados: {args.db}")
    print("Ctrl+C para parar.")
    if not args.no_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nParando. Até mais!")


if __name__ == "__main__":
    main()
