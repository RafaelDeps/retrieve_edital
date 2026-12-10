"""
Testes dos sinais de saúde dos fluxos (INF-04).

O que está sendo protegido: a diferença entre "o portal não publicou nada" e
"o source parou de funcionar". As duas situações eram reportadas como
`Sucesso, delta 0`.
"""

from src.flow_health import (
    FLOW_STATS_PREFIX,
    FlowStats,
    emit_flow_stats,
    parse_flow_stats,
    warn_on_redirect,
)


class TestEmitAndParseFlowStats:
    def test_emit_prints_machine_readable_line(self, capsys):
        emit_flow_stats(raw_count=36, new_count=5)
        assert capsys.readouterr().out.strip() == f"{FLOW_STATS_PREFIX} raw=36 new=5"

    def test_emit_without_new_count(self, capsys):
        emit_flow_stats(raw_count=0)
        assert capsys.readouterr().out.strip() == f"{FLOW_STATS_PREFIX} raw=0"

    def test_parse_reads_counts_from_noisy_output(self):
        output = (
            "INFO Starting flow...\n"
            f"{FLOW_STATS_PREFIX} raw=36 new=5\n"
            "INFO Pipeline completed successfully.\n"
        )
        assert parse_flow_stats(output) == FlowStats(raw_count=36, new_count=5)

    def test_parse_keeps_the_last_occurrence(self):
        output = f"{FLOW_STATS_PREFIX} raw=0\n{FLOW_STATS_PREFIX} raw=36 new=5\n"
        assert parse_flow_stats(output) == FlowStats(raw_count=36, new_count=5)

    def test_parse_returns_none_for_uninstrumented_flow(self):
        assert parse_flow_stats("INFO nothing to report") is None
        assert parse_flow_stats("") is None

    def test_source_returned_nothing_flags_broken_scraper(self):
        assert FlowStats(raw_count=0, new_count=0).source_returned_nothing is True
        assert FlowStats(raw_count=36, new_count=0).source_returned_nothing is False


class TestWarnOnRedirect:
    def test_detects_the_finep_style_outage(self, caplog):
        redirected = warn_on_redirect(
            "http://www.finep.gov.br/chamadas-publicas/chamadaspublicas?situacao=aberta",
            "https://www.finep.gov.br/oportunidades",
        )
        assert redirected is True
        assert "redirecionou" in caplog.text

    def test_ignores_cosmetic_differences(self):
        assert (
            warn_on_redirect(
                "http://www.gov.br/cnpq/pt-br/chamadas/",
                "https://gov.br/cnpq/pt-br/chamadas",
            )
            is False
        )

    def test_ignores_missing_urls(self):
        assert warn_on_redirect("", "https://example.org") is False
        assert warn_on_redirect("https://example.org", "") is False


class TestStatsEmittedWhenEverythingIsRejected:
    """
    O PROEX/IFES devolveu 7 itens e publicou 0 — todos com prazo encerrado — e não
    emitiu estatística alguma: `emit_flow_stats` estava dentro do
    `if valid_domains:`. Sem o sinal, o runner cai no proxy de sequência e pode
    acusar de quebrada uma origem que respondeu normalmente.
    """

    def test_every_flow_emits_outside_the_valid_domains_branch(self):
        """
        A emissão mora no roteiro comum (`src/flows/common.py`, spec 007) e no
        Horizon: nos dois, fora de qualquer `if` (quatro espaços = corpo da função).
        """
        import pathlib
        import re

        for caminho in (
            pathlib.Path("src/flows/common.py"),
            pathlib.Path("src/flows/ingest_horizon_flow.py"),
        ):
            fonte = caminho.read_text(encoding="utf-8")
            emissao = re.search(
                r"^(\s*)emit_flow_stats\(\s*raw_count=listing_count,\s*new_count=(?!0\b)",
                fonte,
                re.M,
            )
            assert emissao, f"{caminho.name} não emite estatísticas antes do sink"
            assert len(emissao.group(1)) == 4, (
                f"{caminho.name} emite dentro de um bloco condicional: "
                "itens todos rejeitados não gerariam sinal"
            )


class TestDeferredItems:
    """Itens adiados por falta de IA (spec 004): campo opcional na linha de estatísticas."""

    def test_emit_includes_deferred_only_when_positive(self, capsys):
        emit_flow_stats(raw_count=10, new_count=2, deferred_count=3)
        emit_flow_stats(raw_count=10, new_count=2, deferred_count=0)
        linhas = capsys.readouterr().out.strip().splitlines()
        assert linhas == [
            f"{FLOW_STATS_PREFIX} raw=10 new=2 deferred=3",
            f"{FLOW_STATS_PREFIX} raw=10 new=2",
        ]

    def test_parse_reads_deferred(self):
        stats = parse_flow_stats(f"{FLOW_STATS_PREFIX} raw=10 new=2 deferred=3")
        assert stats == FlowStats(raw_count=10, new_count=2, deferred_count=3)

    def test_old_lines_have_zero_deferred(self):
        assert parse_flow_stats(f"{FLOW_STATS_PREFIX} raw=10 new=2").deferred_count == 0


class TestHorizonChangeCounts:
    """Contagens da releitura do Horizon (spec 005): campos opcionais."""

    def test_emit_and_parse_change_counts(self, capsys):
        emit_flow_stats(
            raw_count=339, new_count=6, created=6, updated=41, unchanged=290, closed=2,
            closing_blocked=True,
        )
        line = capsys.readouterr().out.strip()
        assert line == (
            f"{FLOW_STATS_PREFIX} raw=339 new=6 created=6 updated=41 unchanged=290 closed=2"
            " closing_blocked=1"
        )
        assert parse_flow_stats(line) == FlowStats(
            raw_count=339, new_count=6, created=6, updated=41, unchanged=290, closed=2,
            closing_blocked=True,
        )

    def test_lines_without_counts_keep_defaults(self):
        stats = parse_flow_stats(f"{FLOW_STATS_PREFIX} raw=10 new=2 deferred=1")
        assert stats.created is None and stats.closing_blocked is False


class TestCommunitySourcesFields:
    """Campos da spec 015, sempre no fim da linha."""

    def test_round_trip_with_new_fields(self, capsys):
        emit_flow_stats(
            raw_count=12, new_count=3, deferred_count=1, visual_reads=2,
            sources_failed="www.ufmg.br:rede,prppg.ufes.br:vazia",
            sources_disabled="fapemig.br", deferred_by_cap=7,
        )
        line = capsys.readouterr().out.strip()
        assert line == (
            f"{FLOW_STATS_PREFIX} raw=12 new=3 deferred=1 leitura_visual=2"
            " fontes_falha=www.ufmg.br:rede,prppg.ufes.br:vazia"
            " fontes_desativadas=fapemig.br adiados_teto=7"
        )
        assert parse_flow_stats(line) == FlowStats(
            raw_count=12, new_count=3, deferred_count=1, visual_reads=2,
            sources_failed="www.ufmg.br:rede,prppg.ufes.br:vazia",
            sources_disabled="fapemig.br", deferred_by_cap=7,
        )

    def test_without_new_fields_nothing_changes(self, capsys):
        emit_flow_stats(raw_count=5, new_count=1)
        assert capsys.readouterr().out.strip() == f"{FLOW_STATS_PREFIX} raw=5 new=1"

    def test_old_line_is_read_the_same(self):
        line = f"{FLOW_STATS_PREFIX} raw=8 new=2 errors=1 error_types=ValueError:1 network=jina jina_pages=3"
        stats = parse_flow_stats(line)
        assert stats == FlowStats(
            raw_count=8, new_count=2, errors=1, error_types="ValueError:1", network="jina", jina_pages=3
        )
        assert (stats.sources_failed, stats.sources_disabled, stats.deferred_by_cap) == ("", "", 0)

    def test_only_deferred_by_cap(self):
        stats = parse_flow_stats(f"{FLOW_STATS_PREFIX} raw=0 new=0 adiados_teto=4")
        assert stats.deferred_by_cap == 4 and stats.sources_failed == ""
