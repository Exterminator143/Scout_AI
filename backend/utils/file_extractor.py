"""
backend/utils/file_extractor.py

Shared text-extraction helper for any route that accepts an uploaded file
(job descriptions in Agent 1, resumes in Agent 2). Keeps the extraction
logic — and its failure modes — in one place instead of duplicated per
blueprint.
"""

from werkzeug.datastructures import FileStorage
import pypdf
import docx # pyright: ignore[reportMissingImports]

ALLOWED_EXTENSIONS = {"pdf", "docx", "txt"}
MAX_FILE_SIZE_MB = 10


def _get_extension(filename: str) -> str:
    return filename.rsplit(".", 1)[-1].lower() if "." in filename else ""


def extract_text_from_file(file: FileStorage) -> dict:
    """
    Extract raw text from an uploaded FileStorage object.

    Returns:
        {"success": True, "text": str} on success
        {"success": False, "error": str} on failure

    Never raises — every route calling this checks extraction["success"]
    the same way, matching the pattern used in the Agent 1 jobs blueprint.
    """
    if not file or file.filename == "":
        return {"success": False, "error": "No file provided"}

    ext = _get_extension(file.filename)
    if ext not in ALLOWED_EXTENSIONS:
        return {
            "success": False,
            "error": f"Unsupported file type '.{ext}'. Allowed: {', '.join(ALLOWED_EXTENSIONS)}",
        }

    file.stream.seek(0, 2)  # seek to end
    size_mb = file.stream.tell() / (1024 * 1024)
    file.stream.seek(0)
    if size_mb > MAX_FILE_SIZE_MB:
        return {"success": False, "error": f"File exceeds {MAX_FILE_SIZE_MB}MB limit"}

    try:
        if ext == "pdf":
            reader = pypdf.PdfReader(file.stream)
            text = "\n".join(page.extract_text() or "" for page in reader.pages)
        elif ext == "docx":
            document = docx.Document(file.stream)
            text = "\n".join(p.text for p in document.paragraphs)
        else:  # txt
            text = file.stream.read().decode("utf-8", errors="ignore")

        text = text.strip()
        if not text:
            return {"success": False, "error": "No extractable text found in file"}

        return {"success": True, "text": text}

    except Exception as e:
        return {"success": False, "error": f"Failed to extract text: {str(e)}"}