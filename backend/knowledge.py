import hashlib
import re
import uuid

from .database import immediate_transaction, utc_now, write_audit


MAX_SOURCE_TEXT = 2_000_000
CHUNK_SIZE = 1_200
CHUNK_OVERLAP = 160


def build_catalog_source_map(catalog):
    sources = {}
    for course in catalog.get("courses", []):
        for category in ("materials", "pastQuestions"):
            for item in course.get(category, []):
                if item.get("status") == "verified":
                    sources[item["id"]] = {
                        "id": item["id"],
                        "title": item["sourceTitle"],
                        "url": item["sourceUrl"],
                        "course": course["name"],
                        "category": item["category"],
                    }
    return sources


def _clean_text(content):
    if not isinstance(content, str):
        raise ValueError("Material text must be plain text.")
    content = content.replace("\x00", "").strip()
    if not 50 <= len(content) <= MAX_SOURCE_TEXT:
        raise ValueError("Material text must be between 50 and 200000 characters.")
    if any(ord(char) < 32 and char not in "\n\r\t" for char in content):
        raise ValueError("Material text contains unsupported control characters.")
    return content


def _split_chunks(content):
    content = re.sub(r"[ \t]+", " ", content)
    content = re.sub(r"\n{3,}", "\n\n", content)
    chunks = []
    start = 0
    while start < len(content):
        end = min(start + CHUNK_SIZE, len(content))
        if end < len(content):
            boundary = max(
                content.rfind("\n\n", start, end),
                content.rfind(". ", start, end),
                content.rfind(" ", start, end),
            )
            if boundary > start + CHUNK_SIZE // 2:
                end = boundary + 1
        chunk = content[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= len(content):
            break
        start = max(start + 1, end - CHUNK_OVERLAP)
    return chunks


def index_verified_source(connection, actor_id, source, content, access_tier="free"):
    if access_tier not in ("free", "premium"):
        raise ValueError("Access tier must be free or premium.")
    content = _clean_text(content)
    chunks = _split_chunks(content)
    now = utc_now()
    content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
    with immediate_transaction(connection):
        connection.execute(
            "DELETE FROM academic_chunks WHERE source_id = ?", (source["id"],)
        )
        for index, chunk in enumerate(chunks):
            connection.execute(
                """
                INSERT INTO academic_chunks
                    (id, source_id, source_title, source_url, course_name,
                     access_tier, chunk_index, content, content_hash, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(uuid.uuid4()),
                    source["id"],
                    source["title"],
                    source["url"],
                    source["course"],
                    access_tier,
                    index,
                    chunk,
                    content_hash,
                    now,
                ),
            )
        write_audit(
            connection,
            actor_id,
            "academic_source.indexed",
            "academic_source",
            source["id"],
            {
                "chunk_count": len(chunks),
                "content_characters": len(content),
                "content_sha256": content_hash,
                "access_tier": access_tier,
            },
        )
    return {"chunkCount": len(chunks), "contentCharacters": len(content)}


def create_premium_resource(connection, actor_id, title, course_name, content):
    if not isinstance(title, str):
        raise ValueError("Enter a resource title.")
    title = title.strip()
    if not 2 <= len(title) <= 180:
        raise ValueError("Resource title must be between 2 and 180 characters.")
    if not isinstance(course_name, str) or len(course_name.strip()) > 120:
        raise ValueError("Course name must not exceed 120 characters.")
    course_name = course_name.strip()
    content = _clean_text(content)
    chunks = _split_chunks(content)
    resource_id = "premium-" + str(uuid.uuid4())
    content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
    now = utc_now()
    with immediate_transaction(connection):
        connection.execute(
            """
            INSERT INTO premium_resources
                (id, title, course_name, content, content_hash, created_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (resource_id, title, course_name, content, content_hash, actor_id, now),
        )
        for index, chunk in enumerate(chunks):
            connection.execute(
                """
                INSERT INTO academic_chunks
                    (id, source_id, source_title, source_url, course_name, access_tier,
                     chunk_index, content, content_hash, created_at)
                VALUES (?, ?, ?, '', ?, 'premium', ?, ?, ?, ?)
                """,
                (
                    str(uuid.uuid4()),
                    resource_id,
                    title,
                    course_name,
                    index,
                    chunk,
                    content_hash,
                    now,
                ),
            )
        write_audit(
            connection,
            actor_id,
            "premium_resource.created",
            "premium_resource",
            resource_id,
            {
                "chunk_count": len(chunks),
                "content_characters": len(content),
                "content_sha256": content_hash,
            },
        )
    return {"id": resource_id, "chunkCount": len(chunks)}


def list_premium_resources(connection):
    return connection.execute(
        """
        SELECT id, title, course_name, created_at
        FROM premium_resources ORDER BY created_at DESC LIMIT 200
        """
    ).fetchall()


def get_premium_resources_for_student(connection):
    return connection.execute(
        """
        SELECT id, title, course_name, content, created_at
        FROM premium_resources ORDER BY title COLLATE NOCASE LIMIT 200
        """
    ).fetchall()


def remove_source(connection, actor_id, source_id):
    with immediate_transaction(connection):
        result = connection.execute(
            "DELETE FROM academic_chunks WHERE source_id = ?", (source_id,)
        )
        write_audit(
            connection,
            actor_id,
            "academic_source.removed",
            "academic_source",
            source_id,
            {"deleted_chunks": result.rowcount},
        )
        return result.rowcount
