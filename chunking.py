from models import Chunk

CHUNK_SIZE = 600


def chunk_text(text, size, overlap):
    if size <= 0 or overlap < 0:
        raise ValueError(
            "size måste vara större än 0 och overlap får inte vara negativt"
        )
    if overlap >= size:
        raise ValueError("overlap måste vara mindre än size")
    if not text:
        return []
    chunks = []
    start = 0
    while True:
        chunks.append(text[start:start + size])
        if start + size >= len(text):
            break
        start += size - overlap
    return chunks


def chunk_document(doc, position, size=CHUNK_SIZE, overlap=100):
    pieces = chunk_text(doc.text, size, overlap)
    result = []
    for index, piece in enumerate(pieces):
        chunk = Chunk(
            chunk_id=f"{doc.id}-p{position}-c{index}",
            doc_id=doc.id,
            title=doc.title,
            classification=doc.classification,
            allowed_groups=list(doc.allowed_groups),
            index=index,
            text=piece,
        )
        result.append(chunk)
    return result


def chunk_all(documents):
    result = []
    for position, doc in enumerate(documents):
        result.extend(chunk_document(doc, position))
    return result
