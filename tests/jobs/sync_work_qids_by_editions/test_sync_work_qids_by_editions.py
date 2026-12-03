"""
Tests for the sync_work_qids_by_editions job, replaying real Wikidata query rows
and Open Library editions and works (see record_fixtures.py for what each
Wikidata edition exercises, and conftest.py for how the job is run).
"""
import csv
import logging

SAVE_COMMENT = '[sync_work_qids_by_editions] add wikidata identifier'


def get_saved_works(puts):
    """Return {work key: saved body} for the captured OL PUTs."""
    return {p['path'].removesuffix('.json'): p['body'] for p in puts}


def read_problems(path) -> list:
    """Return the problem rows the job wrote, without the header it writes at import."""
    if not path.exists():
        return []
    with open(path, newline='', encoding='utf-8') as f:
        return list(csv.reader(f))


def make_redirect(ol_responses, key, location):
    """Turn the recorded doc at key into a redirect to location."""
    ol_responses[f'{key}.json'] = {'key': key, 'type': {'key': '/type/redirect'}, 'location': location}


def test_group_work_qids_by_edition(job, wikidata_rows):
    assert job.group_work_qids_by_edition(wikidata_rows) == {
        '/books/OL2406795M': {'Q2739687', 'Q6948413'},
        '/books/OL28343259M': {'Q213019'},
        '/books/OL11338575M': {'Q213019'},
        '/books/OL37074932M': {'Q191540'},
        '/books/OL13311266M': {'Q126552072'},
        '/books/OL59485988M': {'Q131981798'},
        '/books/OL24608088M': {'Q743180'},
    }


def test_adds_work_qid_to_work(run_job, ol_server, ol_responses, problems_csv):
    run_job('Q116200196')

    saved = get_saved_works(ol_server)
    assert list(saved) == ['/works/OL5720027W']
    assert saved['/works/OL5720027W']['identifiers'] == {'wikidata': ['Q191540']}
    assert saved['/works/OL5720027W']['_comment'] == SAVE_COMMENT
    assert read_problems(problems_csv) == []


def test_saved_work_keeps_its_existing_data(run_job, ol_server, ol_responses):
    work = ol_responses['/works/OL5720027W.json']
    work['identifiers'] = {'goodreads': ['1234']}

    run_job('Q116200196')

    saved = get_saved_works(ol_server)['/works/OL5720027W']
    assert saved['identifiers'] == {'goodreads': ['1234'], 'wikidata': ['Q191540']}
    assert {k: v for k, v in saved.items() if k not in ('identifiers', '_comment')} == \
        {k: v for k, v in work.items() if k != 'identifiers'}


def test_work_already_having_the_qid_isnt_saved(run_job, ol_server, problems_csv):
    run_job('Q138649495')

    assert ol_server == []
    assert read_problems(problems_csv) == []


def test_editions_sharing_a_work_save_it_once(run_job, ol_server):
    run_job('Q116194225', 'Q116195223')

    saved = get_saved_works(ol_server)
    assert list(saved) == ['/works/OL52114W']
    assert saved['/works/OL52114W']['identifiers'] == {'wikidata': ['Q213019']}


def test_edition_of_several_wikidata_works_is_reported_not_saved(run_job, ol_server, problems_csv):
    run_job('Q100710623')

    assert ol_server == []
    assert read_problems(problems_csv) == [
        ['/books/OL2406795M', 'Q2739687, Q6948413', 'multiple_wikidata_works_for_one_edition', ''],
    ]


def test_editions_of_one_ol_work_disagreeing_on_qid_are_reported_not_saved(run_job, ol_server, wikidata_rows, problems_csv):
    other = next(row for row in wikidata_rows if row['edition']['value'].endswith('/Q116195223'))
    other['work']['value'] = 'http://www.wikidata.org/entity/Q999'

    run_job('Q116194225', 'Q116195223')

    assert ol_server == []
    assert read_problems(problems_csv) == [
        ['/works/OL52114W', 'Q213019, Q999', 'multiple_wikidata_works_for_one_openlibrary_work', ''],
    ]


def test_work_with_another_qid_is_reported_not_saved(run_job, ol_server, ol_responses, problems_csv):
    ol_responses['/works/OL5720027W.json']['identifiers'] = {'wikidata': ['Q999']}

    run_job('Q116200196')

    assert ol_server == []
    assert read_problems(problems_csv) == [
        ['/works/OL5720027W', 'Q191540', 'openlibrary_work_has_other_wikidata_id', '["Q999"]'],
    ]


def test_edition_without_a_work_is_reported(run_job, ol_server, problems_csv):
    run_job('Q126552391')

    assert ol_server == []
    assert read_problems(problems_csv) == [
        ['/books/OL13311266M', 'Q126552072', 'openlibrary_edition_without_exactly_one_work', '[]'],
    ]


def test_deleted_edition_is_reported(run_job, ol_server, problems_csv):
    run_job('Q135404504')

    assert ol_server == []
    assert read_problems(problems_csv) == [
        ['/books/OL59485988M', 'Q131981798', 'openlibrary_edition_not_type_edition', '/type/delete'],
    ]


def test_missing_edition_is_reported_and_run_continues(run_job, ol_server, ol_responses, problems_csv):
    del ol_responses['/books/OL37074932M.json']

    run_job('Q116200196', 'Q116194225')

    assert list(get_saved_works(ol_server)) == ['/works/OL52114W']
    assert read_problems(problems_csv) == [
        ['/books/OL37074932M', 'Q191540', 'openlibrary_edition_not_found', ''],
    ]


def test_redirected_edition_is_followed(run_job, ol_server, ol_responses):
    ol_responses['/books/OL1M.json'] = ol_responses['/books/OL37074932M.json']
    make_redirect(ol_responses, '/books/OL37074932M', '/books/OL1M')

    run_job('Q116200196')

    assert list(get_saved_works(ol_server)) == ['/works/OL5720027W']


def test_redirected_work_saves_its_target(run_job, ol_server, ol_responses):
    ol_responses['/works/OL1W.json'] = {**ol_responses['/works/OL5720027W.json'], 'key': '/works/OL1W'}
    make_redirect(ol_responses, '/works/OL5720027W', '/works/OL1W')

    run_job('Q116200196')

    saved = get_saved_works(ol_server)
    assert list(saved) == ['/works/OL1W']
    assert saved['/works/OL1W']['identifiers'] == {'wikidata': ['Q191540']}


def test_redirect_loop_is_reported(run_job, ol_server, ol_responses, problems_csv):
    make_redirect(ol_responses, '/works/OL5720027W', '/works/OL1W')
    make_redirect(ol_responses, '/works/OL1W', '/works/OL5720027W')

    run_job('Q116200196')

    assert ol_server == []
    assert read_problems(problems_csv) == [
        ['/works/OL5720027W', 'Q191540', 'openlibrary_work_not_found', ''],
    ]


def test_redirect_to_missing_work_is_reported(run_job, ol_server, ol_responses, problems_csv):
    make_redirect(ol_responses, '/works/OL5720027W', '/works/OL1W')

    run_job('Q116200196')

    assert ol_server == []
    assert read_problems(problems_csv) == [
        ['/works/OL5720027W', 'Q191540', 'openlibrary_work_not_found', ''],
    ]


def test_works_fetched_in_batches(job, run_job, ol_server, monkeypatch):
    monkeypatch.setattr(job, 'GET_MANY_BATCH_SIZE', 2)

    run_job()

    assert sorted(get_saved_works(ol_server)) == ['/works/OL52114W', '/works/OL5720027W']


def test_dry_run_saves_nothing_but_still_logs(run_job, ol_server, caplog):
    with caplog.at_level(logging.INFO, logger='jobs.sync_work_qids_by_editions'):
        run_job('Q116200196', dry_run=True)

    assert ol_server == []
    assert 'Added Q191540 to /works/OL5720027W' in caplog.messages


def test_limit_stops_after_that_many_edited_works(run_job, ol_server):
    # Q138649495's work already has its QID, so it doesn't count towards the limit.
    run_job('Q138649495', 'Q116200196', 'Q116194225', limit=1)

    assert len(ol_server) == 1

