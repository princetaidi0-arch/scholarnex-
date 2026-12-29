import io
import re
import zipfile
from html.parser import HTMLParser
from xml.etree import ElementTree as ET


MAX_ARCHIVE_BYTES = 30_000_000
MAX_ARCHIVE_MEMBERS = 2_000
MAX_TEXT_CHARS = 2_000_000


class ExtractionError(Exception):
    pass


class _TextOnlyHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self._ignored_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag.lower() in ("script", "style", "noscript", "svg", "iframe"):
            self._ignored_depth += 1

    def handle_endtag(self, tag):
        if tag.lower() in ("script", "style", "noscript", "svg", "iframe"):
            self._ignored_depth = max(0, self._ignored_depth - 1)

    def handle_data(self, data):
        if not self._ignored_depth:
            cleaned = data.strip()
            if cleaned:
                self.parts.append(cleaned)


def _bounded_text(text):
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if not text:
        raise ExtractionError("No readable text was extracted from this file.")
    if len(text) > MAX_TEXT_CHARS:
        text = text[:MAX_TEXT_CHARS]
    return text


def _extract_office(data, extension):
    if len(data) > MAX_ARCHIVE_BYTES:
        raise ExtractionError("Office file exceeds the archive size limit.")
    required = "word/document.xml" if extension == ".docx" else "ppt/presentation.xml"
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            members = archive.infolist()
            if len(members) > MAX_ARCHIVE_MEMBERS:
                raise ExtractionError("Office file contains too many archive entries.")
            if sum(item.file_size for item in members) > MAX_ARCHIVE_BYTES:
                raise ExtractionError("Expanded Office file exceeds the archive size limit.")
            if archive.testzip() is not None or required not in archive.namelist():
                raise ExtractionError("Office file is incomplete or invalid.")
            if extension == ".docx":
                names = [required]
            else:
                names = sorted(
                    (
                        item.filename
                        for item in members
                        if re.fullmatch(r"ppt/slides/slide\d+\.xml", item.filename)
                    ),
                    key=lambda name: int(re.search(r"slide(\d+)", name).group(1)),
                )
            parts = []
            for name in names:
                root = ET.fromstring(archive.read(name))
                parts.extend(text.strip() for text in root.itertext() if text.strip())
    except (zipfile.BadZipFile, ET.ParseError, OSError, RuntimeError) as error:
        raise ExtractionError("Office file could not be opened safely.") from error
    return _bounded_text("\n".join(parts))


def _extract_pdf(data):
    try:
        from pypdf import PdfReader
    except ImportError as error:
        raise ExtractionError("PDF text extraction requires the declared pypdf dependency.") from error
    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
        if reader.is_encrypted:
            raise ExtractionError("Password-protected PDFs cannot be indexed.")
        if len(reader.pages) > 2_000:
            raise ExtractionError("PDF exceeds the page limit.")
        pages = []
        for page in reader.pages:
            text = page.extract_text()
            if text:
                pages.append(text)
    except ExtractionError:
        raise
    except Exception as error:
        raise ExtractionError("PDF could not be parsed.") from error
    return _bounded_text("\n\n".join(pages))


def extract_document_text(filename, data):
    if not isinstance(data, bytes) or not data:
        raise ExtractionError("The uploaded file is empty.")
    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    extension = "." + extension if extension else ""
    if data.startswith(b"%PDF-"):
        return _extract_pdf(data)
    if extension in (".docx", ".pptx"):
        return _extract_office(data, extension)
    if extension in (".txt", ".md", ".csv"):
        try:
            return _bounded_text(data.decode("utf-8-sig"))
        except UnicodeDecodeError as error:
            raise ExtractionError("Text file must use UTF-8 encoding.") from error
    if extension in (".html", ".htm"):
        try:
            parser = _TextOnlyHTML()
            parser.feed(data.decode("utf-8-sig"))
            parser.close()
        except (UnicodeDecodeError, ValueError) as error:
            raise ExtractionError("HTML file could not be read.") from error
        return _bounded_text("\n".join(parser.parts))
    raise ExtractionError(
        "Supported formats are PDF, DOCX, PPTX, HTML, TXT, MD, and CSV."
    )
