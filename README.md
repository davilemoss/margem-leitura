<p align="center"><img src="banner.jpg" alt="Margem" width="720"></p>

# Margem

**Sua fila de leitura acadêmica, local e sem fricção.**

Descubra artigos no Semantic Scholar, priorize sua fila de leitura, anote
ideias e dúvidas e exporte BibTeX para o seu artigo — tudo num único script
Python, rodando só no seu PC. Sem servidor na nuvem, sem login e sem
importar JSON para usar no dia a dia: os dados ficam num banco SQLite
(`biblioteca.db`) ao lado do script.

## Como rodar

Requer só Python 3 (nenhuma dependência externa).

```bash
python3 biblioteca.py
```

Isso cria o `biblioteca.db` na primeira vez — já com um tutorial em 6 cards
na fila, ensinando a usar a biblioteca na própria fila (exclua conforme for
pegando o jeito) — sobe o servidor local e abre o navegador em:

http://127.0.0.1:8765

Para parar: `Ctrl+C` no terminal.

## Opções

```bash
python3 biblioteca.py --port 8000        # outra porta
python3 biblioteca.py --no-browser       # não abrir o navegador
python3 biblioteca.py --db ~/minha.db    # banco em outro lugar
python3 biblioteca.py --host 0.0.0.0     # acessível na rede local
```

Cuidado com `--host 0.0.0.0`: qualquer pessoa na mesma rede consegue abrir,
adicionar e excluir materiais. O padrão (`127.0.0.1`) só aceita conexões
do próprio PC.

## O que dá para fazer

- Adicionar artigos, livros, capítulos, teses e apostilas
- Tema claro/escuro no botão do topo (segue o tema do sistema na primeira
  vez e lembra a sua escolha no navegador)
- Fila de leitura priorizada, sem clicar seta cem vezes:
  **⤒ Principal agora** joga qualquer material direto pro topo, **⤓ Fim**
  manda pro fim, o campo de posição move pra uma posição exata, dá pra
  **arrastar pelo ⠿** até onde quiser, e as setas ↑↓ continuam pro ajuste fino
- Buscar e filtrar por status (na fila / lendo / lido) e tipo, e ordenar a
  lista por fila, mais recentes, ano, utilidade ou título (a ordem manual
  da fila continua salva por baixo)
- Ficha completa: autores, ano, tema, projeto/disciplina, link/DOI,
  progresso, utilidade, anotações, ideias que ficam e dúvidas abertas
- Exportar/importar JSON só como backup opcional

## Publicar o código no GitHub

Suba `biblioteca.py`, `logo.png`, `wordmark.png`, `banner.png`, este `README.md`, o `.gitignore` e o `.env.example`.
O `biblioteca.db` e o `.env` ficam de fora de propósito (o `.gitignore`
cuida disso): um é a biblioteca pessoal de quem roda, o outro é a chave da
API. Quem clonar o repo roda `python3 biblioteca.py` e ganha a própria
biblioteca local, independente, com o tutorial na fila.

Se um dia a ideia virar uma biblioteca compartilhada entre várias pessoas,
aí sim vale migrar o backend para um host Python (Render, Railway, Fly.io)
com Postgres — o desenho das tabelas aqui já serve de base.

## Descobrir artigos (Semantic Scholar)

No topo da página, a caixa **Descobrir no Semantic Scholar** busca na API
gratuita do [Semantic Scholar](https://www.semanticscholar.org) — por termos
(em inglês rende mais) ou colando um DOI — com filtro de anos e campos
opcionais de tema/projeto. Cada resultado mostra autores, ano, periódico,
citações (e as influentes), resumo/TLDR quando existe e link de PDF aberto
quando há. **+ Adicionar à fila** salva na biblioteca já preenchido, sem
duplicar o que já existe (confere DOI e título).

- Como saber se a chave pegou: o selo ao lado do título da caixa de busca
  mostra **🔑 chave da API ativa** quando a chave do `.env` foi carregada
  (ou "sem chave — limite compartilhado"). Se a chave estiver errada, a
  busca avisa que ela foi recusada em vez de cair para o fallback. E
  resultado vindo do Semantic Scholar não tem selo de fonte; "via
  OpenAlex"/"via Crossref" significa que o fallback entrou.
- Funciona sem chave nenhuma. Sem chave, o limite de buscas é compartilhado
  e o Semantic Scholar às vezes responde 429; nesse caso a busca cai
  automaticamente para o OpenAlex e, em último caso, para o Crossref, com a
  fonte marcada no resultado ("via OpenAlex" / "via Crossref").
- Para usar só o Semantic Scholar com limite próprio, peça uma chave
  gratuita em https://www.semanticscholar.org/product/api, copie o
  `.env.example` para `.env` (na mesma pasta do script) e coloque a chave
  nele: `SEMANTIC_SCHOLAR_API_KEY=sua_chave`. Também funciona definir a
  variável de ambiente de mesmo nome. A chave mora só no `.env` local
  (fora do Git) — nunca cole dentro do código nem suba para o GitHub.
- No terminal: `python3 biblioteca.py --s2-search "eddy covariance cerrado"`
  (ou um DOI) imprime os resultados sem subir o servidor;
  `--s2-limit N` controla quantos.

## BibTeX (ponte com o artigo)

- Na página: botões **Exportar BibTeX (.bib)** e **Importar .bib**.
- No terminal, sem subir o servidor:
  - `python3 biblioteca.py --import-bib references.bib` — traz as referências do artigo pra fila (pula as que já existem, pelo título).
  - `python3 biblioteca.py --export-bib biblioteca.bib` — exporta a biblioteca inteira pra .bib.
