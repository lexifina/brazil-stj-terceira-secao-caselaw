"""brazil-law index for the overlay: every act folder by its kind and number (LEI 10406 -> codigo-civil, DEL 2848 ->
codigo-penal, LCP 101 -> lei-complementar-...), the short names courts write (CF, CC, CPC, CP, CPP, CLT, CDC, CTN, ECA
...) mapped to folders that exist, and every article file the repo has ever held keyed by its number. Writes
br_index.json.

  python br_index.py <brazil-law clone (bare is fine)> [ref]

Keys: kind is LEI, LCP (Lei Complementar), DEL (Decreto-Lei), DEC (Decreto), CF; the number has no dots or leading
zeros. Article keys: art-0186.md -> '186', art-010-a.md -> '10-a', adct-art-001.md -> 'adct:1'."""
import json
import re
import subprocess
import sys
from pathlib import Path

repo = sys.argv[1]
ref = sys.argv[2] if len(sys.argv) > 2 else 'main'
KIND = {'Lei Complementar': 'LCP', 'Lei': 'LEI', 'Decreto-Lei': 'DEL', 'Decreto': 'DEC'}
# short names as courts write them (normalised: upper case, no spaces or dots; the year suffix kept) -> folder
ABBR = {
    'CF': 'constituicao', 'CF88': 'constituicao', 'CF/88': 'constituicao', 'CRFB': 'constituicao', 'CRFB/88': 'constituicao',
    'CONSTITUICAOFEDERAL': 'constituicao', 'CONSTITUICAODAREPUBLICA': 'constituicao',
    'CC': 'codigo-civil', 'CC/02': 'codigo-civil', 'CC/2002': 'codigo-civil', 'CODIGOCIVIL': 'codigo-civil',
    'CC/16': 'codigo-civil-de-1916', 'CC/1916': 'codigo-civil-de-1916',
    'CPC': 'codigo-de-processo-civil', 'CPC/15': 'codigo-de-processo-civil', 'CPC/2015': 'codigo-de-processo-civil',
    'NCPC': 'codigo-de-processo-civil', 'CODIGODEPROCESSOCIVIL': 'codigo-de-processo-civil',
    'CPC/73': 'codigo-de-processo-civil-de-1973', 'CPC/1973': 'codigo-de-processo-civil-de-1973',
    'CP': 'codigo-penal', 'CODIGOPENAL': 'codigo-penal', 'CPP': 'codigo-de-processo-penal', 'CODIGODEPROCESSOPENAL': 'codigo-de-processo-penal',
    'CLT': 'clt', 'CDC': 'codigo-de-defesa-do-consumidor', 'CODIGODEDEFESADOCONSUMIDOR': 'codigo-de-defesa-do-consumidor',
    'CTN': 'codigo-tributario-nacional', 'CODIGOTRIBUTARIONACIONAL': 'codigo-tributario-nacional',
    'ECA': 'estatuto-da-crianca-e-do-adolescente', 'CTB': 'codigo-de-transito-brasileiro', 'CE': 'codigo-eleitoral',
    'CPM': 'decreto-lei-1001-de-1969', 'CBA': 'codigo-brasileiro-de-aeronautica', 'LEP': 'lei-de-execucao-penal',
    'LINDB': 'lindb', 'LICC': 'lindb', 'LRF': 'lei-de-recuperacao-e-falencia', 'LGPD': 'lgpd', 'CCOM': 'codigo-comercial',
    'ADCT': 'constituicao',
}


def art_key(stem):
    """'art-0186' -> '186'; 'art-010-a' -> '10-a'; 'adct-art-001' -> 'adct:1'."""
    adct = stem.startswith('adct-')
    stem = stem[5:] if adct else stem
    if not stem.startswith('art-'):
        return None
    parts = [re.sub(r'^0+(?=\d)', '', p) for p in stem[4:].split('-') if p]
    k = '-'.join(parts).lower()
    return ('adct:' + k) if adct else k


def git(*a):
    return subprocess.run(['git', '-C', repo, *a], capture_output=True).stdout


acts = json.loads(git('show', f'{ref}:data/versions.json'))['acts']
by_num, shorts = {}, {}
for x in acts:
    m = re.search(r'\((Lei Complementar|Lei|Decreto-Lei|Decreto)\s+n[ºo°.]?\s*([\d.]+)\s*,\s*de\s+[^)]*?(\d{4})\)', x['title'])
    if m:
        num = str(int(m.group(2).replace('.', '')))
        by_num.setdefault(f'{KIND[m.group(1)]}/{num}/{m.group(3)}', x['slug'])
        by_num.setdefault(f'{KIND[m.group(1)]}/{num}', x['slug'])  # number alone: first act of that number (dates disambiguate above)
    s = re.sub(r'[\s.]', '', x.get('short') or '').upper()
    if s and not re.match(r'^(L|DL|LC|D)\d', s):
        shorts.setdefault(s, x['slug'])
head = git('ls-tree', '-r', '--name-only', ref).decode('utf-8').split('\n')
ever = set(git('log', ref, '--format=', '--name-only', '--no-renames').decode('utf-8').split('\n')) | set(head)
arts = {}
for p in ever:
    m = re.match(r'([^/]+)/((?:adct-)?art-[^/]+)\.md$', p)
    if m:
        k = art_key(m.group(2))
        if k:
            arts.setdefault(m.group(1), {})[k] = p
lindb = by_num.get('DEL/4657/1942')
if lindb:
    ABBR.update({'LINDB': lindb, 'LICC': lindb})
abbr = {k: v for k, v in ABBR.items() if v in arts}  # the repo's own short names (L7289, LLC ...) are not court usage
json.dump({'num': by_num, 'arts': arts, 'abbr': abbr}, open(Path(__file__).with_name('br_index.json'), 'w', encoding='utf-8'),
          ensure_ascii=False)
print(len(by_num), 'act keys;', sum(len(v) for v in arts.values()), 'article files (ever);', len(abbr), 'abbreviations; missing:',
      sorted(k for k, v in ABBR.items() if v not in arts))
print('LEI/10406 ->', by_num.get('LEI/10406'), '; DEL/2848 ->', by_num.get('DEL/2848'), '; CC 186 ->',
      arts.get('codigo-civil', {}).get('186'), '; CF 5 ->', arts.get('constituicao', {}).get('5'))
