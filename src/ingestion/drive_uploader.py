import io
import logging
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseUpload
from src.ingestion.gdrive_loader import get_drive_service
from src.config import GOOGLE_DRIVE_FOLDER_ID

logger = logging.getLogger(__name__)

EXTENSION_TO_MIME = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}

def upload_file_to_drive(
    file_bytes: bytes,
    file_name: str,
    file_extension: str
) -> dict:
    service = get_drive_service()

    mime_type = EXTENSION_TO_MIME.get(
        file_extension.lower(), 
        "application/octet-stream"
    )

    file_metadata = {
        "name": file_name,
        "parents": [GOOGLE_DRIVE_FOLDER_ID]
    }

    media = MediaIoBaseUpload(
        io.BytesIO(file_bytes),
        mimetype=mime_type,
        resumable=True    # Allows large file uploads
    )

    logger.info(f"Drive upload: {file_name} ({mime_type})")

    try:
        uploaded = service.files().create(
            body=file_metadata,
            media_body=media,
            fields="id, name, webViewLink, modifiedTime"
        ).execute()
    except HttpError as e:
        # Scope drive.file: the application only writes the files it creates; Google may
        # refuse to add some to a folder it did not create itself.
        if e.resp.status == 403:
            raise PermissionError(
                "Google Drive refused to add the file to the indexed folder (403): "
                "the app may only write files it creates.") from e
        raise

    logger.info(f"✅ Uploaded: {uploaded['name']} (id: {uploaded['id']})")
    return uploaded
