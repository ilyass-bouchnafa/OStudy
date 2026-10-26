import io
import logging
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

    uploaded = service.files().create(
        body=file_metadata,
        media_body=media,
        fields="id, name, webViewLink, modifiedTime"
    ).execute()

    logger.info(f"✅ Uploaded: {uploaded['name']} (id: {uploaded['id']})")
    return uploaded

def upload_and_ingest(
        file_bytes: bytes,
        file_name: str,
        file_extension: str
) -> dict:
    
    from src.ingestion.sync_manager import ingest_drive_file, refresh_bm25_stats

    result = {"upload": None, "chunks": 0, "error": None}

    try:
        uploaded = upload_file_to_drive(file_bytes, file_name, file_extension)
        result["upload"] = uploaded
        logger.info(f"Drive upload OK: {uploaded['name']}")
    except Exception as e:
        result["error"] = f"Drive upload error: {str(e)}"
        logger.error(result["error"])
        return result
    
    try:
        # Meme chemin qu'un fichier synchronise : le fichier est uploade a la
        # racine du dossier Drive, donc son chemin Drive est son nom.
        file_meta = {
            "id": uploaded["id"],
            "name": uploaded["name"],
            "path": uploaded["name"],
            "format": file_extension.lower().strip("."),
            "modifiedTime": uploaded.get("modifiedTime", ""),
        }
        n_chunks = ingest_drive_file(file_meta, file_bytes)
        refresh_bm25_stats()
        result["chunks"] = n_chunks
        logger.info(f"Ingestion OK: {n_chunks} chunks")
    
    except Exception as e:
        result["error"] = f"Upload OK but ingestion error: {str(e)}"
        logger.warning(result["error"])

    return result