import pytest

from src.config import CHUNK_SIZE
from src.ingestion.chunker import chunk_pages


def _page(text: str, page: int = 1) -> dict:
    return {"text": text, "page": page, "source": "TI.pdf", "total_pages": 3, "drive_id": "DRV1"}


def test_short_section_is_kept_intact_with_its_title():
    chunks = chunk_pages([_page("## Filtres\nUn filtre modifie une image a l'aide d'un noyau.")])
    assert len(chunks) == 1
    assert chunks[0]["metadata"]["section_title"] == "Filtres"


def test_chunk_uid_is_built_from_drive_id_page_and_index():
    chunks = chunk_pages([_page("## A\n" + "x " * 30, page=2), _page("## B\n" + "y " * 30, page=3)])
    assert [c["metadata"]["chunk_uid"] for c in chunks] == ["DRV1_p2_c0", "DRV1_p3_c0"]


def test_long_section_is_split_below_chunk_size():
    chunks = chunk_pages([_page("## Long\n" + "mot " * 1000)])
    assert len(chunks) > 1
    assert all(len(c["text"]) <= CHUNK_SIZE for c in chunks)


@pytest.mark.xfail(reason="TODO 3.1 : les items de liste numerotee sont pris pour des titres", strict=True)
def test_numbered_list_items_are_not_headings():
    text = "Les filtres lineaires :\n1. Moyenneur qui lisse l'image\n2. Gaussien qui pondere les voisins"
    assert len(chunk_pages([_page(text)])) == 1
