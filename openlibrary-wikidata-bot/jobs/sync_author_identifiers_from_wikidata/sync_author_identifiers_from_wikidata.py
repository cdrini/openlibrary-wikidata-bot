from copy import deepcopy
from datetime import datetime
from typing import Any
from olclient import OpenLibrary
from os import makedirs
import argparse
import csv
import datetime
import json
import logging
import re
import sys

import requests

# Setup logger
logger = logging.getLogger("jobs.sync_author_wikidata_ids")
logger.setLevel(logging.DEBUG)
# The logging format
log_formatter = logging.Formatter("%(name)s;%(levelname)-8s;%(asctime)s %(message)s")
# Log warnings+ to console
console_handler = logging.StreamHandler()
console_handler.setLevel(logging.WARN)
console_handler.setFormatter(log_formatter)
logger.addHandler(console_handler)
# Log INFO+ to the log file
log_dir = "logs/jobs/sync_author_identifiers_from_wikidata"
makedirs(log_dir, exist_ok=True)
log_file_datetime = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
log_file = log_dir + "/sync_author_identifiers_from_wikidata_%s.log" % log_file_datetime
problems_file = (
    log_dir + "/sync_author_identifiers_from_wikidata_%s_problems.csv" % log_file_datetime
)
file_handler = logging.FileHandler(log_file)
file_handler.setLevel(logging.DEBUG)
file_handler.setFormatter(log_formatter)
logger.addHandler(file_handler)

# Setup error sheet
n = datetime.datetime.now().strftime("%Y-%m-%d-%H%M%S")
with open(problems_file, mode="w", newline="", encoding="utf-8") as file:
    writer = csv.writer(file)
    writer.writerow(
        ["wdid", "olid", "author_name", "problem", "identifier", "details"]
    )  # Write header

# I'd like it if this could come from identifiers.yml, but that's in a totally different repo!
# In an ideal world, identifiers.yml stores the WD P### identifier for each remote ID type, and we can loop thru that instead.
# Wikidata JSONs only use the P### identifier, so that's our only way to target specific remote IDs.
WD_PID_TO_OL_IDENTIFIER_NAME = {
    "P214": "viaf",
    "P2607": "bookbrainz",
    "P434": "musicbrainz",
    "P2963": "goodreads",
    "P213": "isni",
    "P345": "imdb",
    "P244": "lc_naf",
    "P7400": "librarything",
    "P1899": "librivox",
    "P1938": "project_gutenberg",
    "P396": "opac_sbn",
    "P4862": "amazon",
    "P12430": "storygraph",
    "P2397": "youtube",
}


def validate_wikidata_key(obj: dict[str, Any], key: str) -> bool:
    if not ("property" in obj):
        return False
    if not ("id" in obj["property"]):
        return False
    if key != obj["property"]["id"]:
        return False
    if not ("value" in obj):
        return False
    if not ("content" in obj["value"]):
        return False
    return True


def write_error(wd_id, author_key, author_name, error_type, id, details):
    logger.error(
        f"{error_type} for {author_key} ({author_name}), wd {wd_id}: {id}: {details}"
    )
    with open(problems_file, mode="a", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow([wd_id, author_key, author_name, error_type, id, details])


def merge_remote_ids(author, incoming_ids, wd_id) -> tuple[dict[str, str], int]:
    """Returns the author's remote IDs merged with a given remote IDs object, as well as a count for how many IDs had conflicts.
    If incoming_ids is empty, or if there are more conflicts than matches, no merge will be attempted, and the output will be (author.remote_ids, -1).
    """
    output = deepcopy(getattr(author, "remote_ids", {}))
    # Count
    conflicts = 0
    for identifier in [*WD_PID_TO_OL_IDENTIFIER_NAME.values(), "wikidata"]:
        if (
            identifier in output
            and identifier in incoming_ids
            and output[identifier] != incoming_ids[identifier]
        ):
            conflicts = conflicts + 1
            write_error(
                wd_id,
                author.olid,
                author.name,
                "openlibrary_wikidata_remote_id_collision",
                identifier,
                f'{{"ol": "{output[identifier]}", "wd": "{incoming_ids[identifier]}"}}',
            )
        elif identifier in incoming_ids and identifier not in output:
            output[identifier] = incoming_ids[identifier]
    if conflicts > 0:
        return author.remote_ids, conflicts
    return output, conflicts


def consolidate_remote_author_ids(sql_path: str, dry_run: bool = True, limit: int | None = None) -> None:
    ol = OpenLibrary()
    authors_modified = 0

    # olclient raises HTTPError on a 4xx (e.g. a stale or mistyped OLID), or on a 5xx once its retries run out.
    def fetch_author(olid, wd_id):
        try:
            return ol.Author.get(olid)
        except requests.HTTPError as e:
            write_error(wd_id, olid, "", "openlibrary_author_fetch_failed", "ol_id", str(e))
            return None

    # Follow author redirects until it either hits an object of /type/author or is determined to be an infinite loop redirect.
    def resolve_redirects(author, wd_id, seen=None):
        if seen is None:
            seen = set()
        key = author.olid
        if not key or key in seen:
            return []
        seen.add(key)
        type_key = author.type.get("key")
        if type_key == "/type/author":
            return [author]
        if type_key != "/type/redirect":
            # Mostly /type/delete; saving one would revive it, since olclient always saves as /type/author.
            write_error(wd_id, author.olid, author.name, "openlibrary_author_not_type_author", "type", type_key)
            return []
        location = author.location
        if location and location.startswith("/authors/"):
            redirected_author = fetch_author(location.split("/authors/")[-1], wd_id)
            if redirected_author is None:
                return []
            return resolve_redirects(redirected_author, wd_id, seen)
        return []

    csv.field_size_limit(sys.maxsize)

    # Read in the wikidata DB dump
    with open(sql_path, mode="r", encoding="utf-8") as file:
        reader = csv.reader(file, delimiter="\t")  # Read as TSV
        for row in reader:
            assert len(row) == 3
            wikidata_col_raw = row[1]

            parsed_wikidata_json = ""

            try:
                parsed_wikidata_json = json.loads(wikidata_col_raw)
            except json.JSONDecodeError as e:
                logger.error(f"Error parsing wikidata JSON on row {row} - {e}")
                continue
            wd_statements = parsed_wikidata_json["statements"]

            # Skip if no OL ID
            if not ("P648" in wd_statements):
                continue

            # Some of these WD entries match multiple OL authors.
            # What to do in that scenario?
            # For now, flagging that as a problem

            ol_ids = [
                obj["value"]["content"]
                for obj in wd_statements.get("P648", [])
                if validate_wikidata_key(obj, "P648")
                and re.fullmatch(r"OL\d+A", obj["value"]["content"])
            ]

            if len(ol_ids) == 0:
                continue
            wd_id = parsed_wikidata_json["id"]

            base_authors = [
                a for a in (fetch_author(ol_id, wd_id) for ol_id in ol_ids) if a is not None
            ]

            redirected_authors = []
            for a in base_authors:
                redirected_authors.extend(resolve_redirects(a, wd_id))
            authors = list({a.olid: a for a in redirected_authors}.values()) # unique

            # all results are redirects or no authors found: don't change anything
            if len(authors) == 0:
                continue

            if len(authors) > 1:
                for author in authors:
                    write_error(
                        wd_id,
                        author.olid,
                        author.name,
                        "multiple_openlibrary_authors_for_one_wikidata_row",
                        "ol_id",
                        json.dumps([author.olid for author in authors]),
                    )
                continue

            # proceed with the first author in the array by default. we've logged extras to investigate later
            author = authors[0]

            remote_ids = {"wikidata": wd_id}

            # Check for just the identifiers we're interested in
            for pid, ol_identifier_name in WD_PID_TO_OL_IDENTIFIER_NAME.items():

                # Skip if this remote ID isn't in the wikidata json at all
                wd_remote_id_values = wd_statements.get(pid, [])
                if len(wd_remote_id_values) == 0:
                    continue

                # Get the value(s) for this remote ID from the wikidata json
                valid_wd_remote_id_values = [
                    obj["value"]["content"]
                    for obj in wd_remote_id_values
                    if validate_wikidata_key(obj, pid)
                ]
                if len(valid_wd_remote_id_values) == 0:
                    continue

                # Simple case: there's only one match. Add it to the remote_ids dict
                elif len(valid_wd_remote_id_values) == 1:
                    remote_id_value = valid_wd_remote_id_values[0]
                    remote_ids[ol_identifier_name] = remote_id_value

                # Bad case: there are multiple values for the remote ID
                else:
                    write_error(
                        wd_id,
                        author.olid,
                        author.name,
                        "multiple_wikidata_remote_ids_for_one_author",
                        ol_identifier_name,
                        json.dumps(valid_wd_remote_id_values),
                    )

            remote_ids, conflicts = merge_remote_ids(author, remote_ids, wd_id)
            if conflicts or remote_ids == getattr(author, "remote_ids", {}):
                continue
            if not dry_run:
                author.remote_ids = remote_ids
                author.save(
                    "[sync_author_identifiers_with_wikidata] add wikidata remote identifiers"
                )
            logger.info(f"new remote_ids for {author.olid}: {remote_ids}")
            authors_modified += 1
            if limit and authors_modified >= limit:
                logger.info("Hit limit of %s; Stopping.", limit)
                break


if __name__ == "__main__":
    console_handler.setLevel(logging.INFO)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dry-run", action="store_true", help="Don't actually perform edits"
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Limit the number of authors edited on Open Library",
    )
    parser.add_argument(
        "--sql-path",
        type=str,
        required=True,
        help="Filepath of the sql dump file to parse",
    )
    args = parser.parse_args()

    try:
        consolidate_remote_author_ids(
            sql_path=args.sql_path, dry_run=args.dry_run, limit=args.limit
        )
    except Exception as e:
        logger.exception("")
        raise e
