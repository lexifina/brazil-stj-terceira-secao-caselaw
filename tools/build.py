"""Stage 2: one Brazilian case-law repo (one STJ section) from the parsed íntegras, straight into git fast-import.

  python build.py <group> <parsed dir> <out repo dir> --today YYYY-MM-DD --fetched YYYY-MM-DD

One commit per acórdão (Kind: court), dated the day it was decided (noon Brasília), or the day it was published where
its text gives no date (Date-basis: published); then one Lexifina documentation commit with README, REPRODUCE.md,
corpus.json, decision-index.tsv (process, registration number and document number -> path), unresolved.csv and the
judgment overlay judgments/brazil/national/acts/<act>/<art>.jsonl, each row pinned to the cited article's own version in
brazil-law on the day decided (reconcile.fix_row). Deterministic for the same input."""
from __future__ import annotations

import argparse
import gzip
import importlib.util
import json
import re
import subprocess
import sys
import unicodedata
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import regex

HERE = Path(__file__).resolve().parent
_rs = importlib.util.spec_from_file_location('br_reconcile', HERE.parent / 'nl-caselaw' / 'reconcile.py')
RC = importlib.util.module_from_spec(_rs)
_rs.loader.exec_module(RC)
_ps = importlib.util.spec_from_file_location('br_parse', HERE / 'parse.py')
PARSE = importlib.util.module_from_spec(_ps)
_ps.loader.exec_module(PARSE)

LAW_CORPUS = 'brazil/national/acts'
BRASILIA = timezone(timedelta(hours=-3))
COMMITTER = b'Lexifina <corpus@lexifina.com>'
EPOCH_NOON = 12 * 3600
ISO = re.compile(r'^\d{4}-\d{2}-\d{2}$')
COURT = 'Superior Tribunal de Justiça'
DATASET_URL = 'https://dadosabertos.web.stj.jus.br/dataset/{}'
TERMS_URL = 'https://bdjur.stj.jus.br/jspui/bitstream/2011/179190/Termo%20de%20Uso%20-%20Dados%20Abertos.pdf'
TERMS = f'STJ Termo de Uso - Dados Abertos ({TERMS_URL}), accepted by Lexifina on 2026-11-07'
CREDIT = 'Superior Tribunal de Justiça (STJ), Portal de Dados Abertos, licensed under Creative Commons Attribution (CC BY)'
NAMES = {'stj-primeira-secao': ('the Primeira Seção', 'public law: the 1st and 2nd Turmas and the 1st Section'),
         'stj-segunda-secao': ('the Segunda Seção', 'private law: the 3rd and 4th Turmas and the 2nd Section'),
         'stj-terceira-secao': ('the Terceira Seção', 'criminal law: the 5th and 6th Turmas and the 3rd Section'),
         'stj-corte-especial': ('the Corte Especial', 'the Corte Especial, and acórdãos whose chamber the text does not name')}
# classes the STJ joins with "na" (feminine) rather than "no": EDcl na Pet, AgInt na Rcl ...
FEMININE = {'Pet', 'Rcl', 'MC', 'SLS', 'SS', 'SL', 'AR', 'SEC', 'HDE', 'CR', 'APn', 'ExeMS', 'ExeAR', 'TutPrv', 'TutCautAnt',
            'TutAntAnt', 'IDC', 'Sd', 'Inq', 'AIA', 'PUIL', 'ProAfR', 'RvCr', 'IUJur', 'ExeMC', 'IF', 'ExSusp', 'ExImp', 'ExVerd'}

# --- citations -------------------------------------------------------------------------------------------------------
NUM = r'(?:\d{1,2}(?:\.\d{3})+|\d{1,5})'
ART1 = NUM + r'(?:\s?[ºo°ª])?(?:\s?-\s?[A-Z](?![a-zà-ú]))?'
QUAL = (r'(?:\s*,?\s*(?:§§?\s*\d+[ºo°]?(?:\s*(?:e|,)\s*\d+[ºo°]?){0,4}|caput|par[áa]grafo\s+[úu]nico|inc(?:isos?|s?\.)\s*[IVXLC]+'
        r'|[IVXLC]{1,7}(?![\w])|al[íi]neas?\s*"?[a-z]"?|"[a-z]"|\b[a-z]\b(?![\w-]))){0,8}')
ABBR = (r'CF\s*/\s*(?:88|1988)|CRFB\s*/\s*(?:88|1988)|CRFB|CF|CPC\s*/\s*(?:2015|15|1973|73)|NCPC|CPC|CC\s*/\s*(?:2002|02|1916|16)|CC|'
        r'CPPM|CPP|CPM|CP|CLT|CDC|CTN|ECA|CTB|LEP|LINDB|LICC|ADCT')
NAME = (r'Constitui[çc][ãa]o(?:\s+Federal|\s+da\s+Rep[úu]blica)?(?:\s+de\s+1988)?|Carta\s+Magna|Lei\s+Maior|'
        r'C[óo]digo\s+(?:de\s+Processo\s+Civil|Civil|Penal\s+Militar|Penal|de\s+Processo\s+Penal|Tribut[áa]rio\s+Nacional|de\s+Defesa\s+do\s+Consumidor|'
        r'de\s+Tr[âa]nsito\s+Brasileiro)(?:\s+de\s+(?:1973|2015|1916|2002))?|Consolida[çc][ãa]o\s+das\s+Leis\s+do\s+Trabalho|'
        r'Estatuto\s+da\s+Crian[çc]a\s+e\s+do\s+Adolescente|Lei\s+de\s+Execu[çc][ãa]o\s+Penal')
LAWNUM = (r'(?P<kind>Lei\s+Complementar|Lei|Decreto-[Ll]ei|Decreto|LC|DL)\s*(?:[Ff]ederal\s*)?(?:n(?:[º°o.]|\.º|úmero)*\s*)?'
          r'(?P<lnum>\d{1,2}(?:\.\d{3})+|\d{1,5})\s*(?:/\s*|,?\s*de\s+(?:\d{1,2}[ºo°]?\s+de\s+[a-zç]+\s+de\s+)?)(?P<year>\d{4}|\d{2})(?!\d)')
CITE = regex.compile(r'\bart(?:igo)?s?\.?\s*(?P<arts>' + ART1 + r'(?:\s*(?:,|e|a)\s*' + ART1 + r'){0,8})' + QUAL +
                     r'\s*,?\s*(?:todos\s+|ambos\s+)?(?:d[oa]s?|desta|deste|na|no)\s+(?:(?P<abbr>' + ABBR + r')(?![\w/])|(?P<name>' + NAME + r')|' + LAWNUM + r')')
REVERSE = regex.compile(r'\(\s*(?P<abbr>' + ABBR + r')\s*,\s*arts?\.\s*(?P<arts>' + ART1 + r'(?:\s*(?:,|e)\s*' + ART1 + r'){0,6})')
ART_START = regex.compile(r'\bart(?:igo)?s?\.?\s*\d|\(\s*(?:' + ABBR + r')\s*,\s*art', regex.I)
ONE_ART = regex.compile(r'(' + NUM + r')(?:\s?[ºo°ª])?(?:\s?-\s?([A-Z]))?')
NAME_KEY = [(r'^constitui|^carta|^lei maior', 'CF'), (r'processo civil.*1973', 'CPC/73'), (r'processo civil', 'CPC'),
            (r'civil.*1916', 'CC/16'), (r'^c[óo]digo civil', 'CC'), (r'penal militar', 'CPM'), (r'processo penal', 'CPP'), (r'penal', 'CP'),
            (r'tribut', 'CTN'), (r'consumidor', 'CDC'), (r'tr[âa]nsito', 'CTB'), (r'consolida', 'CLT'), (r'crian', 'ECA'), (r'execu', 'LEP')]
KIND = {'lei complementar': 'LCP', 'lc': 'LCP', 'lei': 'LEI', 'decreto-lei': 'DEL', 'dl': 'DEL', 'decreto': 'DEC'}


def norm_abbr(a: str, day: str) -> str:
    k = re.sub(r'\s', '', a).upper()
    k = {'CF/1988': 'CF/88', 'CRFB/1988': 'CRFB/88', 'CPC/2015': 'CPC/15', 'CPC/1973': 'CPC/73', 'CC/2002': 'CC/02', 'CC/1916': 'CC/16'}.get(k, k)
    if k == 'CPC' and day < '2016-03-18':
        return 'CPC/73'
    if k == 'CC' and day < '2003-01-11':
        return 'CC/16'
    return k


class Resolver:
    def __init__(self, idx):
        self.num, self.arts, self.abbr = idx['num'], idx['arts'], idx['abbr']
        self.timeouts = 0

    def folder(self, m, day) -> str | None:
        if m.group('abbr'):
            return self.abbr.get(norm_abbr(m.group('abbr'), day))
        if m.groupdict().get('name'):
            n = unicodedata.normalize('NFC', m.group('name')).lower()
            key = next((k for rx, k in NAME_KEY if re.search(rx, n)), None)
            return self.abbr.get(norm_abbr(key, day)) if key else None
        if m.groupdict().get('lnum'):
            kind = KIND.get(m.group('kind').lower())
            num = str(int(m.group('lnum').replace('.', '')))
            y = m.group('year')
            if len(y) == 2:
                y = ('20' if int(y) <= int(day[2:4]) else '19') + y
            return self.num.get(f'{kind}/{num}/{y}')
        return None

    def keys(self, arts: str, folder: str, abbr: str | None):
        adct = (abbr or '').upper() == 'ADCT'
        for a in ONE_ART.finditer(arts):
            k = str(int(a.group(1).replace('.', ''))) + (f'-{a.group(2).lower()}' if a.group(2) else '')
            yield ('adct:' + k) if adct else k

    def from_text(self, text: str, day: str) -> list:
        out = []
        for s in ART_START.finditer(text or ''):
            chunk = text[s.start():s.start() + 400]
            try:
                m = CITE.match(chunk, timeout=0.05) or REVERSE.match(chunk, timeout=0.05)
            except TimeoutError:
                self.timeouts += 1
                continue
            if not m:
                continue
            folder = self.folder(m, day)
            if not folder:
                continue
            files = self.arts.get(folder, {})
            for k in self.keys(m.group('arts'), folder, m.group('abbr')):
                p = files.get(k)
                if p:
                    out.append((p, re.sub(r'\s+', ' ', m.group(0)).strip()[:200]))
        return out


# --- rendering -------------------------------------------------------------------------------------------------------
def slug(s: str) -> str:
    s = unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode()
    return re.sub(r'[^A-Za-z0-9]+', '-', s).strip('-')


def dotted(n: str) -> str:
    return f'{int(n):,}'.replace(',', '.') if n.isdigit() else n


def docket_of(r) -> tuple[str, str, str]:
    """('REsp', '1772086', 'REsp 1.772.086') from the process field; the class alone where there is no number."""
    m = re.match(r'(\S+)\s+(\d+)', r['processo'] or '')
    if not m:
        p = r['processo'] or f"STJ {r['seq']}"
        return p, '', p
    return m.group(1), m.group(2), f'{m.group(1)} {dotted(m.group(2))}'


def title_of(r) -> str:
    cls, _, doc = docket_of(r)
    rec = (r.get('recurso') or '').strip()
    if rec and rec.lower() not in ('acordo', 'desis', 'pet', 'rcd', 'psusor'):
        return f"{rec} {'na' if cls in FEMININE else 'no'} {doc}"
    return doc


def day_of(r) -> str:
    return r['decided'] if r.get('decided') and ISO.match(r['decided']) else r['published']


def render(r, res, ver, extra=(), layout='class'):
    day = day_of(r)
    cls, num, doc = docket_of(r)
    title = title_of(r)
    orgao = r.get('orgao') or None
    # One folder per day (no git tree grows past a day's decisions): the acórdãos from 2023 and the monocratic decisions
    # from April 2021; before those, one folder per year and class (decisions/2021/resp/...), as the first builds wrote them.
    if day >= ('2021-04-01' if layout == 'day' else '2023-01-01'):
        path = f"decisions/{day[:4]}/{day[5:7]}/{day[8:10]}/{slug(cls) or 'STJ'}-{num or 'sn'}-{r['seq']}.md"
    else:
        path = f"decisions/{day[:4]}/{slug(cls).lower() or 'outros'}/{slug(cls) or 'STJ'}-{num or 'sn'}-{r['seq']}.md"
    cites = res.from_text(r['text'], day)
    kept = [(p, how) for p, how in cites if not ver.get(p) or ver[p][0][0] <= day]
    miss = len(cites) - len(kept)
    cites = kept
    src = DATASET_URL.format(r.get('dataset') or 'integras-de-decisoes-terminativas-e-acordaos-do-diario-da-justica')
    fm = {'court': COURT, 'orgao_julgador': orgao, 'tipo': r['tipo'], 'processo': doc, 'classe': cls, 'recurso': r.get('recurso'),
          'titulo': title, 'numero_registro': r.get('registro') or None, 'seq_documento': r['seq'], 'decided': r.get('decided'),
          'published': r['published'], 'date_basis': 'decided' if r.get('decided') else 'published',
          'relator': r.get('ministro'), 'resultado': r.get('teor'), 'assuntos': r.get('assuntos'), 'source_url': src,
          'licence': 'CC BY (STJ Portal de Dados Abertos)'}
    lines = ['---'] + [f'{k}: {json.dumps(v, ensure_ascii=False)}' for k, v in fm.items() if v not in (None, '')]
    uniq = sorted({p for p, _ in cites})
    if uniq:
        lines.append('cites_law: ' + json.dumps([f'{LAW_CORPUS}/{p}' for p in uniq], ensure_ascii=False))
    head = f"# STJ, {orgao + ', ' if orgao else ''}{'Acórdão' if r['tipo'].upper().startswith('AC') else 'Decisão'}, {title}, {day}"
    lines += ['---', '', head, '', r['text'].strip(), '']
    body = '\n'.join(lines).encode('utf-8')
    author = f'STJ {title}'.replace('<', '').replace('>', '')[:200]
    email = f"{slug(cls).lower() or 'stj'}-{num or 'sn'}-{r['seq']}@caselaw.invalid"
    kind = 'correction' if any(t.startswith('Corrected:') for t in extra) else 'court'
    tr = [f'Kind: {kind}', f'In-force: {day}']
    if r.get('decided'):
        tr.append(f"Decided: {r['decided']}")
    tr += [f"Published: {r['published']}", f'Court: {COURT}' + (f' ({orgao})' if orgao else ''), f'Docket: {doc}']
    if title != doc:
        tr.append(f'Title: {title}')
    if r.get('registro'):
        tr.append(f"Registro: {r['registro']}")
    tr.append(f"Document: {r['seq']}")
    if r.get('ministro'):
        tr.append(f"Relator: {r['ministro']}")
    if not r.get('decided'):
        tr.append('Date-basis: published (the text gives no decision date)')
    tr.append(f'Source: {src}')
    seen = set()
    for p, how in cites:
        if p not in seen and len(seen) < 60:
            seen.add(p)
            tr.append(f'Cites: {LAW_CORPUS}/{p} ({how[:120]})')
    tr += [t for t in extra if t and not t.rstrip().endswith(':')]
    kindword = 'acórdão' if r['tipo'].upper().startswith('AC') else 'decisão monocrática'
    msg = (f"STJ{', ' + orgao if orgao else ''}: {title} ({kindword})"[:200] + '\n\n' + '\n'.join(tr) + '\n').encode('utf-8')
    counts = {}
    for p, _ in cites:
        counts[p] = counts.get(p, 0) + 1
    rows, done = [], set()
    for p, how in cites:
        if p in done:
            continue
        done.add(p)
        row = {'decided': day, 'name': f'STJ {title}', 'court': COURT + (f', {orgao}' if orgao else ''), 'citation': title, 'url': src,
               'how': how, 'mentions': counts[p], 'decision': path}
        rows.append((p, RC.fix_row(row, p, ver)))
    refs = {doc, f'{cls} {num}' if num else doc, title, f"STJ {r['seq']}"}
    if r.get('registro'):
        refs.add(r['registro'])
    return day, path, body, author, email, msg, rows, sorted(refs), miss


def doc_files(group, mark, by_pub, first, last, n_refs, miss, today, fetched) -> dict:
    """README, corpus.json, unresolved.csv and REPRODUCE.md of one repo, from its counts (build.py and refresh_docs.py)."""
    where, what = NAMES[group]
    gl_path = f'brazil/{group}/caselaw'
    src = {'publisher': 'Superior Tribunal de Justiça, Portal de Dados Abertos (dadosabertos.web.stj.jus.br)',
           'url': DATASET_URL.format('integras-de-decisoes-terminativas-e-acordaos-do-diario-da-justica'), 'fetched': fetched,
           'licence': 'Creative Commons Attribution (CC BY), as the portal states for the dataset; court decisions are also outside '
                      'copyright under Art. 8, IV of Lei 9.610/1998', 'credit': CREDIT, 'terms': TERMS}
    docs = {}
    docs['corpus.json'] = json.dumps({
        'corpus': f'br/{group}/caselaw', 'path': gl_path, 'name': f'Case law: Brazil, Superior Tribunal de Justiça, {where} ({what})',
        'label': f'Brazil case law (STJ, {where})', 'language': 'pt', 'kind': 'judgments', 'history': 'in-force',
        'coverage': f'{mark} acórdãos of the STJ published in the Diário da Justiça from {first} with their full text, one file and one commit '
                    f'each, dated the day decided ({by_pub} by the day published, where the text gives no date); {n_refs} citations of law linked to brazil-law.',
        'history_from': first, 'record_to': fetched, 'checked_on': today,
        'record_note': 'Court decisions, not laws: every commit is Kind: court. In-force is the day decided, or the day published where the text '
                       'gives no decision date (Date-basis: published). Acórdãos only: the STJ\'s monocratic decisions are in the brazil-stj-monocraticas-* repos. '
                       'The portal\'s íntegras of the Diário da Justiça start in January 2021; its separate 2008-2020 dataset is not '
                       'fetched (about 12 hours at the portal\'s 10 s crawl delay), so earlier acórdãos are not in this record; '
                       'for February to April 2022 it publishes the metadata but no texts, so those months are missing.',
        'terms': TERMS,
        'in_force_trailer': 'In-force', 'correction_trailer': 'Corrected', 'dates': {'commit': 'decided', 'time': '12:00 America/Sao_Paulo'},
        'licence': 'CC BY', 'credit': CREDIT,
        'source': src, 'overlay': {'path': f'judgments/{LAW_CORPUS}/<act>/<art>.jsonl', 'law_corpus': LAW_CORPUS}}, ensure_ascii=False, indent=2) + '\n'
    docs['README.md'] = f"""# Brazilian case law: Superior Tribunal de Justiça, {where}

Part of [lexifina/global-law](https://github.com/lexifina/global-law), one git history for every country's law: this is the case law of the Superior Tribunal de Justiça ({where}), Brazil, which global-law reads at `{gl_path}/`.

Every acórdão of the STJ's {what} that the STJ's open-data portal publishes with its full text, as a git history: one file per
acórdão, one commit per acórdão, dated the day it was decided where its text says so ({mark - by_pub:,}), else the day it was
published in the Diário da Justiça ({by_pub:,}). {mark:,} acórdãos from {first} to {last}, as the portal held them on {fetched}.

## Questions as git commands

| Question | Command |
|---|---|
| An acórdão | `cat decisions/<year>/<class>/<Class>-<number>-<document>.md` (from 2023: `decisions/<year>/<month>/<day>/<Class>-<number>-<document>.md`) |
| By process | `grep -P '^REsp 1.772.086\\t' decision-index.tsv` · `git log --grep='^Docket: REsp 1.772.086$' --stat` |
| By registration number | `grep -P '^201802644066\\t' decision-index.tsv` |
| Acórdãos decided in a window | `git log --since=2024-03-01 --until=2024-03-31 --format='%ad %an' --date=short` |
| Acórdãos applying art. 186 of the Código Civil | `cat judgments/brazil/national/acts/codigo-civil/art-0186.jsonl` |
| The article as the court applied it | each overlay row's `law_commit` is the article's own version in brazil-law on the day decided (`law_record_from` when the acórdão is older than the record) |
| Who wrote a line? | `git blame decisions/...`: each line is credited to the acórdão (class, number and appeal) |

## Dates and authors
The commit date is the day the acórdão was decided, at noon Brasília (`In-force:` and `Decided:`), where its text gives
it: the session named in its opening paragraph ("em Sessão Virtual de 24/09/2026 a 01/10/2026" is decided on its last
day) or the "data do julgamento". The portal's texts often leave out the header that carries the session date (most of
2021 and 2022); those commits are dated the day the acórdão was published in the Diário da Justiça, have no `Decided:`
and say so (`Date-basis: published`). `Published:` is always the publication day. The author is the STJ and the process (class,
number, and the appeal decided: EDcl no REsp 1.772.086), at an address that cannot exist. These are court rulings, not
laws: every commit is `Kind: court`.

## The judgment overlay
Links come from citations in the text ("art. 1.022 do CPC", "art. 5º, LV, da CF", "arts. 186 e 927 do Código Civil",
"art. 33 da Lei n. 11.343/2006", "(CPC, art. 1.022)"), kept only where they land on an article file brazil-law holds. A
bare "CPC" is the 2015 Code from 18 March 2016 and the 1973 Code before; a bare "CC" is the 2002 Code from 11 January
2003. {n_refs:,} are linked.

## Source and licence
The acórdãos come from the STJ's open-data portal, dataset "Íntegras de Decisões Terminativas e Acórdãos do Diário da
Justiça" (https://dadosabertos.web.stj.jus.br/dataset/integras-de-decisoes-terminativas-e-acordaos-do-diario-da-justica),
which the STJ publishes under the Creative Commons Attribution licence (CC BY). Credit: {CREDIT}. Court decisions are
also excluded from copyright in Brazil (Lei 9.610/1998, art. 8, IV). Texts are as the STJ publishes them; cases under
judicial secrecy are not published. Use is also under the STJ's terms of use for its open data (Termo de Uso - Dados
Abertos, {TERMS_URL}), accepted for Lexifina, which ask that the source be named. The arrangement of this repository is dedicated to the public domain under CC0 1.0.

## What it does not show
The STJ's monocratic decisions (they are in the brazil-stj-monocraticas-* repos), acórdãos published before January 2021
(the portal's separate 2008-2020 dataset is not fetched: about 12 hours at its 10 s crawl delay), the months February to April 2022 (the portal has their metadata but no texts), acórdãos whose text the
portal's daily file lacks, and links to acts brazil-law does not yet hold
(counted in unresolved.csv).
"""
    docs['unresolved.csv'] = 'citations of law with no article linked (act or article not in brazil-law, or later than the decision)\n' + str(miss) + '\n'
    docs['REPRODUCE.md'] = f"""# Reproducing this repository

Input: the STJ open-data íntegras (metadadosAAAAMMDD.json and the day's text zip, from
https://dadosabertos.web.stj.jus.br/dataset/integras-de-decisoes-terminativas-e-acordaos-do-diario-da-justica), fetched up
to {fetched} by `tools/fetch.py` (dataset pages read as HTML, one request start per 10 seconds as robots.txt asks; the
CKAN API is not used, robots.txt disallows it), under the CC BY licence of the dataset and the STJ's Termo de Uso - Dados
Abertos ({TERMS_URL}, accepted), parsed by `tools/parse.py`; brazil-law `main` for the overlay
(`tools/br_index.py`).

```
python tools/fetch.py <cache>
python tools/parse.py <cache> <parsed>
python tools/br_index.py <brazil-law clone>
python tools/build.py {group} <parsed> <empty folder> --today {today} --fetched {fetched}
```

Gives {mark:,} acórdão commits and one documentation commit. Acórdãos published after the first build are appended
by `tools/nightly.py` (same rendering), each pass with a documentation commit.
"""
    return docs


def stamp(day: str, clamp: int) -> int:
    d0 = date.fromisoformat(day)
    if d0.year < 1970:
        return EPOCH_NOON + clamp + 3 * 3600
    return int(datetime(d0.year, d0.month, d0.day, 12, tzinfo=BRASILIA).timestamp())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('group'), ap.add_argument('parsed'), ap.add_argument('out')
    ap.add_argument('--today', required=True), ap.add_argument('--fetched', required=True)
    ap.add_argument('--law-repo', default=str(Path.home() / 'Documents' / 'caselaw-law-mirrors' / 'brazil-law.git'))
    ap.add_argument('--chunk-commits', type=int, default=40000)
    a = ap.parse_args()
    out = Path(a.out)
    res = Resolver(json.load(open(HERE / 'br_index.json', encoding='utf-8')))
    ver = RC.versions(Path(a.law_repo), ref='main')
    recs = {}
    for f in sorted((Path(a.parsed) / a.group).glob('*.jsonl.gz')):
        with gzip.open(f, 'rt', encoding='utf-8') as fh:
            for line in fh:
                r = json.loads(line)
                r['decided'] = PARSE.decided_of(r['text'], r['published'])  # the rule as it stands, not as parsed
                recs[r['seq']] = r
    recs = sorted(recs.values(), key=lambda r: (day_of(r), r['processo'] or '', r['seq']))
    print(f'{a.group}: {len(recs)} decisions', file=sys.stderr, flush=True)
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f'{out} is not empty')
    out.mkdir(parents=True, exist_ok=True)
    subprocess.run(['git', 'init', '-q', '-b', 'main', str(out)], check=True)
    fi = subprocess.Popen(['git', '-C', str(out), 'fast-import', '--quiet', '--done', f'--export-marks={out / ".git" / "marks"}',
                          '--big-file-threshold=64m'], stdin=subprocess.PIPE)
    w = fi.stdin.write
    overlay, dindex, checkpoints = {}, [], []
    mark = raw = clamp = miss = by_pub = 0
    first = last = None
    for r in recs:
        day, path, body, author, email, msg, rows, refs, m = render(r, res, ver)
        if day > a.today:
            continue
        first = first or day
        last = day
        miss += m
        by_pub += 0 if r.get('decided') else 1
        dindex += [x + '\t' + path for x in refs]
        raw += len(body)
        if date.fromisoformat(day).year < 1970:
            clamp += 1
        ts = stamp(day, clamp)
        mark += 1
        w(b'commit refs/heads/main\nmark :%d\n' % mark)
        w(b'author %s <%s> %d -0300\ncommitter %s %d -0300\n' % (author.encode('utf-8'), email.encode(), ts, COMMITTER, ts))
        w(b'data %d\n%s\n' % (len(msg), msg))
        w(b'M 100644 inline %s\ndata %d\n%s\n' % (path.encode('utf-8'), len(body), body))
        if mark % a.chunk_commits == 0:
            checkpoints.append(mark)
        for p, row in rows:
            overlay.setdefault(p, []).append(row)
    docs = {}
    for p, rows in overlay.items():
        rows.sort(key=lambda x: (x['decided'], x['citation'], x['decision']))
        docs[f'judgments/{LAW_CORPUS}/{p[:-3]}.jsonl'] = ''.join(json.dumps(x, ensure_ascii=False, sort_keys=True) + '\n' for x in rows)
    docs['decision-index.tsv'] = 'reference' + chr(9) + 'path' + chr(10) + ''.join(x + chr(10) for x in sorted(set(dindex)))
    n_refs = sum(len(v) for v in overlay.values())
    docs.update(doc_files(a.group, mark, by_pub, first, last, n_refs, miss, a.today, a.fetched))
    for f in ('fetch.py', 'parse.py', 'build.py', 'br_index.py'):
        docs[f'tools/{f}'] = (HERE / f).read_text(encoding='utf-8')
    ts = int(datetime.fromisoformat(a.today + 'T12:00:00-03:00').timestamp())
    msg = f'Documentation: README, REPRODUCE, corpus.json, decision index and the judgment overlay ({n_refs} citations)\n'.encode()
    w(b'commit refs/heads/main\nauthor Lexifina <corpus@lexifina.com> %d -0300\ncommitter %s %d -0300\n' % (ts, COMMITTER, ts))
    w(b'data %d\n%s\n' % (len(msg), msg))
    for p in sorted(docs):
        b = docs[p].encode('utf-8')
        w(b'M 100644 inline %s\ndata %d\n%s\n' % (p.encode('utf-8'), len(b), b))
    w(b'done\n')
    fi.stdin.close()
    if fi.wait():
        raise SystemExit('fast-import failed')
    marks = dict(l.split() for l in (out / '.git' / 'marks').read_text().splitlines())
    (out / '.git' / 'push-checkpoints').write_text(''.join(marks[f':{m}'] + '\n' for m in checkpoints))
    print(json.dumps({'group': a.group, 'decisions': mark, 'by_published_day': by_pub, 'overlay_rows': n_refs, 'unlinked': miss,
                      'regex_timeouts': res.timeouts, 'raw_gb': round(raw / 1e9, 2), 'checkpoints': len(checkpoints),
                      'first': first, 'last': last}), flush=True)


if __name__ == '__main__':
    main()
