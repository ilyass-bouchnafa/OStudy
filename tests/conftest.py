def make_chunk(uid: str, text: str = "texte", **meta) -> dict:
    """Chunk au format produit par qdrant_store.hybrid_search()."""
    metadata = {
        "chunk_uid": uid,
        "source": meta.pop("source", "cours.pdf"),
        "page": meta.pop("page", 1),
        **meta,
    }
    return {"text": text, "metadata": metadata}
