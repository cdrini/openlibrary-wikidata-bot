"""
Tests for the sync_edition_olids_by_isbns job, replaying real Wikidata query
rows and Open Library responses (see record_fixtures.py for what each Wikidata
item exercises, and conftest.py for the fakes).
"""
import logging

import pytest

READ_ONLY_OL_FIELDS = {'revision', 'latest_revision', 'created', 'last_modified'}


def get_saved_editions_by_olid(puts):
    """Return {olid: saved body} for the captured OL PUTs."""
    return {p['path'].split('/')[-1].removesuffix('.json'): p['body'] for p in puts}


@pytest.mark.parametrize('isbn, expected', [
    ('978-1-107-60462-9', '9781107604629'),
    ('0-19-802979-9', '0198029799'),
    ('1-908040-67-X', '190804067X'),
    ('1-908040-67-x', '190804067X'),
])
def test_normalize_isbn(job, isbn, expected):
    assert job.normalize_isbn(isbn) == expected


def test_remove_dupes_keeps_first_occurrence_in_order(job):
    assert job.remove_dupes([3, 1, 3, 2, 1]) == [3, 1, 2]
    pairs = [('OL1M', 'a'), ('OL2M', 'b'), ('OL1M', 'c')]
    assert job.remove_dupes(pairs, lambda p: p[0]) == [('OL1M', 'a'), ('OL2M', 'b')]


def test_links_edition_in_both_directions(job, ol_server, wikidata):
    # ISBN-10 and ISBN-13 both resolve to the same OL edition: linked once.
    wikidata.restrict_query_to_items('Q136774225')
    job.sync_edition_olids_by_isbns()

    assert [p['path'] for p in ol_server] == ['/books/OL46085074M.json']
    saved = ol_server[0]['body']
    assert saved['identifiers']['wikidata'] == ['Q136774225']
    assert saved['_comment'] == '[sync_edition_olids] add wikidata identifier'
    assert wikidata.get_claims_by_item() == {'Q136774225': [('P648', 'OL46085074M')]}


def test_saved_edition_keeps_its_existing_data(job, ol_server, ol_responses, wikidata):
    # OL12172003M has three authors, a work, and a goodreads identifier.
    wikidata.restrict_query_to_items('Q107426614')
    job.sync_edition_olids_by_isbns()

    original = ol_responses['/books/OL12172003M.json']
    saved = get_saved_editions_by_olid(ol_server)['OL12172003M']
    assert saved['identifiers'] == {'goodreads': ['1222654'], 'wikidata': ['Q107426614']}
    for field, value in original.items():
        if field not in READ_ONLY_OL_FIELDS | {'identifiers'}:
            assert saved.get(field) == value, field


def test_isbn_missing_from_ol_doesnt_block_the_other(job, ol_server, wikidata, caplog):
    # Two ISBN-13s; only 9781884989193 is on Open Library.
    wikidata.restrict_query_to_items('Q107426614')
    with caplog.at_level(logging.WARNING):
        job.sync_edition_olids_by_isbns()

    assert list(get_saved_editions_by_olid(ol_server)) == ['OL12172003M']
    assert wikidata.get_claims_by_item() == {'Q107426614': [('P648', 'OL12172003M')]}
    assert 'Q107426614 has multiple isbn13s (2)' in caplog.text


def test_isbn10_with_x_check_digit(job, ol_server, wikidata):
    wikidata.restrict_query_to_items('Q135406912')
    job.sync_edition_olids_by_isbns()

    saved = get_saved_editions_by_olid(ol_server)
    assert saved['OL61977907M']['identifiers'] == {'wikidata': ['Q135406912']}
    assert wikidata.get_claims_by_item() == {'Q135406912': [('P648', 'OL61977907M')]}


def test_item_with_no_ol_match_is_left_alone(job, ol_server, wikidata):
    wikidata.restrict_query_to_items('Q100975419')
    job.sync_edition_olids_by_isbns()

    assert ol_server == []
    assert wikidata.added_claims == []


def test_edition_already_listing_the_qid_isnt_resaved(job, ol_server, wikidata):
    # OL25075387M already has Q100951991; Wikidata still gets the OL ID.
    wikidata.restrict_query_to_items('Q100951991')
    job.sync_edition_olids_by_isbns()

    assert ol_server == []
    assert wikidata.get_claims_by_item() == {'Q100951991': [('P648', 'OL25075387M')]}


def test_qid_matching_two_editions_links_both(job, ol_server, wikidata, caplog):
    # Each ISBN-13 is a different OL edition, and OL26110150M already lists a
    # different QID; the job appends rather than replaces.
    wikidata.restrict_query_to_items('Q139723109')
    with caplog.at_level(logging.WARNING):
        job.sync_edition_olids_by_isbns()

    saved = get_saved_editions_by_olid(ol_server)
    assert saved['OL34556737M']['identifiers']['wikidata'] == ['Q139723109']
    assert saved['OL26110150M']['identifiers']['wikidata'] == ['Q107481700', 'Q139723109']
    assert sorted(wikidata.get_claims_by_item()['Q139723109']) == [
        ('P648', 'OL26110150M'),
        ('P648', 'OL34556737M'),
    ]
    assert 'Multiple (2) Open Library books for Q139723109' in caplog.text
    assert 'OL26110150M now has multiple (2) qids' in caplog.text


def test_dry_run_writes_nothing(job, ol_server, wikidata):
    job.sync_edition_olids_by_isbns(dry_run=True)

    assert ol_server == []
    assert wikidata.added_claims == []


def test_limit_stops_after_either_side_reaches_it(job, ol_server, wikidata):
    # The first recorded item (Q100951991) needs only a Wikidata edit, which
    # is enough to hit a limit of 1.
    job.sync_edition_olids_by_isbns(limit=1)

    assert ol_server == []
    assert wikidata.get_claims_by_item() == {'Q100951991': [('P648', 'OL25075387M')]}
