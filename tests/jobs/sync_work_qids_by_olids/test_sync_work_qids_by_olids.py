"""
Tests for the sync_work_qids_by_olids job, replaying real Wikidata query rows
and Open Library works (see record_fixtures.py for what each Wikidata item
exercises, and conftest.py for how the job is run).
"""
import csv
import logging

SAVE_COMMENT = '[sync_work_qids_by_olids] add wikidata identifier'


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


def test_group_qids_by_work(job, wikidata_rows):
    assert job.group_qids_by_work(wikidata_rows) == {
        '/works/OL23867W': {'Q101084630', 'Q11834'},
        '/works/OL1882190W': {'Q1031337'},
        '/works/OL1882193W': {'Q1031337'},
        '/works/OL102487W': {'Q1545259'},
        '/works/OL10834W': {'Q459303'},
        '/works/OL2347897W': {'Q486292'},
        '/works/OL12284422W': {'Q5256514'},
    }


def test_adds_qid_to_work(run_job, ol_server, problems_csv):
    run_job('Q1545259')

    saved = get_saved_works(ol_server)
    assert list(saved) == ['/works/OL102487W']
    assert saved['/works/OL102487W']['identifiers'] == {'wikidata': ['Q1545259']}
    assert saved['/works/OL102487W']['_comment'] == SAVE_COMMENT
    assert read_problems(problems_csv) == []


def test_saved_work_keeps_its_existing_data(run_job, ol_server, ol_responses):
    work = ol_responses['/works/OL102487W.json']
    work['identifiers'] = {'goodreads': ['1234']}

    run_job('Q1545259')

    saved = get_saved_works(ol_server)['/works/OL102487W']
    assert saved['identifiers'] == {'goodreads': ['1234'], 'wikidata': ['Q1545259']}
    assert {k: v for k, v in saved.items() if k not in ('identifiers', '_comment')} == \
        {k: v for k, v in work.items() if k != 'identifiers'}


def test_work_already_having_the_qid_isnt_saved(run_job, ol_server, problems_csv):
    run_job('Q459303')

    assert ol_server == []
    assert read_problems(problems_csv) == []


def test_work_with_another_qid_is_reported_not_saved(run_job, ol_server, problems_csv):
    run_job('Q486292')

    assert ol_server == []
    assert read_problems(problems_csv) == [
        ['/works/OL2347897W', 'Q486292', 'openlibrary_work_has_other_wikidata_id', '["Q126687634"]'],
    ]


def test_redirected_work_saves_its_target(run_job, ol_server):
    run_job('Q5256514')

    saved = get_saved_works(ol_server)
    assert list(saved) == ['/works/OL46466W']
    assert saved['/works/OL46466W']['identifiers'] == {'wikidata': ['Q5256514']}


def test_item_listing_a_work_and_a_redirect_to_it_saves_once(run_job, ol_server, problems_csv):
    run_job('Q1031337')

    assert list(get_saved_works(ol_server)) == ['/works/OL1882190W']
    assert read_problems(problems_csv) == []


def test_work_listed_by_several_items_is_reported_not_saved(run_job, ol_server, problems_csv):
    run_job('Q11834', 'Q101084630')

    assert ol_server == []
    assert read_problems(problems_csv) == [
        ['/works/OL23867W', 'Q101084630, Q11834', 'multiple_wikidata_items_for_one_openlibrary_work', ''],
    ]


def test_works_redirecting_to_one_listed_by_different_items_are_reported(run_job, ol_server, ol_responses, problems_csv):
    make_redirect(ol_responses, '/works/OL102487W', '/works/OL46466W')

    run_job('Q1545259', 'Q5256514')

    assert ol_server == []
    assert read_problems(problems_csv) == [
        ['/works/OL46466W', 'Q1545259, Q5256514', 'multiple_wikidata_items_for_one_openlibrary_work', ''],
    ]


def test_missing_work_is_reported_and_run_continues(run_job, ol_server, ol_responses, problems_csv):
    del ol_responses['/works/OL102487W.json']

    run_job('Q1545259', 'Q5256514')

    assert list(get_saved_works(ol_server)) == ['/works/OL46466W']
    assert read_problems(problems_csv) == [
        ['/works/OL102487W', 'Q1545259', 'openlibrary_work_not_found', ''],
    ]


def test_deleted_work_is_reported(run_job, ol_server, ol_responses, problems_csv):
    ol_responses['/works/OL102487W.json'] = {'key': '/works/OL102487W', 'type': {'key': '/type/delete'}}

    run_job('Q1545259')

    assert ol_server == []
    assert read_problems(problems_csv) == [
        ['/works/OL102487W', 'Q1545259', 'openlibrary_work_not_type_work', '/type/delete'],
    ]


def test_redirect_to_missing_work_is_reported(run_job, ol_server, ol_responses, problems_csv):
    del ol_responses['/works/OL46466W.json']

    run_job('Q5256514')

    assert ol_server == []
    assert read_problems(problems_csv) == [
        ['/works/OL12284422W', 'Q5256514', 'openlibrary_work_not_found', ''],
    ]


def test_redirect_loop_is_reported(run_job, ol_server, ol_responses, problems_csv):
    make_redirect(ol_responses, '/works/OL46466W', '/works/OL12284422W')

    run_job('Q5256514')

    assert ol_server == []
    assert read_problems(problems_csv) == [
        ['/works/OL12284422W', 'Q5256514', 'openlibrary_work_not_found', ''],
    ]


def test_works_fetched_in_batches(job, run_job, ol_server, monkeypatch):
    monkeypatch.setattr(job, 'GET_MANY_BATCH_SIZE', 2)

    run_job()

    assert sorted(get_saved_works(ol_server)) == ['/works/OL102487W', '/works/OL1882190W', '/works/OL46466W']


def test_dry_run_saves_nothing_but_still_logs(run_job, ol_server, caplog):
    with caplog.at_level(logging.INFO, logger='jobs.sync_work_qids_by_olids'):
        run_job('Q1545259', dry_run=True)

    assert ol_server == []
    assert 'Added Q1545259 to /works/OL102487W' in caplog.messages


def test_limit_stops_after_that_many_edited_works(run_job, ol_server):
    # Q459303's work already has its QID, so it doesn't count towards the limit.
    run_job('Q459303', 'Q1545259', 'Q5256514', limit=1)

    assert len(ol_server) == 1
