# Reproducing this repository

Input: the STJ open-data íntegras (metadadosAAAAMMDD.json and the day's text zip, from
https://dadosabertos.web.stj.jus.br/dataset/integras-de-decisoes-terminativas-e-acordaos-do-diario-da-justica), fetched up
to 2026-11-07 by `tools/fetch.py` (dataset pages read as HTML, one request start per 10 seconds as robots.txt asks; the
CKAN API is not used, robots.txt disallows it), parsed by `tools/parse.py`; brazil-law `main` for the overlay
(`tools/br_index.py`).

```
python tools/fetch.py <cache>
python tools/parse.py <cache> <parsed>
python tools/br_index.py <brazil-law clone>
python tools/build.py stj-terceira-secao <parsed> <empty folder> --today 2026-11-07 --fetched 2026-11-07
```

Gives 13,027 acórdão commits and one documentation commit.
