"""Fixtures for the sync_author_identifiers_from_wikidata job's tests."""
import csv
import json

import pytest


@pytest.fixture(scope='session')
def job(import_job):
    return import_job('sync_author_identifiers_from_wikidata')


@pytest.fixture
def dump_rows(load_fixture):
    """
    {qid: {'item': ..., 'updated': ...}} of recorded Wikidata dump rows. A fresh
    copy per test, so a test can edit an item to build a scenario.
    """
    return load_fixture('wikidata_dump_rows.json')


@pytest.fixture(autouse=True)
def problems_csv(job, tmp_path, monkeypatch):
    """
    Path the job writes its problem rows to, for this test only. Autouse, since
    the job's own path is relative to wherever pytest runs.
    """
    path = tmp_path / 'problems.csv'
    monkeypatch.setattr(job, 'problems_file', str(path))
    return path


@pytest.fixture
def run_job(job, tmp_path, dump_rows, ol_server, problems_csv):
    """
    Return a function running the job over the dump_rows for the given QIDs,
    written to a TSV the way the Jenkinsfile's dump is. An item that is a str is
    written as-is, so a test can feed the job JSON it can't parse.
    """
    def _run_job(*qids, dry_run=False, header=True):
        sql_path = tmp_path / 'ol_dump_wikidata.tsv'
        with open(sql_path, 'w', newline='', encoding='utf-8') as f:
            # The job skips line one as a header, which the real dump doesn't
            # have (see test_first_dump_row_is_skipped).
            if header:
                f.write('wikidata_id\twikidata_json\tupdated\n')
            writer = csv.writer(f, delimiter='\t', lineterminator='\n')
            for qid in qids:
                item = dump_rows[qid]['item']
                writer.writerow([
                    qid,
                    item if isinstance(item, str) else json.dumps(item),
                    dump_rows[qid]['updated'],
                ])
        job.consolidate_remote_author_ids(str(sql_path), dry_run=dry_run)

    return _run_job
