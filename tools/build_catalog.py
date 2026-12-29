import argparse
import json
import os
import re
import unicodedata
from collections import Counter


def display_name(name):
    normalized = unicodedata.normalize("NFKC", name)
    return os.path.splitext(normalized)[0].strip()


def display_level(path):
    source_name = path.split("/")[0].strip()
    match = re.match(r"^(\d{3})lvl(?:\b|$)", source_name, re.IGNORECASE)
    return f"{match.group(1)}lvl" if match else source_name


def display_semester(name):
    normalized = name.strip().casefold()
    if normalized == "1st semester":
        return "1st Semester"
    if normalized == "2nd semester":
        return "2nd Semester"
    return name.strip()


def classify_file(record):
    path = record["path"].lower()
    if re.search(r"past questions|pqs", path):
        return "past_question"
    if os.path.splitext(record["name"])[1].lower() in (".jpg", ".jpeg", ".png"):
        return "image_asset"
    return "course_material"


def main():
    parser = argparse.ArgumentParser(
        description="Build a source-only catalog from the saved Google Drive inventory."
    )
    parser.add_argument("--inventory", required=True, help="Path to inventory.json")
    parser.add_argument("--audit", required=True, help="Path to download_audit.json")
    parser.add_argument("--output", required=True, help="Path to write catalog.json")
    args = parser.parse_args()

    with open(args.inventory, encoding="utf-8") as handle:
        inventory = json.load(handle)
    with open(args.audit, encoding="utf-8") as handle:
        audit = json.load(handle)

    audit_by_id = {row["id"]: row for row in audit if row.get("id")}
    source_files = {}
    for row in inventory["files"]:
        status = audit_by_id.get(row["id"], {}).get("state", "not_verified")
        file_type = os.path.splitext(row["name"])[1].lower().lstrip(".")
        if not file_type:
            file_type = "unknown"
        source_files[row["id"]] = {
            "id": row["id"],
            "sourceTitle": row["name"],
            "title": display_name(row["name"]),
            "path": row["path"],
            "type": file_type,
            "category": classify_file(row),
            "status": status,
            "sourceUrl": f"https://drive.google.com/file/d/{row['id']}/view",
        }

    folder_rows = inventory.get("folders", [])
    semester_roots = [
        row
        for row in folder_rows
        if row.get("name", "").lower() in ("1st semester", "2nd semester")
    ]
    image_roots = [
        row for row in folder_rows if row.get("name", "").lower() == "images"
    ]

    courses = []
    matched_file_ids = set()
    course_folder_paths = []
    for root in semester_roots:
        root_path = root["path"]
        direct_courses = [
            row
            for row in folder_rows
            if row["path"].startswith(root_path + "/")
            and row["path"] == root_path + "/" + row["name"]
        ]
        for course_folder in direct_courses:
            course_path = course_folder["path"]
            matching_files = [
                source_files[row["id"]]
                for row in inventory["files"]
                if row["path"].startswith(course_path + "/")
            ]
            matching_files.sort(key=lambda row: (row["category"], row["title"].casefold()))
            matched_file_ids.update(row["id"] for row in matching_files)
            course_folder_paths.append(course_path)
            notes = [
                row for row in matching_files
                if row["category"] == "course_material"
            ]
            questions = [
                row for row in matching_files
                if row["category"] == "past_question"
            ]
            images = [
                row for row in matching_files
                if row["category"] == "image_asset"
            ]
            verified_count = sum(row["status"] == "verified" for row in matching_files)
            courses.append({
                "id": course_folder["id"],
                "name": course_folder["name"],
                "level": display_level(root_path),
                "semester": display_semester(root["name"]),
                "semesterPath": root_path,
                "folderUrl": f"https://drive.google.com/drive/folders/{course_folder['id']}",
                "fileCount": len(matching_files),
                "verifiedCount": verified_count,
                "pendingCount": len(matching_files) - verified_count,
                "materialCount": len(notes),
                "pastQuestionCount": len(questions),
                "imageCount": len(images),
                "status": "verified_material_available" if verified_count else "awaiting_verified_material",
                "topicsFromSourceTitles": list(dict.fromkeys(row["title"] for row in notes)),
                "materials": notes,
                "pastQuestions": questions,
                "images": images,
            })

    image_records = []
    for root in image_roots:
        for row in inventory["files"]:
            if row["path"].startswith(root["path"] + "/"):
                image_records.append(source_files[row["id"]])
                matched_file_ids.add(row["id"])

    for row in inventory["files"]:
        if row["id"] in matched_file_ids:
            continue
        source_files[row["id"]]["category"] = "uncategorized_source"

    all_files = list(source_files.values())
    counts = Counter(row["status"] for row in all_files)
    category_counts = Counter(row["category"] for row in all_files)
    catalog = {
        "schemaVersion": 1,
        "institution": "Federal University of Technology Minna",
        "brand": "ScholarSync",
        "sourceFolderUrl": "https://drive.google.com/drive/folders/1yIhJSOjpCuaNwBWjcU5s4Zq77IIZM6H4",
        "generatedFrom": "Saved source inventory and per-file download audit",
        "contentPolicy": "Titles and categories come from the source inventory. No lesson or question text has been invented.",
        "summary": {
            "folderCount": len(folder_rows) + 1,
            "courseFolderCount": len(courses),
            "fileCount": len(all_files),
            "verifiedFileCount": counts["verified"],
            "failedFileCount": counts["failed"],
            "partialFileCount": counts["partial"],
            "notVerifiedFileCount": sum(
                count for status, count in counts.items()
                if status not in ("verified", "failed", "partial")
            ),
            "pastQuestionFileCount": category_counts["past_question"],
            "imageFileCount": category_counts["image_asset"],
        },
        "courses": sorted(
            courses,
            key=lambda row: (
                row["level"].casefold(),
                row["semester"].casefold(),
                row["name"].casefold(),
            ),
        ),
        "imageAssets": image_records,
        "otherSources": [
            row for row in all_files
            if row["category"] == "uncategorized_source"
        ],
    }

    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as handle:
        json.dump(catalog, handle, ensure_ascii=False, indent=2)
    print(json.dumps(catalog["summary"], ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
