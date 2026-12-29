import argparse
import json
import os

from backend.config import AppConfig
from backend.database import connection_scope, initialize
from backend.document_extractor import ExtractionError, extract_document_text
from backend.knowledge import build_catalog_source_map, index_verified_source


def main():
    parser = argparse.ArgumentParser(
        description="Index text from verified local study materials for ScholarSync RAG."
    )
    parser.add_argument("--audit", required=True, help="Path to the saved download_audit.json")
    parser.add_argument(
        "--catalog",
        default=os.path.join("public", "data", "catalog.json"),
        help="Path to the generated source catalog.",
    )
    parser.add_argument("--database", help="Override DATABASE_PATH.")
    args = parser.parse_args()

    config = AppConfig.from_env()
    database_path = args.database or config.database_path
    with open(args.audit, encoding="utf-8") as handle:
        audit = json.load(handle)
    with open(args.catalog, encoding="utf-8") as handle:
        catalog = json.load(handle)
    sources = build_catalog_source_map(catalog)
    initialize(database_path)

    counts = {"indexed": 0, "skipped": 0, "failed": 0}
    for row in audit:
        source = sources.get(row.get("id"))
        if row.get("state") != "verified" or not source:
            counts["skipped"] += 1
            continue
        local_path = row.get("local")
        if not local_path or not os.path.isfile(local_path):
            print("SKIP missing local copy:", row.get("path", "[unknown]"))
            counts["skipped"] += 1
            continue
        try:
            with open(local_path, "rb") as handle:
                content = extract_document_text(row.get("name", ""), handle.read(30_000_001))
            with connection_scope(database_path) as connection:
                result = index_verified_source(connection, None, source, content)
            print(
                "INDEXED",
                row["path"],
                "chunks=" + str(result["chunkCount"]),
                "characters=" + str(result["contentCharacters"]),
            )
            counts["indexed"] += 1
        except ExtractionError as error:
            print("SKIP", row.get("path", "[unknown]"), str(error))
            counts["skipped"] += 1
        except OSError as error:
            print("FAILED", row.get("path", "[unknown]"), str(error))
            counts["failed"] += 1
    print("Index totals:", json.dumps(counts, ensure_ascii=True, sort_keys=True))


if __name__ == "__main__":
    main()
