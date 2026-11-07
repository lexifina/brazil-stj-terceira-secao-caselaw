# Brazilian case law: Superior Tribunal de Justiça, the Terceira Seção

Part of [lexifina/global-law](https://github.com/lexifina/global-law), one git history for every country's law: this is the case law of the Superior Tribunal de Justiça (the Terceira Seção), Brazil, which global-law reads at `brazil/stj-terceira-secao/caselaw/`.

Every acórdão of the STJ's criminal law: the 5th and 6th Turmas and the 3rd Section that the STJ's open-data portal publishes with its full text, as a git history: one file per
acórdão, one commit per acórdão, dated the day it was decided where its text says so (66,171), else the day it was
published in the Diário da Justiça (117,470). 183,641 acórdãos from 2021-02-01 to 2026-09-24, as the portal held them on 2026-11-07.

## Questions as git commands

| Question | Command |
|---|---|
| An acórdão | `cat decisions/<year>/<class>/<Class>-<number>-<document>.md` (from 2023: `decisions/<year>/<month>/<day>/<Class>-<number>-<document>.md`) |
| By process | `grep -P '^REsp 1.772.086\t' decision-index.tsv` · `git log --grep='^Docket: REsp 1.772.086$' --stat` |
| By registration number | `grep -P '^201802644066\t' decision-index.tsv` |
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
2003. 646,476 are linked.

## Source and licence
The acórdãos come from the STJ's open-data portal, dataset "Íntegras de Decisões Terminativas e Acórdãos do Diário da
Justiça" (https://dadosabertos.web.stj.jus.br/dataset/integras-de-decisoes-terminativas-e-acordaos-do-diario-da-justica),
which the STJ publishes under the Creative Commons Attribution licence (CC BY). Credit: Superior Tribunal de Justiça (STJ), Portal de Dados Abertos, licensed under Creative Commons Attribution (CC BY). Court decisions are
also excluded from copyright in Brazil (Lei 9.610/1998, art. 8, IV). Texts are as the STJ publishes them; cases under
judicial secrecy are not published. Use is also under the STJ's terms of use for its open data (Termo de Uso - Dados
Abertos, https://bdjur.stj.jus.br/jspui/bitstream/2011/179190/Termo%20de%20Uso%20-%20Dados%20Abertos.pdf), accepted for Lexifina, which ask that the source be named. The arrangement of this repository is dedicated to the public domain under CC0 1.0.

## What it does not show
The STJ's monocratic decisions (they are in the brazil-stj-monocraticas-* repos), acórdãos published before January 2021
(the portal's separate 2008-2020 dataset is not fetched: about 12 hours at its 10 s crawl delay), the months February to April 2022 (the portal has their metadata but no texts), acórdãos whose text the
portal's daily file lacks, and links to acts brazil-law does not yet hold
(counted in unresolved.csv).
