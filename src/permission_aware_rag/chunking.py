from permission_aware_rag.models import Chunk, Document

CHUNK_SIZE = 600


def chunk_text(text: str, size: int, overlap: int) -> list[str]:
    if size <= 0 or overlap < 0:
        msg = "size måste vara större än 0 och overlap får inte vara negativt"
        raise ValueError(msg)
    if overlap >= size:
        msg = "overlap måste vara mindre än size"
        raise ValueError(msg)
    if not text:
        return []
    chunks: list[str] = []
    start = 0
    while True:
        chunks.append(text[start:start + size])
        if start + size >= len(text):
            break
        start += size - overlap
    return chunks


def chunk_document(
    doc: Document, position: int, size: int = CHUNK_SIZE, overlap: int = 100,
) -> list[Chunk]:
    pieces = chunk_text(doc.text, size, overlap)
    return [
        Chunk(
            chunk_id=f"{doc.id}-p{position}-c{index}",
            doc_id=doc.id,
            title=doc.title,
            classification=doc.classification,
            allowed_groups=list(doc.allowed_groups),
            index=index,
            text=piece,
        )
        for index, piece in enumerate(pieces)
    ]


def chunk_all(documents: list[Document]) -> list[Chunk]:
    result: list[Chunk] = []
    for position, doc in enumerate(documents):
        result.extend(chunk_document(doc, position))
    return result
