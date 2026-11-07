# Reproducing this repository

Input: the STJ open-data íntegras (metadadosAAAAMMDD.json and the day's text zip, from
https://dadosabertos.web.stj.jus.br/dataset/integras-de-decisoes-terminativas-e-acordaos-do-diario-da-justica), fetched up
to 2026-11-07 by `tools/fetch.py` (dataset pages read as HTML, one request start per 10 seconds as robots.txt asks; the
CKAN API is not used, robots.txt disallows it), under the CC BY licence of the dataset and the STJ's Termo de Uso - Dados
Abertos (https://bdjur.stj.jus.br/jspui/bitstream/2011/179190/Termo%20de%20Uso%20-%20Dados%20Abertos.pdf, accepted), parsed by `tools/parse.py`; brazil-law `main` for the overlay
(`tools/br_index.py`).

```
python tools/fetch.py <cache>
python tools/parse.py <cache> <parsed>
python tools/br_index.py <brazil-law clone>
python tools/build.py stj-terceira-secao <parsed> <empty folder> --today 2026-11-07 --fetched 2026-11-07
```

Gives 121,235 acórdão commits and one documentation commit. Acórdãos published after the first build are appended
by `tools/nightly.py` (same rendering), each pass with a documentation commit.
