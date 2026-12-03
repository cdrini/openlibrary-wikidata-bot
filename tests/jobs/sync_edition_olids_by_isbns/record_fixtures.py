"""
Re-record the real Wikidata/Open Library responses the tests replay.

Fetches sequentially with a pause between requests, so it's kind to both
services. Run from the repo root:

    PYWIKIBOT_NO_USER_CONFIG=1 python tests/jobs/sync_edition_olids_by_isbns/record_fixtures.py
"""
import sys
from pathlib import Path

from pywikibot.data.sparql import SparqlQuery

# Run directly with python, so tests/ isn't on sys.path.
sys.path.insert(0, str(Path(__file__).parents[2]))
from recording import create_session, fetch_ol_json, write_fixture  # noqa: E402

FIXTURES_DIR = Path(__file__).parent / 'fixtures'

# Wikidata edition items, chosen for the situation each one exercises.
CASES = {
    'Q139723109': 'one ISBN-13 matching one OL edition',
    'Q136774225': 'ISBN-10 and ISBN-13 matching the same OL edition',
    'Q107426614': 'two ISBN-13s, only one of which is on OL',
    'Q135406912': 'ISBN-10 ending in X',
    'Q100975419': 'ISBN-10 and ISBN-13, neither on OL',
    'Q100951991': 'OL edition already lists this QID',
}

# Same shape as the job's QUERY, but pinned to CASES. No MINUS on P648, so the
# fixtures stay recordable after the bot (or anyone) links these items.
SPARQL = """
SELECT ?item ?isbn
WHERE {
  VALUES ?item { %s }
  ?item wdt:P31 wd:Q3331189;
        wdt:P212|wdt:P957 ?isbn.
}
ORDER BY ?item ?isbn
"""


def record_sparql_rows() -> list:
    """Return the job's SparqlQuery.select() rows for CASES."""
    query = SPARQL % ' '.join(f'wd:{qid}' for qid in CASES)
    wdqs = SparqlQuery(
        endpoint='https://query-next.wikidata.org/sparql',
        entity_url='http://www.wikidata.org/entity/',
    )
    return wdqs.select(query)


def record_ol_responses(isbns: list) -> dict:
    """
    Return {path: json} for every OL request the job makes for these ISBNs:
    the books API lookup, then the edition and each of its authors.

    :param isbns: normalized ISBNs, as the job passes them to olclient
    """
    session = create_session()
    responses = {}
    for isbn in isbns:
        path = f'/api/books.json?bibkeys=ISBN:{isbn}'
        responses[path] = fetch_ol_json(session, path)
        match = responses[path].get(f'ISBN:{isbn}')
        if not match:
            continue
        olid = match['info_url'].split('/books/')[1].split('/')[0]
        edition_path = f'/books/{olid}.json'
        if edition_path in responses:
            continue
        responses[edition_path] = fetch_ol_json(session, edition_path)
        for author in responses[edition_path].get('authors', []):
            author_path = author['key'] + '.json'
            if author_path not in responses:
                responses[author_path] = fetch_ol_json(session, author_path)
    return responses


def main():
    rows = record_sparql_rows()
    missing = set(CASES) - {row['item'].split('/')[-1] for row in rows}
    if missing:
        raise SystemExit(f'Wikidata returned no ISBNs for {sorted(missing)}; pick new cases')
    write_fixture(FIXTURES_DIR, 'wikidata_sparql_rows.json', rows)

    isbns = sorted({row['isbn'].replace('-', '').upper() for row in rows})
    write_fixture(FIXTURES_DIR, 'openlibrary_responses.json', record_ol_responses(isbns))


if __name__ == '__main__':
    main()
