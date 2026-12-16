# Fixtures da spec 017 (duplicatas e editais relacionados)

Acervo de teste copiado de `data/output/` e `data/arquivo/` em 16/12/2026, sem alteração do conteúdo.
Cada arquivo tem o nome que o sink dá ao edital (assim a regravação pela fonte própria cai no mesmo
arquivo). Nome curto usado nos cenários → arquivo:

| Nome curto | Origem | Por quê |
|---------|--------|---------|
| `cnpq_38` | CNPq, "CHAMADA CNPQ Nº 38/2026 …" | forma "CHAMADA <ÓRGÃO> Nº n/aaaa" |
| `capes_22` | CAPES, "EDITAL Nº 22/2026 - … (PDSE)" | forma "EDITAL Nº n/aaaa", órgão só no campo |
| `conif_11` | CONIF, "EDITAL CONIF/DIRINTER Nº 11, DE 3 DE DEZEMBRO DE 2026 …" | número com data por extenso |
| `cnpq_capes_30` | CNPq, "CHAMADA CNPQ/CAPES Nº 30/2026 …" | dois órgãos no nome |
| `finep_startups` | FINEP, "PROGRAMA DE INVESTIMENTO EM STARTUPS INOVADORAS 2ª RODADA" | sem número, sem prazo |
| `fapes_28` | FAPES, "EDITAL FAPES Nº 28/2026 – ELAS INOVAM" | travessão no nome |
| `horizon_arquivado` (em `acervo/arquivo/`) | Horizon, "ACCESSIBLE AND AVAILABLE TRAVEL FACILITATION" (arquivado) | edital encerrado no arquivo |

`ufes_edital_3_2026` (`edital_nº_32026_-_apoio_a_grupos_de_pesquisa.json`) é sintético: edital de universidade publicado por uma fonte da
comunidade ("EDITAL Nº 3/2026", UFES, prazo 2027-03-10), original das alterações dos cenários da US2.
