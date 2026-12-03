"""Fixtures and fakes for the sync_edition_olids_by_isbns job's tests."""
import json
from pathlib import Path
from unittest import mock

import pytest

FIXTURES_DIR = Path(__file__).parent / 'fixtures'


def load_json(path: Path):
    """Load a JSON fixture file."""
    return json.loads(path.read_text(encoding='utf-8'))


@pytest.fixture
def ol_responses():
    return load_json(FIXTURES_DIR / 'openlibrary_responses.json')


@pytest.fixture(scope='session')
def job(import_job):
    return import_job('sync_edition_olids_by_isbns')


class FakeWikidata:
    """Serves recorded SPARQL rows and records claims added to items."""

    def __init__(self, rows):
        self.all_rows = rows
        self.rows = self.all_rows
        self.added_claims = []

    def restrict_query_to_items(self, *qids):
        """Make the query return just the recorded rows for these items."""
        self.rows = [r for r in self.all_rows if r['item'].split('/')[-1] in qids]

    def get_claims_by_item(self):
        """Return {qid: [(property, target), ...]} for every claim added."""
        result = {}
        for qid, claim in self.added_claims:
            result.setdefault(qid, []).append((claim.getID(), claim.getTarget()))
        return result


@pytest.fixture
def wikidata(job, monkeypatch):
    """
    Point the job's pywikibot usage at a FakeWikidata. Claims are still real
    pywikibot.Claim objects, built against a repo that knows P648's type.
    """
    fake = FakeWikidata(load_json(FIXTURES_DIR / 'wikidata_sparql_rows.json'))
    repo = mock.Mock(name='wikidata_repo')
    repo.getPropertyType.return_value = 'external-id'
    site = mock.Mock(name='wikidata_site')
    site.data_repository.return_value = repo

    class FakeItemPage:
        def __init__(self, repo, qid):
            self.qid = qid

        def addClaim(self, claim, bot=False):
            assert bot, 'claims must be flagged as bot edits'
            fake.added_claims.append((self.qid, claim))

    sparql = mock.Mock(name='SparqlQuery')
    sparql.return_value.select.side_effect = lambda query: fake.rows

    monkeypatch.setattr(job.pywikibot, 'Site', lambda *args: site)
    monkeypatch.setattr(job.pywikibot, 'ItemPage', FakeItemPage)
    monkeypatch.setattr(job, 'SparqlQuery', sparql)
    return fake
