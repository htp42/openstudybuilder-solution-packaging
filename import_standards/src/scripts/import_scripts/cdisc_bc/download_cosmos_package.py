"""
Download the CDISC COSMoS export into the BC package directory.

COSMoS (https://github.com/cdisc-org/COSMoS) publishes its Biomedical Concepts
and SDTM Dataset Specializations as CSV files under export/. It has no tags or
releases, so a download is pinned to a commit: the git ref given (default
`main`) is resolved to a commit SHA first, and every file is fetched at that
SHA. The SHA, its date and a checksum per file are written to cosmos_source.json
next to the data, so the package says exactly which COSMoS state it holds.

categories.csv is derived from the BC export, which has no separate file for it.

The .xlsx exports carry the same content as the CSVs and are not downloaded.
Past packages live under export/archive and are not downloaded either.

Embeddings are not touched: run `compute_cdisc_bc_embeddings` afterwards to fill
the vectors of new BCs and DECs.

Usage (from import_standards/):
    uv run poe download_cosmos_package [--ref <branch|commit>] [package_dir]
"""

import argparse
import csv
import hashlib
import io
import json
import sys
from datetime import UTC, datetime
from os import makedirs, path

import requests

from src.scripts.import_scripts.cdisc_bc.embeddings import split_semicolons
from src.scripts.import_scripts.cdisc_bc.load_cdisc_bcs import CDISC_BCS_DIR

REPOSITORY = "cdisc-org/COSMoS"
COMMITS_URL = f"https://api.github.com/repos/{REPOSITORY}/commits/{{ref}}"
RAW_URL = f"https://raw.githubusercontent.com/{REPOSITORY}/{{sha}}/export/{{name}}"
TIMEOUT = 60

# COSMoS export file -> file name in the package directory
EXPORT_FILES = {
    "cdisc_biomedical_concepts_latest.csv": "biomedical_concepts.csv",
    "cdisc_biomedical_concepts_hierarchy_latest.csv": "hierarchy.csv",
    "cdisc_sdtm_dataset_specializations_latest.csv": "dataset_specializations.csv",
}

# Columns the loader reads; a COSMoS format change should fail here, not halfway
# through a load.
REQUIRED_COLUMNS = {
    "biomedical_concepts.csv": {
        "package_date",
        "short_name",
        "bc_id",
        "ncit_code",
        "parent_bc_id",
        "bc_categories",
        "synonyms",
        "result_scales",
        "definition",
        "system",
        "system_name",
        "code",
        "dec_id",
        "ncit_dec_code",
        "dec_label",
        "data_type",
        "example_set",
    },
    "hierarchy.csv": {"bc_id", "bc_hierarchy_level", "bc_hierarchy_full"},
    "dataset_specializations.csv": {
        "package_date",
        "bc_id",
        "domain",
        "vlm_group_id",
        "short_name",
        "sdtm_variable",
        "dec_id",
    },
}


def resolve_commit(ref: str) -> dict:
    response = requests.get(
        COMMITS_URL.format(ref=ref),
        headers={"Accept": "application/vnd.github+json"},
        timeout=TIMEOUT,
    )
    response.raise_for_status()
    body = response.json()
    return {
        "sha": body["sha"],
        "date": body["commit"]["committer"]["date"],
        "message": body["commit"]["message"].split("\n")[0],
    }


def download(sha: str, name: str) -> bytes:
    response = requests.get(RAW_URL.format(sha=sha, name=name), timeout=TIMEOUT)
    response.raise_for_status()
    return response.content


def check_columns(target: str, content: bytes):
    header = next(csv.reader(io.StringIO(content.decode("utf-8-sig"))))
    missing = REQUIRED_COLUMNS[target] - set(header)
    if missing:
        raise ValueError(f"{target}: COSMoS export lacks columns {sorted(missing)}")


def derive_categories(bc_content: bytes) -> list[str]:
    reader = csv.DictReader(io.StringIO(bc_content.decode("utf-8-sig")))
    return sorted({c for row in reader for c in split_semicolons(row["bc_categories"])})


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("package_dir", nargs="?", default=CDISC_BCS_DIR)
    parser.add_argument("--ref", default="main", help="COSMoS branch or commit")
    args = parser.parse_args()

    commit = resolve_commit(args.ref)
    print(f"== COSMoS {args.ref} -> {commit['sha']} ({commit['date']})")
    print(f"==   {commit['message']}")

    contents = {}
    for name, target in EXPORT_FILES.items():
        content = download(commit["sha"], name)
        check_columns(target, content)
        contents[target] = (name, content)
        print(f"==  * {name}: {len(content)} bytes")

    makedirs(args.package_dir, exist_ok=True)
    files = {}
    for target, (name, content) in contents.items():
        with open(path.join(args.package_dir, target), "wb") as f:
            f.write(content)
        files[target] = {
            "source": f"export/{name}",
            "sha256": hashlib.sha256(content).hexdigest(),
        }

    categories = derive_categories(contents["biomedical_concepts.csv"][1])
    with open(
        path.join(args.package_dir, "categories.csv"), "w", encoding="utf-8", newline=""
    ) as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["category"])
        writer.writerows([c] for c in categories)
    files["categories.csv"] = {"source": "derived from biomedical_concepts.csv"}

    with open(
        path.join(args.package_dir, "cosmos_source.json"), "w", encoding="utf-8"
    ) as f:
        json.dump(
            {
                "repository": f"https://github.com/{REPOSITORY}",
                "ref": args.ref,
                "commit": commit["sha"],
                "commit_date": commit["date"],
                "commit_message": commit["message"],
                "downloaded_at": datetime.now(UTC).isoformat(timespec="seconds"),
                "files": files,
            },
            f,
            indent=2,
        )
        f.write("\n")
    print(f"== Wrote {len(files)} files and cosmos_source.json to {args.package_dir}")


if __name__ == "__main__":
    try:
        main()
    except (requests.RequestException, ValueError) as error:
        sys.exit(f"== COSMoS download failed: {error}")
