import pytest

from src.config import CHUNK_SIZE
from src.ingestion import chunker
from src.ingestion.chunker import _split_into_sections, chunk_pages, strip_repeated_lines


def _page(text: str, page: int = 1, fmt: str = "pdf", path: str = "SE/Chap2_SGF.pdf") -> dict:
    return {"text": text, "page": page, "source": path.rsplit("/", 1)[-1], "total_pages": 3,
            "drive_id": "DRV1", "drive_path": path, "file_format": fmt}


LONG = "Le systeme de gestion de fichiers organise les donnees sur le disque en blocs. " * 4


def test_short_section_is_kept_intact_with_its_title():
    chunks = chunk_pages([_page(f"1.2 Allocation des blocs\n{LONG}")])
    assert len(chunks) == 1
    assert chunks[0]["metadata"]["section_title"] == "1.2 Allocation des blocs"


def test_chunk_uid_is_built_from_drive_id_page_and_index():
    chunks = chunk_pages([_page(LONG, page=2), _page(LONG, page=3)])
    assert [c["metadata"]["chunk_uid"] for c in chunks] == ["DRV1_p2_c0", "DRV1_p3_c0"]


def test_long_section_is_split_below_chunk_size():
    chunks = chunk_pages([_page("1. Long\n" + "mot " * 1000)])
    assert len(chunks) > 1
    assert all(len(c["text"]) <= CHUNK_SIZE for c in chunks)


def test_numbered_list_items_are_not_headings():
    text = "Les filtres lineaires :\n1. Moyenneur qui lisse l'image\n2. Gaussien qui pondere les voisins"
    assert len(chunk_pages([_page(text)])) == 1


def test_table_of_contents_is_not_a_series_of_headings():
    text = "1.1 Introduction\n1.2 Definitions\n1.3 Allocation\n" + LONG
    assert all(s["title"] is None for s in _split_into_sections(text))


def test_sentence_starting_with_a_number_is_not_a_heading():
    text = "2. Le processus attend que le verrou passe a 0 avant d'entrer en section critique.\n" + LONG
    assert all(s["title"] is None for s in _split_into_sections(text))


def test_markdown_headings_only_count_in_markdown_files():
    text = "# Filtre non lineaire le plus utilise : le filtre median\n# Remplace la valeur d'un pixel\n" + LONG
    assert all(s["title"] is None for s in _split_into_sections(text, allow_markdown=False))
    assert _split_into_sections("# Titre\n" + LONG, allow_markdown=True)[0]["title"] == "Titre"


def test_noise_fragments_are_dropped_and_small_ones_merged():
    text = f"1. Introduction\n{LONG}\n2. Bref\nUne phrase courte.\n3. Fin\n94"
    chunks = chunk_pages([_page(text)])
    assert len(chunks) == 1                              # "2. Bref" fusionne, "94" supprime
    assert "Une phrase courte." in chunks[0]["text"]
    assert not chunks[0]["text"].rstrip().endswith("94")


def test_chunks_never_cross_pages():
    chunks = chunk_pages([_page("Slide un tres courte.", page=1), _page("Slide deux tres courte.", page=2)])
    assert [c["metadata"]["page"] for c in chunks] == [1, 2]


def test_repeated_headers_and_footers_are_removed():
    pages = [_page(f"FONDAMENTAUX BIGDATA ENSA KENITRA\nContenu propre a la page {i} {LONG}\nPr. AMINE {i}", page=i)
             for i in range(1, 6)]
    cleaned = strip_repeated_lines(pages)
    assert all("ENSA KENITRA" not in p["text"] and "Pr. AMINE" not in p["text"] for p in cleaned)
    assert all(f"page {p['page']}" in p["text"] for p in cleaned)


def test_short_documents_keep_their_repeated_lines():
    pages = [_page(f"Titre commun du cours\n{LONG}", page=i) for i in (1, 2)]
    assert strip_repeated_lines(pages) == pages


def test_context_header_names_folder_file_and_section():
    (chunk,) = chunk_pages([_page(f"3. Allocation contigue\n{LONG}")])
    assert chunk["metadata"]["context_header"] == "SE/Chap2_SGF — 3. Allocation contigue"


@pytest.mark.parametrize("enabled, expected_prefix", [(True, "SE/Chap2_SGF"), (False, "Le systeme")])
def test_retrieval_text_respects_the_contextual_header_flag(monkeypatch, enabled, expected_prefix):
    from src.retrieval import document_text

    monkeypatch.setattr(document_text, "CONTEXTUAL_HEADER", enabled)
    (chunk,) = chunk_pages([_page(LONG)])
    assert document_text.retrieval_text(chunk).startswith(expected_prefix)


def test_version_is_exposed_for_evaluation_snapshots():
    assert chunker.CHUNKER_VERSION == 2
