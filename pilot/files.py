import hashlib
import re
from pathlib import PurePosixPath

from django.conf import settings
from django.core.exceptions import ValidationError

from .models import Attachment

ALLOWED_TYPES = {
    ".txt": "text/plain", ".md": "text/plain", ".tex": "text/plain",
    ".bib": "text/plain", ".lean": "text/plain", ".pdf": "application/pdf",
}


def safe_relative_path(path):
    return (
        0 < len(path) <= 240 and "\\" not in path and ":" not in path
        and not re.search(r"[\x00-\x1f\x7f]", path)
        and all(part not in {"", ".", ".."} and part == part.strip() for part in path.split("/"))
    )


def prepare_paths(files, paths):
    names = paths.splitlines() if paths else [file.name for file in files]
    if len(names) != len(files):
        raise ValidationError("Supply one relative path per file, in upload order.")
    seen = set()
    for path, upload in zip(names, files):
        if not safe_relative_path(path) or PurePosixPath(path).name != upload.name:
            raise ValidationError("Use safe relative file paths that end in the uploaded filename.")
        if path.casefold() in seen:
            raise ValidationError("Relative file paths must be distinct.")
        seen.add(path.casefold())
        suffix = PurePosixPath(path).suffix.lower()
        if suffix not in ALLOWED_TYPES:
            raise ValidationError("Supported extensions are .txt, .md, .tex, .bib, .lean and .pdf.")
        if suffix == ".pdf" and upload.read(5) != b"%PDF-":
            raise ValidationError("A PDF must begin with a PDF signature.")
        upload.seek(0)
    return names


def store(version, uploads, paths, created_paths):
    settings.PRIVATE_FILES.mkdir(mode=0o700, parents=True, exist_ok=True)
    for upload, path in zip(uploads, paths):
        attachment = Attachment(
            version=version, path=path, size=upload.size,
            media_type=ALLOWED_TYPES[PurePosixPath(path).suffix.lower()],
        )
        destination = settings.PRIVATE_FILES / str(attachment.key)
        digest = hashlib.sha256()
        with destination.open("xb") as output:
            created_paths.append(destination)
            for chunk in upload.chunks():
                digest.update(chunk)
                output.write(chunk)
        attachment.digest = digest.hexdigest()
        attachment.save()
