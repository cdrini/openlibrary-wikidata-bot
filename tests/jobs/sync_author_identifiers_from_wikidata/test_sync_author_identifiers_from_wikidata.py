"""
Tests for the sync_author_identifiers_from_wikidata job, replaying real rows of
the Wikidata dump and real Open Library authors (see record_fixtures.py for
what each Wikidata item exercises, and conftest.py for how the job is run).

Tests marked CURRENT BEHAVIOUR pin down what the job does today where that
looks wrong, so a fix shows up as a deliberate test change.
"""
import csv
import logging
from pathlib import Path

import pytest

READ_ONLY_OL_FIELDS = {'revision', 'latest_revision', 'created', 'last_modified'}
SAVE_COMMENT = '[sync_author_identifiers_with_wikidata] add wikidata remote identifiers'


def get_saved_authors_by_olid(puts):
    """Return {olid: saved body} for the captured OL PUTs."""
    return {p['path'].split('/')[-1].removesuffix('.json'): p['body'] for p in puts}


def read_problems(path: Path) -> list:
    """Return the problem rows the job wrote, without the header it writes at import."""
    if not path.exists():
        return []
    with open(path, newline='', encoding='utf-8') as f:
        return list(csv.reader(f))


def set_p648(item: dict, *values: str) -> None:
    """Replace the item's P648 (Open Library ID) statements with ones holding these values."""
    template = item['statements']['P648'][0]
    item['statements']['P648'] = [
        {**template, 'value': {**template['value'], 'content': value}} for value in values
    ]


def get_author(job, olid):
    """Fetch an author the way the job does (needs ol_server)."""
    return job.OpenLibrary().Author.get(olid)


def test_validate_wikidata_key_accepts_matching_statement(job, dump_rows):
    statement = dump_rows['Q30174484']['item']['statements']['P648'][0]
    assert job.validate_wikidata_key(statement, 'P648')
    assert not job.validate_wikidata_key(statement, 'P214')


# The dump rows recorded hold no statement lacking these keys; the broken
# shapes are built from a real P648 statement. 'somevalue'/'novalue' are how
# Wikidata's REST format writes an unknown or absent value.
@pytest.mark.parametrize('break_statement', [
    lambda s: s.pop('property'),
    lambda s: s['property'].pop('id'),
    lambda s: s.pop('value'),
    lambda s: s.update(value={'type': 'somevalue'}),
    lambda s: s.update(value={'type': 'novalue'}),
])
def test_validate_wikidata_key_rejects_incomplete_statement(job, dump_rows, break_statement):
    statement = dump_rows['Q30174484']['item']['statements']['P648'][0]
    break_statement(statement)
    assert not job.validate_wikidata_key(statement, 'P648')


def test_merge_remote_ids_adds_missing_and_keeps_existing(job, ol_server, problems_csv):
    author = get_author(job, 'OL1033063A')
    incoming = {'viaf': '59117742', 'imdb': 'nm4756937'}

    assert job.merge_remote_ids(author, incoming, 'Q1342895') == ({
        'viaf': '59117742',
        'isni': '0000000063057865',
        'lc_naf': 'nr96044171',
        'opac_sbn': 'CFIV121643',
        'imdb': 'nm4756937',
    }, 0)
    assert read_problems(problems_csv) == []


def test_merge_remote_ids_with_nothing_incoming(job, ol_server):
    # CURRENT BEHAVIOUR: the docstring promises (author.remote_ids, -1) for
    # empty incoming IDs; the code returns them with 0 conflicts.
    author = get_author(job, 'OL10649806A')
    assert job.merge_remote_ids(author, {}, 'Q30174484') == ({'wikidata': 'Q30174484'}, 0)


def test_merge_remote_ids_for_author_without_any(job, ol_server, ol_responses):
    # Every recorded author has some remote_ids; this one is built from a real
    # author with them removed.
    del ol_responses['/authors/OL10649806A.json']['remote_ids']
    author = get_author(job, 'OL10649806A')
    assert job.merge_remote_ids(author, {'viaf': '53649752'}, 'Q30174484') == ({'viaf': '53649752'}, 0)


def test_merge_remote_ids_adds_wikidata_key(job, ol_server):
    author = get_author(job, 'OL1033063A')
    merged, conflicts = job.merge_remote_ids(author, {'wikidata': 'Q1342895'}, 'Q1342895')
    assert merged['wikidata'] == 'Q1342895'
    assert conflicts == 0


def test_merge_remote_ids_reports_conflicting_wikidata_key(job, ol_server, problems_csv):
    # OL1007046A lists Q108838306.
    author = get_author(job, 'OL1007046A')
    merged, conflicts = job.merge_remote_ids(author, {'wikidata': 'Q103405041'}, 'Q103405041')
    assert (merged, conflicts) == ({'wikidata': 'Q108838306'}, 1)
    assert [row[3:5] for row in read_problems(problems_csv)] == [
        ['openlibrary_wikidata_remote_id_collision', 'wikidata'],
    ]


def test_merge_remote_ids_conflict_keeps_ol_ids_and_reports(job, ol_server, problems_csv):
    author = get_author(job, 'OL1063180A')
    incoming = {'viaf': '9343149068556465730006', 'isni': '0000000036603218', 'lc_naf': 'n2006052500'}

    merged, conflicts = job.merge_remote_ids(author, incoming, 'Q17380372')

    assert conflicts == 1
    assert merged == {'viaf': '65898364', 'wikidata': 'Q17380372', 'isni': '0000000036603218'}
    assert read_problems(problems_csv) == [[
        'Q17380372', 'OL1063180A', 'William Langford',
        'openlibrary_wikidata_remote_id_collision', 'viaf',
        '{"ol": "65898364", "wd": "9343149068556465730006"}',
    ]]


def test_adds_new_identifier_to_author(job, run_job, ol_server, problems_csv):
    run_job('Q30174484')

    assert [p['path'] for p in ol_server] == ['/authors/OL10649806A.json']
    saved = ol_server[0]['body']
    assert saved['remote_ids'] == {'wikidata': 'Q30174484', 'viaf': '53649752'}
    assert saved['_comment'] == SAVE_COMMENT
    assert read_problems(problems_csv) == []


def test_saved_author_keeps_its_existing_data(job, run_job, ol_server, ol_responses):
    run_job('Q1342895')

    original = ol_responses['/authors/OL1033063A.json']
    saved = get_saved_authors_by_olid(ol_server)['OL1033063A']
    for field, value in original.items():
        if field not in READ_ONLY_OL_FIELDS | {'remote_ids'}:
            assert saved.get(field) == value, field


def test_wikidata_qid_is_added_to_author(job, run_job, ol_server):
    # OL1033063A has no wikidata remote ID.
    run_job('Q1342895')

    saved = get_saved_authors_by_olid(ol_server)['OL1033063A']
    assert saved['remote_ids'] == {
        'viaf': '59117742',
        'isni': '0000000063057865',
        'lc_naf': 'nr96044171',
        'opac_sbn': 'CFIV121643',
        'imdb': 'nm4756937',
        'wikidata': 'Q1342895',
    }


def test_author_listing_another_qid_is_reported_not_saved(job, run_job, ol_server, problems_csv):
    # OL1007046A lists Q108838306, yet Q103405041 claims it.
    run_job('Q103405041')

    assert ol_server == []
    assert read_problems(problems_csv) == [[
        'Q103405041', 'OL1007046A', get_author(job, 'OL1007046A').name,
        'openlibrary_wikidata_remote_id_collision', 'wikidata',
        '{"ol": "Q108838306", "wd": "Q103405041"}',
    ]]


def test_author_with_nothing_new_isnt_saved(job, run_job, ol_server, problems_csv, caplog):
    # OL103823A already has every ID Q2773193 has.
    with caplog.at_level(logging.INFO, logger=job.logger.name):
        run_job('Q2773193')

    assert ol_server == []
    assert 'new remote_ids' not in caplog.text
    assert read_problems(problems_csv) == []


def test_conflicting_identifier_skips_author(job, run_job, ol_server, problems_csv):
    # OL and Wikidata disagree on VIAF; the new LC NAF ID isn't saved either.
    run_job('Q17380372')

    assert ol_server == []
    assert read_problems(problems_csv) == [[
        'Q17380372', 'OL1063180A', 'William Langford',
        'openlibrary_wikidata_remote_id_collision', 'viaf',
        '{"ol": "65898364", "wd": "9343149068556465730006"}',
    ]]


def test_multiple_wikidata_values_are_reported_not_merged(job, run_job, ol_server, ol_responses, problems_csv):
    # OL10817297A already has every other ID; its QID is removed so the
    # author has something to save.
    del ol_responses['/authors/OL10817297A.json']['remote_ids']['wikidata']

    run_job('Q25675725')

    assert read_problems(problems_csv) == [[
        'Q25675725', 'OL10817297A', 'Ioan Mattheu Garipa',
        'multiple_wikidata_remote_ids_for_one_author', 'viaf',
        '["10711065", "2649263", "313159474325127662766"]',
    ]]
    # The author is still saved, with its VIAF ID untouched.
    assert get_saved_authors_by_olid(ol_server)['OL10817297A']['remote_ids'] == {
        'viaf': '10711065',
        'wikidata': 'Q25675725',
        'bookbrainz': '298eab92-427d-4114-a93a-878b88a312f1',
    }


def test_row_matching_several_authors_is_reported_not_saved(job, run_job, ol_server, problems_csv):
    run_job('Q48977835')

    assert ol_server == []
    details = '["OL6314729A", "OL1051276A"]'
    assert read_problems(problems_csv) == [
        ['Q48977835', olid, 'Estevão Leitão de Carvalho',
         'multiple_openlibrary_authors_for_one_wikidata_row', 'ol_id', details]
        for olid in ['OL6314729A', 'OL1051276A']
    ]


def test_redirect_to_another_matched_author_counts_once(job, run_job, ol_server, problems_csv):
    # OL1184652A redirects to OL108038A, the row's other P648.
    run_job('Q5243006')

    saved = get_saved_authors_by_olid(ol_server)
    assert list(saved) == ['OL108038A']
    assert saved['OL108038A']['remote_ids']['lc_naf'] == 'n89265711'
    assert read_problems(problems_csv) == []


def test_redirect_chain_is_followed(job, run_job, ol_server, ol_responses, problems_csv):
    # OL6638628A -> OL6630423A -> OL1037926A, all three listed on Q16037615.
    # OL1037926A already has every ID; its QID is removed so the author has
    # something to save.
    del ol_responses['/authors/OL1037926A.json']['remote_ids']['wikidata']

    run_job('Q16037615')

    assert list(get_saved_authors_by_olid(ol_server)) == ['OL1037926A']
    assert read_problems(problems_csv) == []


def test_redirect_target_is_saved_instead(job, run_job, ol_server):
    # Q6139777's only P648, OL1023453A, redirects to OL11968931A.
    run_job('Q6139777')

    saved = get_saved_authors_by_olid(ol_server)
    assert list(saved) == ['OL11968931A']
    assert saved['OL11968931A']['remote_ids']['opac_sbn'] == 'SBNV108002'


def test_redirect_loop_is_skipped(job, run_job, ol_server, ol_responses, dump_rows, problems_csv):
    # No recorded redirect loops; built from the real chain by pointing
    # OL6630423A back at OL6638628A, which redirects to it.
    ol_responses['/authors/OL6630423A.json']['location'] = '/authors/OL6638628A'
    set_p648(dump_rows['Q16037615']['item'], 'OL6638628A')

    run_job('Q16037615', 'Q30174484')

    assert list(get_saved_authors_by_olid(ol_server)) == ['OL10649806A']
    assert read_problems(problems_csv) == []


def test_deleted_author_is_reported_not_saved(job, run_job, ol_server, ol_responses, problems_csv):
    # No recorded author is deleted; built from a real one.
    ol_responses['/authors/OL10649806A.json']['type'] = {'key': '/type/delete'}

    run_job('Q30174484', 'Q6139777')

    assert list(get_saved_authors_by_olid(ol_server)) == ['OL11968931A']
    assert read_problems(problems_csv) == [[
        'Q30174484', 'OL10649806A', 'Kalle Virtapohja',
        'openlibrary_author_not_type_author', 'type', '/type/delete',
    ]]


def test_deleted_redirect_target_is_reported_not_saved(job, run_job, ol_server, ol_responses, problems_csv):
    # Q6139777's only P648, OL1023453A, redirects to OL11968931A; built by
    # marking that real target deleted.
    target = ol_responses['/authors/OL11968931A.json']
    target['type'] = {'key': '/type/delete'}

    run_job('Q6139777')

    assert ol_server == []
    assert read_problems(problems_csv) == [[
        'Q6139777', 'OL11968931A', target['name'],
        'openlibrary_author_not_type_author', 'type', '/type/delete',
    ]]


def test_row_without_p648_is_skipped(job, run_job, ol_server, problems_csv):
    run_job('Q120804904')

    assert ol_server == []
    assert read_problems(problems_csv) == []


# The dump rows recorded hold only well-formed P648s; these are built from a
# real row. Values must be the bare author OLID.
@pytest.mark.parametrize('value', ['OL10649806M', '/authors/OL10649806A', 'ol10649806a', 'OL10649806A '])
def test_invalid_p648_is_ignored(job, run_job, ol_server, dump_rows, value):
    set_p648(dump_rows['Q30174484']['item'], value)
    run_job('Q30174484')

    assert ol_server == []


def test_valid_p648_is_used_next_to_an_invalid_one(job, run_job, ol_server, dump_rows):
    set_p648(dump_rows['Q30174484']['item'], 'OL10649806M', 'OL10649806A')
    run_job('Q30174484')

    assert list(get_saved_authors_by_olid(ol_server)) == ['OL10649806A']


def test_dry_run_saves_nothing_but_still_reports(job, run_job, ol_server, problems_csv, caplog):
    with caplog.at_level(logging.INFO, logger=job.logger.name):
        run_job('Q30174484', 'Q17380372', dry_run=True)

    assert ol_server == []
    assert [row[3] for row in read_problems(problems_csv)] == ['openlibrary_wikidata_remote_id_collision']
    assert "new remote_ids for OL10649806A: {'wikidata': 'Q30174484', 'viaf': '53649752'}" in caplog.text


def test_first_dump_row_is_synced(job, run_job, ol_server):
    # The dump the Jenkinsfile pipes in has no header line (the 2026-11-30 dump
    # starts with the Q327526 row).
    run_job('Q30174484', 'Q6139777')

    assert list(get_saved_authors_by_olid(ol_server)) == ['OL10649806A', 'OL11968931A']



def test_limit_stops_after_that_many_edited_authors(job, run_job, ol_server):
    # Q2773193's author has nothing new, so it doesn't count towards the limit.
    run_job('Q2773193', 'Q30174484', 'Q6139777', limit=1)

    assert list(get_saved_authors_by_olid(ol_server)) == ['OL10649806A']

MISSING_AUTHOR_PROBLEM = [
    'OL999999999A', '', 'openlibrary_author_fetch_failed', 'ol_id',
    '404 Client Error: Not Found for url: https://openlibrary.org/authors/OL999999999A.json',
]


def test_missing_ol_author_is_reported_and_run_continues(job, run_job, ol_server, dump_rows, problems_csv):
    # Built from a real row with an author ID that isn't recorded, which the
    # replay serves as a 404.
    set_p648(dump_rows['Q30174484']['item'], 'OL999999999A')

    run_job('Q30174484', 'Q6139777')

    assert list(get_saved_authors_by_olid(ol_server)) == ['OL11968931A']
    assert read_problems(problems_csv) == [['Q30174484', *MISSING_AUTHOR_PROBLEM]]


def test_found_author_is_synced_next_to_a_missing_one(job, run_job, ol_server, dump_rows, problems_csv):
    set_p648(dump_rows['Q30174484']['item'], 'OL999999999A', 'OL10649806A')

    run_job('Q30174484')

    assert list(get_saved_authors_by_olid(ol_server)) == ['OL10649806A']
    assert read_problems(problems_csv) == [['Q30174484', *MISSING_AUTHOR_PROBLEM]]


def test_redirect_to_missing_author_is_reported_and_run_continues(job, run_job, ol_server, ol_responses, problems_csv):
    # Q6139777's only P648, OL1023453A, redirects to OL11968931A; pointed at an
    # author ID that isn't recorded instead.
    ol_responses['/authors/OL1023453A.json']['location'] = '/authors/OL999999999A'

    run_job('Q6139777', 'Q30174484')

    assert list(get_saved_authors_by_olid(ol_server)) == ['OL10649806A']
    assert read_problems(problems_csv) == [['Q6139777', *MISSING_AUTHOR_PROBLEM]]


def test_unparseable_row_is_logged_and_skipped(job, run_job, ol_server, dump_rows, caplog):
    # Built by truncating a real row.
    dump_rows['Q30174484']['item'] = '{"id": "Q30174484", "statements": {'

    with caplog.at_level(logging.ERROR, logger=job.logger.name):
        run_job('Q30174484', 'Q6139777')

    [message] = [r.getMessage() for r in caplog.records if 'Error parsing wikidata JSON' in r.getMessage()]
    assert "on row ['Q30174484', " in message
    assert ' - Expecting property name enclosed in double quotes' in message
    assert list(get_saved_authors_by_olid(ol_server)) == ['OL11968931A']


def test_problems_csv_is_created_at_import(job, monkeypatch):
    # CURRENT BEHAVIOUR: importing the job creates its log dir, log file, and
    # problems CSV (with its header) under the current working directory.
    monkeypatch.undo()  # see the job's own problems_file, not problems_csv's
    log_dir = Path(job.file_handler.baseFilename).parent
    with open(log_dir / Path(job.problems_file).name, newline='', encoding='utf-8') as f:
        assert list(csv.reader(f)) == [['wdid', 'olid', 'author_name', 'problem', 'identifier', 'details']]
