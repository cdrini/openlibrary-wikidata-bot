"""Fixtures for the sync_work_qids_by_editions job's tests."""
import pytest


@pytest.fixture(scope='session')
def job(import_job):
    return import_job('sync_work_qids_by_editions')


@pytest.fixture
def wikidata_rows(load_fixture):
    """
    The recorded query rows, as the job's query returns them. A fresh copy per
    test, so a test can edit them to build a scenario.
    """
    return load_fixture('wikidata_rows.json')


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
def run_job(job, wikidata_rows, ol_server, monkeypatch):
    """
    Return a function running the job as if the query had returned only the
    rows for the given Wikidata editions (all rows when none are given).
    """
    def _run_job(*edition_qids, dry_run=False, limit=None):
        rows = [
            row for row in wikidata_rows
            if not edition_qids or row['edition']['value'].rsplit('/', 1)[-1] in edition_qids
        ]
        monkeypatch.setattr(job, 'fetch_sparql_rows', lambda: rows)
        job.sync_work_qids_by_editions(dry_run=dry_run, limit=limit)

    return _run_job
