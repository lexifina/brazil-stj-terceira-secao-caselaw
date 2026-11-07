"""Stage 1: the STJ íntegras (metadadosAAAAMMDD.json + the day's text zip) -> per-group gzip JSONL parts.

  python parse.py <cache dir> <out dir> [--workers 20] [--delete-raw]

Every decision of a metadata file is joined to its text (<SeqDocumento>.txt in the day's zip; a decision whose text the
zip lacks is counted, not written). The text is turned from the portal's <br>-separated HTML into plain lines. The
decision day is read from the text: an acórdão's session ("Sessão Virtual de 24/09/2026 a 01/10/2026", "Brasília, 15 de
setembro de 2026 (data do julgamento)"), a monocratic decision's closing "Brasília, 1º de outubro de 2026"; where the text
gives none, the record keeps only the publication day (DJe/DJEN), and says so (date_basis 'published').

Only acórdãos (the judgments of a chamber) are kept unless --with-monocratic: the monocratic decisions are three times
as many and do not fit the disk budget of this build; they are counted in stats.json.

Groups (one repo each) are the STJ's sections, by the chamber an acórdão names ("acordam os Ministros da SEGUNDA TURMA"):
1st and 2nd Turma and the 1st Seção are public law (stj-primeira-secao), 3rd/4th and the 2nd Seção private law
(stj-segunda-secao), 5th/6th and the 3rd Seção criminal law (stj-terceira-secao); the Corte Especial and the
Presidency are stj-corte-especial. A monocratic decision goes to the chamber its minister sat in that month (by the
minister's acórdãos), else the nearest month, else by class (HC/RHC criminal), else stj-corte-especial.

With --delete-raw the day's raw files are replaced by an empty <name>.parsed marker once parsed (fetch.py skips them)."""
from __future__ import annotations

import argparse
import gzip
import html
import json
import re
import unicodedata
import zipfile
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

MONTHS = {'janeiro': 1, 'fevereiro': 2, 'marco': 3, 'março': 3, 'abril': 4, 'maio': 5, 'junho': 6, 'julho': 7, 'agosto': 8,
          'setembro': 9, 'outubro': 10, 'novembro': 11, 'dezembro': 12}
ORD = {'PRIMEIRA': 1, 'SEGUNDA': 2, 'TERCEIRA': 3, 'QUARTA': 4, 'QUINTA': 5, 'SEXTA': 6}
ORGAO = re.compile(r'(?:acordam|acordam\s+os|acorda\s+a)\b[^<\n]{0,80}?\b(?:d[ao]\s+)?(PRIMEIRA|SEGUNDA|TERCEIRA|QUARTA|QUINTA|SEXTA)\s+'
                   r'(TURMA|SE[ÇC][ÃA]O)|(?:acordam|acorda)\b[^<\n]{0,80}?\b(CORTE\s+ESPECIAL)', re.I)
SESSAO = re.compile(r'Sess[ãa]o\s+(?:Virtual\s+|Ordin[áa]ria\s+|Extraordin[áa]ria\s+|Presencial\s+|Telepresencial\s+)*'
                    r'(?:de|em|realizada\s+em|iniciada\s+em)\s+(\d{1,2})/(\d{1,2})/(\d{4})(?:\s+(?:a|até)\s+(\d{1,2})/(\d{1,2})/(\d{4}))?', re.I)
EXTENSO = re.compile(r'Bras[íi]lia\s*(?:\(DF\)|-DF|/DF|,\s*DF)?\s*,?\s*(\d{1,2})[ºo°]?\s+de\s+([a-zçA-ZÇ]+)\s+de\s+(\d{4})', re.I)
JULGADO = re.compile(r'(\d{1,2})\s+de\s+([a-zçA-ZÇ]+)\s+de\s+(\d{4})\s*\(?\s*data\s+do\s+julgamento', re.I)
TAG = re.compile(r'<[^>]+>')
BR = re.compile(r'<br\s*/?>|</p>|</div>|</li>|</tr>', re.I)
SEC_OF_TURMA = {1: 'stj-primeira-secao', 2: 'stj-primeira-secao', 3: 'stj-segunda-secao', 4: 'stj-segunda-secao',
                5: 'stj-terceira-secao', 6: 'stj-terceira-secao'}
SEC_OF_SECAO = {1: 'stj-primeira-secao', 2: 'stj-segunda-secao', 3: 'stj-terceira-secao'}
CRIMINAL = {'HC', 'RHC', 'APn', 'AP', 'RvCr', 'CC_CRIM', 'HD_CRIM', 'Inq', 'Sd', 'QC', 'ExtrCr'}


def text_of(raw: str) -> str:
    t = html.unescape(TAG.sub('', BR.sub('\n', raw or '')))
    out, blank = [], False
    for l in (x.strip() for x in t.replace('\r\n', '\n').replace('\r', '\n').split('\n')):
        if not l:
            blank = bool(out)
            continue
        if blank:
            out.append('')
        out.append(re.sub(r'[ \t ]+', ' ', l))
        blank = False
    return '\n'.join(out)


def iso(d, m, y) -> str | None:
    try:
        return date(int(y), int(m), int(d)).isoformat()
    except ValueError:
        return None


def month_no(s: str) -> int | None:
    s = s.lower()
    return MONTHS.get(s) or MONTHS.get(unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode())


def decided_of(text: str, published: str) -> str | None:
    """The day the decision was taken, from its own text; None where the text gives none in the two years before it
    was published."""
    # Only the decision's own date: the session in the acórdão's opening paragraph ("acordam os Ministros ... em sessão
    # virtual de 05/09/2023 a 11/09/2023"), its "(data do julgamento)", or a closing "Brasília, 1º de outubro de 2026" in
    # the last lines; within 180 days before publication. Dates in quoted precedents ("julgado em 04/12/2013") are not it.
    lo = (date.fromisoformat(published) - timedelta(days=180)).isoformat()
    ok = lambda d: d and lo <= d <= published
    head = text[:1500]
    acordam = re.search(r'acorda(?:m)?\b', head, re.I)
    if acordam:
        para = head[acordam.start():].split('\n', 1)[0]
        for m in SESSAO.finditer(para):
            d = iso(m.group(4), m.group(5), m.group(6)) if m.group(4) else iso(m.group(1), m.group(2), m.group(3))
            if ok(d):
                return d
    for m in JULGADO.finditer(head):
        mo = month_no(m.group(2))
        d = mo and iso(m.group(1), mo, m.group(3))
        if ok(d):
            return d
    hits = []
    for m in EXTENSO.finditer(text[-400:]):  # the closing place and date of a monocratic decision
        mo = month_no(m.group(2))
        d = mo and iso(m.group(1), mo, m.group(3))
        if ok(d):
            hits.append(d)
    return hits[-1] if hits else None


def orgao_of(text: str) -> str | None:
    m = ORGAO.search(text[:4000])
    if not m:
        return None
    if m.group(3):
        return 'Corte Especial'
    n = ORD[m.group(1).upper()]
    return f'{n}ª Turma' if m.group(2).upper() == 'TURMA' else f'{n}ª Seção'


def group_of_orgao(o: str | None) -> str | None:
    if not o:
        return None
    if o == 'Corte Especial':
        return 'stj-corte-especial'
    n = int(o[0])
    return SEC_OF_TURMA[n] if 'Turma' in o else SEC_OF_SECAO.get(n)


def day_files(ds_dir: Path) -> dict:
    """day (AAAAMMDD or AAAAMM) -> {'meta': [paths], 'zips': [paths]}"""
    out = defaultdict(lambda: {'meta': [], 'zips': []})
    for p in ds_dir.iterdir():
        m = re.fullmatch(r'(metadados|textos)?(\d{6,8})\.(json|zip)', p.name)
        if m:
            out[m.group(2)]['meta' if m.group(3) == 'json' else 'zips'].append(str(p))
    return out


def one(day: str, files: dict, out: str, dataset: str, only_acordaos: bool = True) -> dict:
    texts = {}
    for z in files['zips']:
        try:
            with zipfile.ZipFile(z) as zf:
                for i in zf.infolist():
                    m = re.match(r'(?:.*/)?(\d+)\.txt$', i.filename)
                    if m:
                        texts[int(m.group(1))] = zf.read(i).decode('utf-8', 'replace')
        except zipfile.BadZipFile:
            pass
    rows, stats = [], Counter()
    for mf in files['meta']:
        try:
            meta = json.load(open(mf, encoding='utf-8'))
        except ValueError:
            stats['bad_meta'] += 1
            continue
        for x in meta:
            seq = x.get('SeqDocumento') or x.get('seqDocumento')
            raw = texts.pop(int(seq), None) if seq else None
            tipo = (x.get('tipoDocumento') or '').strip()
            if only_acordaos and not tipo.upper().startswith('AC'):
                stats['monocratic_not_kept' if raw else 'monocratic_no_text'] += 1
                continue
            if not raw:
                stats['no_text'] += 1
                continue
            text = text_of(raw)
            if not text:
                stats['empty_text'] += 1
                continue
            dp = x.get('dataPublicacao')
            if isinstance(dp, (int, float)) or (isinstance(dp, str) and dp.isdigit() and len(dp) > 8):  # ms since 1970
                pub = datetime.fromtimestamp(int(dp) / 1000, tz=timezone.utc).date().isoformat()  # midnight UTC of the day
            else:
                pub = (dp or '')[:10]
            if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', pub):
                stats['no_pub_date'] += 1
                continue
            dec = decided_of(text, pub)
            orgao = orgao_of(text) if tipo.startswith('AC') else None
            proc = re.sub(r'\s+', ' ', (x.get('processo') or '').strip())
            rows.append({'seq': int(seq), 'published': pub, 'decided': dec, 'tipo': tipo, 'registro': (x.get('numeroRegistro') or '').strip(),
                         'processo': proc, 'recurso': (x.get('recurso') or '').strip() or None,
                         'ministro': (x.get('NM_MINISTRO') or x.get('ministro') or '').strip() or None, 'teor': x.get('teor'),
                         'descricao': x.get('descricaoMonocratica'), 'assuntos': x.get('assuntos'), 'orgao': orgao,
                         'recebido': x.get('dataRecebimento'), 'distribuido': x.get('dataDistribuição') or x.get('dataDistribuicao'),
                         'dataset': dataset, 'text': text})
            stats['decided_from_text' if dec else 'published_only'] += 1
    stats['text_without_meta'] += len(texts)
    d = Path(out) / 'days'
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / f'{day}.part'
    with gzip.open(tmp, 'wt', encoding='utf-8', compresslevel=3) as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + '\n')
    tmp.replace(d / f'{day}.jsonl.gz')
    seats = Counter((r['ministro'], r['published'][:7], r['orgao']) for r in rows if r['orgao'] and r['ministro'])
    stats['decisions'] += len(rows)
    return {'day': day, 'stats': dict(stats), 'seats': [[*k, v] for k, v in seats.items()]}


def assign(seats: list) -> dict:
    """(minister, yyyy-mm) -> group, by the chamber of most of the minister's acórdãos that month."""
    c = defaultdict(Counter)
    for mn, month, orgao, n in seats:
        g = group_of_orgao(orgao)
        if g:
            c[(mn, month)][g] += n
    return {f'{k[0]}|{k[1]}': v.most_common(1)[0][0] for k, v in c.items()}


def group_for(r: dict, seat: dict, by_minister: dict) -> str:
    g = group_of_orgao(r.get('orgao'))
    if g:
        return g
    mn, month = r.get('ministro') or '', r['published'][:7]
    if f'{mn}|{month}' in seat:
        return seat[f'{mn}|{month}']
    near = by_minister.get(mn)
    if near:
        return min(near, key=lambda mg: abs((int(mg[0][:4]) * 12 + int(mg[0][5:7])) - (int(month[:4]) * 12 + int(month[5:7]))))[1]
    cls = (r.get('processo') or '').split(' ')[0]
    if cls in CRIMINAL:
        return 'stj-terceira-secao'
    return 'stj-corte-especial'


def split(out: Path, seat: dict):
    by_minister = defaultdict(list)
    for k, g in seat.items():
        mn, month = k.split('|')
        by_minister[mn].append((month, g))
    counts = Counter()
    for f in sorted((out / 'days').glob('*.jsonl.gz')):
        by = defaultdict(list)
        with gzip.open(f, 'rt', encoding='utf-8') as fh:
            for line in fh:
                r = json.loads(line)
                g = group_for(r, seat, by_minister)
                if not (r.get('tipo') or '').upper().startswith('AC'):  # monocratic decisions: their own groups (repos)
                    g = 'mono-' + g
                by[g].append(line)
        for g, lines in by.items():
            gd = out / g
            gd.mkdir(exist_ok=True)
            with gzip.open(gd / f.name, 'wt', encoding='utf-8', compresslevel=3) as fh:
                fh.writelines(lines)
            counts[g] += len(lines)
        f.unlink()
    return counts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cache'), ap.add_argument('out'), ap.add_argument('--workers', type=int, default=20)
    ap.add_argument('--delete-raw', action='store_true')
    ap.add_argument('--with-monocratic', action='store_true', help='keep monocratic decisions too (default: acórdãos only)')
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    jobs = []
    for ds_dir in sorted(p for p in Path(a.cache).iterdir() if p.is_dir()):
        for day, files in sorted(day_files(ds_dir).items()):
            # a day is parsed once both its metadata and its text zip are here (fetch.py may still be fetching)
            if files['meta'] and files['zips'] and not any(Path(p).with_suffix(Path(p).suffix + '.part').exists() for p in files['zips']):
                jobs.append((day, files, ds_dir.name))
    tot, seats = Counter(), []
    prev = out / 'seats.json'
    if prev.exists():  # seats from earlier runs (nightly), so a month seen before keeps its mapping
        seats = json.loads(prev.read_text(encoding='utf-8'))
    with ProcessPoolExecutor(a.workers) as ex:
        futs = [ex.submit(one, d, f, str(out), ds, not a.with_monocratic) for d, f, ds in jobs]
        for (day, files, ds), fu in zip(jobs, futs):
            r = fu.result()
            tot.update(r['stats'])
            seats += r['seats']
            if a.delete_raw:
                for p in files['meta'] + files['zips']:
                    Path(p).unlink(missing_ok=True)
                    Path(p + '.parsed').write_text('')
    merged = Counter()
    for mn, month, orgao, n in seats:
        merged[(mn, month, orgao)] += n
    seats = [[*k, v] for k, v in sorted(merged.items())]
    prev.write_text(json.dumps(seats, ensure_ascii=False), encoding='utf-8')
    counts = split(out, assign(seats))
    tot.update({f'group:{g}': n for g, n in counts.items()})
    old = json.loads((out / 'stats.json').read_text(encoding='utf-8')) if (out / 'stats.json').exists() else {}
    tot.update(old)
    (out / 'stats.json').write_text(json.dumps(tot, indent=1, ensure_ascii=False), encoding='utf-8')
    print(json.dumps(dict(sorted(tot.items())), ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
