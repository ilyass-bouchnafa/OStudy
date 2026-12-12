"""
src/ingestion/chunk_identity.py

Unique identifier of a chunk.

Why not the file name?
----------------------
    chunk_id = f"{source}_p{page}_c{chunk_index}"

`source` is the NAME of the file (e.g. "TD1.pdf"). If two files are called
"TD1.pdf" in two Drive folders (very frequent: a student keeps one in
"Semestre 5/" AND one in "Semestre 6/Rappels/"), both produce EXACTLY the same
identifier for their page 1 / chunk 0: deleting or updating one overwrites the
chunks of the OTHER, and the context can mix or lose passages of a document
that was never touched.

The `drive_id` (unique identifier given by Google Drive, never reused even if
the file is renamed or moved) is therefore the root of the identifier:

    chunk_uid = f"{drive_id}_p{page}_c{chunk_index}"

It is carried from gdrive_loader.py to file_router.py, chunker.py and
qdrant_store.py. The file name ("source") is still shown to the user (in the
citations), but is never used as an identity key.
"""


def build_chunk_uid(drive_id: str, page: int, chunk_index: int) -> str:
    """
    Builds the unique and stable identifier of a chunk.

    drive_id is the Google Drive identifier of the file (the "id" field returned
    by the Drive API), NOT the file name. It never changes, even if the user
    renames or moves the file in their Drive.
    """
    if not drive_id:
        raise ValueError(
            "drive_id manquant : un chunk ne peut pas etre identifie de "
            "facon stable sans l'id Drive du fichier source."
        )
    return f"{drive_id}_p{page}_c{chunk_index}"
