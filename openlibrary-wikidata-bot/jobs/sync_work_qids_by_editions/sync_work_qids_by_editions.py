"""
Find editions on Wikidata with an Open Library ID and the work they're an
edition of, and add that work's QID to the Open Library work of those editions.
"""
import argparse
import csv
import datetime
import json
import logging
from collections import defaultdict
from os import makedirs
from urllib.parse import urlencode

import requests
from olclient import OpenLibrary

WDQS_ENDPOINT = 'https://query-next.wikidata.org/sparql'
# WDQS asks clients to identify themselves and how to reach their maintainers
USER_AGENT = 'openlibrary-wikidata-bot (https://github.com/cdrini/openlibrary-wikidata-bot)'
QUERY = """
SELECT ?edition ?olid ?work WHERE {
  ?edition wdt:P648 ?olid;  # Open Library ID
           wdt:P629 ?work.  # edition or translation of
  FILTER(STRENDS(?olid, "M"))
}
"""
# Keys per /api/get_many request; keeps the request URL a sensible length
GET_MANY_BATCH_SIZE = 100
SAVE_COMMENT = '[sync_work_qids_by_editions] add wikidata identifier'

# Setup logger
logger = logging.getLogger("jobs.sync_work_qids_by_editions")
logger.setLevel(logging.DEBUG)
# The logging format
log_formatter = logging.Formatter('%(name)s;%(levelname)-8s;%(asctime)s %(message)s')
# Log warnings+ to console
console_handler = logging.StreamHandler()
console_handler.setLevel(logging.WARN)
console_handler.setFormatter(log_formatter)
logger.addHandler(console_handler)
# Log INFO+ to the log file
log_dir = 'logs/jobs/sync_work_qids_by_editions'
makedirs(log_dir, exist_ok=True)
log_file_datetime = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
log_file = log_dir + '/sync_work_qids_by_editions_%s.log' % log_file_datetime
problems_file = log_dir + '/sync_work_qids_by_editions_%s_problems.csv' % log_file_datetime
file_handler = logging.FileHandler(log_file)
file_handler.setLevel(logging.DEBUG)
file_handler.setFormatter(log_formatter)
logger.addHandler(file_handler)

with open(problems_file, mode='w', newline='', encoding='utf-8') as f:
    csv.writer(f).writerow(['ol_key', 'wikidata_ids', 'problem', 'details'])


def write_problem(ol_key: str, qids, problem: str, details: str = '') -> None:
    """
    Log a problem and add it to the problems CSV.

    :param ol_key: Open Library key the problem is about, e.g. /works/OL1W
    :param qids: Wikidata QIDs involved
    :param problem: short snake_case name of the problem
    :param details: anything else worth knowing
    """
    qids = ', '.join(sorted(qids))
    logger.error("%s for %s (wd %s): %s", problem, ol_key, qids, details)
    with open(problems_file, mode='a', newline='', encoding='utf-8') as f:
        csv.writer(f).writerow([ol_key, qids, problem, details])


def fetch_sparql_rows() -> list[dict]:
    """Return the QUERY's result rows, as {var: {'type': ..., 'value': ...}}."""
    response = requests.post(
        WDQS_ENDPOINT,
        data={'query': QUERY},
        headers={'Accept': 'application/sparql-results+json', 'User-Agent': USER_AGENT},
        timeout=300,
    )
    response.raise_for_status()
    return response.json()['results']['bindings']


def group_work_qids_by_edition(rows: list[dict]) -> dict[str, set[str]]:
    """
    Return {Open Library edition key: QIDs of the Wikidata works it's an edition of}.

    :param rows: QUERY result rows
    """
    edition_qids = defaultdict(set)
    for row in rows:
        edition_key = '/books/' + row['olid']['value']
        edition_qids[edition_key].add(row['work']['value'].rsplit('/', 1)[-1])
    return dict(edition_qids)


def fetch_docs(ol: OpenLibrary, keys: list[str]) -> dict[str, dict]:
    """
    Return {key: doc} for the Open Library keys that exist, a batch at a time.

    :param ol: Open Library client
    :param keys: Open Library keys, e.g. /books/OL1M
    """
    docs = {}
    for i in range(0, len(keys), GET_MANY_BATCH_SIZE):
        path = '/api/get_many?' + urlencode({'keys': json.dumps(keys[i:i + GET_MANY_BATCH_SIZE])})
        docs.update(ol.get_ol_response(path).json()['result'])
    return docs


def fetch_resolved_docs(ol: OpenLibrary, keys: list[str]) -> dict[str, dict | None]:
    """
    Return {key: doc} for each key, following redirects to the doc they end at.
    The doc is None if the key, or a redirect along the way, doesn't exist or
    loops.

    :param ol: Open Library client
    :param keys: Open Library keys, e.g. /books/OL1M
    """
    docs = fetch_docs(ol, keys)
    while missing := sorted({
        doc['location'] for doc in docs.values()
        if doc and doc['type']['key'] == '/type/redirect' and doc.get('location') and doc['location'] not in docs
    }):
        fetched = fetch_docs(ol, missing)
        # None marks redirect targets that don't exist, so they're not requested again
        docs.update({key: fetched.get(key) for key in missing})

    def resolve(key):
        seen = set()
        while (doc := docs.get(key)) and doc['type']['key'] == '/type/redirect':
            if key in seen:
                return None
            seen.add(key)
            key = doc.get('location')
        return doc

    return {key: resolve(key) for key in keys}


def group_work_qids_by_work(ol: OpenLibrary, edition_qids: dict[str, set[str]]) -> dict[str, tuple[dict, set[str]]]:
    """
    Return {Open Library work key: (work doc, QIDs of the Wikidata works its editions are editions of)}.
    Editions or works that can't be matched up are written to the problems CSV and left out.

    :param ol: Open Library client
    :param edition_qids: {Open Library edition key: QIDs of the Wikidata works it's an edition of}
    """
    single_qid_editions = {}
    for edition_key, qids in edition_qids.items():
        if len(qids) > 1:
            write_problem(edition_key, qids, 'multiple_wikidata_works_for_one_edition')
        else:
            single_qid_editions[edition_key] = qids

    editions = fetch_resolved_docs(ol, sorted(single_qid_editions))
    work_key_qids = defaultdict(set)
    for edition_key, qids in single_qid_editions.items():
        edition = editions[edition_key]
        if edition is None:
            write_problem(edition_key, qids, 'openlibrary_edition_not_found')
        elif edition['type']['key'] != '/type/edition':
            write_problem(edition_key, qids, 'openlibrary_edition_not_type_edition', edition['type']['key'])
        elif len(edition.get('works', [])) != 1:
            write_problem(edition_key, qids, 'openlibrary_edition_without_exactly_one_work', json.dumps(edition.get('works', [])))
        else:
            work_key_qids[edition['works'][0]['key']] |= qids

    works = fetch_resolved_docs(ol, sorted(work_key_qids))
    work_qids = {}
    for work_key, qids in work_key_qids.items():
        work = works[work_key]
        if work is None:
            write_problem(work_key, qids, 'openlibrary_work_not_found')
        elif work['type']['key'] != '/type/work':
            write_problem(work_key, qids, 'openlibrary_work_not_type_work', work['type']['key'])
        else:
            # Works redirecting to the same work pool their QIDs
            work_qids.setdefault(work['key'], (work, set()))[1].update(qids)
    return work_qids


def sync_work_qids_by_editions(dry_run: bool = False, limit: int | None = None) -> None:
    """
    Find editions on Wikidata with an Open Library ID and the work they're an
    edition of, and add that work's QID to the Open Library work of those editions.

    :param dry_run: don't save anything to Open Library
    :param limit: stop after this many Open Library works are edited
    """
    ol = OpenLibrary()

    edition_qids = group_work_qids_by_edition(fetch_sparql_rows())
    logger.info("Found %d Open Library editions with a Wikidata work", len(edition_qids))
    work_qids = group_work_qids_by_work(ol, edition_qids)
    logger.info("Found %d Open Library works for them", len(work_qids))

    works_modified = 0
    for work_key, (work, qids) in work_qids.items():
        if len(qids) > 1:
            write_problem(work_key, qids, 'multiple_wikidata_works_for_one_openlibrary_work')
            continue
        qid = next(iter(qids))
        existing_qids = work.get('identifiers', {}).get('wikidata', [])
        if qid in existing_qids:
            continue
        if existing_qids:
            write_problem(work_key, qids, 'openlibrary_work_has_other_wikidata_id', json.dumps(existing_qids))
            continue

        work.setdefault('identifiers', {})['wikidata'] = [qid]
        if not dry_run:
            response = ol.session.put(f'{ol.base_url}{work_key}.json', json.dumps({**work, '_comment': SAVE_COMMENT}))
            response.raise_for_status()
        logger.info("Added %s to %s", qid, work_key)
        works_modified += 1
        if limit and works_modified >= limit:
            logger.info("Hit limit of %s; Stopping.", limit)
            break
    logger.info("Updated %d Open Library works", works_modified)


if __name__ == "__main__":
    console_handler.setLevel(logging.INFO)

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--limit', type=int, default=None,
                        help='Limit the number of Open Library works edited')
    parser.add_argument('--dry-run', action='store_true',
                        help="Don't actually perform edits on Open Library")
    args = parser.parse_args()

    try:
        sync_work_qids_by_editions(dry_run=args.dry_run, limit=args.limit)
    except Exception as e:
        logger.exception("")
        raise e
