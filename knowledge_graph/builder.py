from types import SimpleNamespace

from .extractor import candidate_sentences, extract_group
from .schema import Chunk


def as_chunk(doc, deployment=""):
    from utils.config import deployment_id

    m = doc.metadata
    explicit = deployment_id(m)
    if deployment and explicit and deployment != explicit:
        raise ValueError("文档部署与当前实例不符")
    return Chunk(
        deployment=deployment or explicit,
        uid=m.get("chunk_uid") or f"{m['source']}#{m['chunk_index']}",
        source=m["source"],
        file_hash=m["file_hash"],
        text=doc.page_content,
        section=m.get("section", ""),
        page=m.get("page"),
    )


def original_chunks(collection, deployment):
    """An incomplete vector record cannot verify a quote, but need not disable the graph."""
    for text, meta in zip(collection.get("documents") or [], collection.get("metadatas") or []):
        if not isinstance(meta, dict) or not isinstance(text, str) or not text.strip():
            continue
        try:
            chunk = as_chunk(SimpleNamespace(page_content=text, metadata=meta), deployment)
        except (KeyError, ValueError):
            continue
        yield chunk


class Builder:
    def __init__(self, store, extractor):
        self.store, self.extractor = store, extractor

    def build(self, documents, progress=None):
        chunks = [as_chunk(doc, self.store.deployment) for doc in documents]
        if len({c.storage_uid for c in chunks}) != len(chunks):
            raise ValueError("ambiguous chunk ids")
        with self.store.lock:
            known = self.store.known()
            todo = [c for c in chunks if known.get(c.storage_uid) != self.store.digest(c)]
            total = len(todo)
            while todo:
                group = [todo.pop(0)]
                size = sum(map(len, candidate_sentences(group[0].text)))
                while (todo and todo[0].file_hash == group[0].file_hash
                       and todo[0].deployment == group[0].deployment and len(group) < 12):
                    size += sum(map(len, candidate_sentences(todo[0].text)))
                    if size > 900:
                        break
                    group.append(todo.pop(0))
                batches = extract_group(self.extractor, [c.text for c in group])
                for chunk, batch in zip(group, batches, strict=True):
                    self.store.stage(chunk, batch)
                if progress:
                    progress(total - len(todo), total)
            if chunks:
                self.store.publish(chunks)
        return total

    def remove_document(self, source):
        self.store.remove_document(source)
