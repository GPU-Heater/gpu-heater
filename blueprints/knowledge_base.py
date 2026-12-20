import os
import threading
import uuid
import chromadb
from blueprints.config import get_knowledge_db_path
from blueprints.ai_models import embed_texts, EMBEDDING_MODEL_NAME

COLLECTION_NAME = "document_knowledge_bge_m3"
LEGACY_COLLECTION_NAME = "document_knowledge"
CHUNK_SIZE = 1000
EMBED_BATCH_SIZE = 32

_clients = {}
_collections = {}
_collection_lock = threading.RLock()
_write_lock = threading.RLock()


def _migrate_legacy_collection(client, collection):
    try:
        legacy = client.get_collection(name=LEGACY_COLLECTION_NAME)
    except Exception:
        return
    try:
        data = legacy.get(include=["documents", "metadatas"])
        documents = data.get("documents") or []
        metadatas = data.get("metadatas") or []
        pairs = [(doc, meta or {}) for doc, meta in zip(documents, metadatas) if doc]
        for start in range(0, len(pairs), EMBED_BATCH_SIZE):
            batch = pairs[start:start + EMBED_BATCH_SIZE]
            embeddings = embed_texts([doc for doc, _ in batch])
            collection.add(
                embeddings=embeddings,
                documents=[doc for doc, _ in batch],
                metadatas=[meta for _, meta in batch],
                ids=[str(uuid.uuid4()) for _ in batch],
            )
        client.delete_collection(name=LEGACY_COLLECTION_NAME)
        print(f"Knowledge base migrated to {EMBEDDING_MODEL_NAME}: {len(pairs)} chunks.")
    except Exception as exc:
        print(f"Knowledge base migration warning: {exc}")


def _get_collection():
    path = os.path.abspath(get_knowledge_db_path())
    with _collection_lock:
        collection = _collections.get(path)
        if collection is None:
            client = _clients.get(path)
            if client is None:
                client = chromadb.PersistentClient(path=path)
                _clients[path] = client
            collection = client.get_or_create_collection(
                name=COLLECTION_NAME,
                metadata={"hnsw:space": "cosine", "embedding_model": EMBEDDING_MODEL_NAME},
            )
            _migrate_legacy_collection(client, collection)
            _collections[path] = collection
        return collection


def get_embedding(text):
    try:
        vectors = embed_texts([text])
        return vectors[0] if vectors else []
    except Exception as e:
        print(f"Embedding Error: {e}")
        return []


def add_document_to_db(text, filename):
    chunks = [text[i:i + CHUNK_SIZE] for i in range(0, len(text), CHUNK_SIZE)]
    chunks = [chunk for chunk in chunks if chunk.strip()]
    if not chunks:
        return False
    prepared = []
    for start in range(0, len(chunks), EMBED_BATCH_SIZE):
        batch = chunks[start:start + EMBED_BATCH_SIZE]
        try:
            embeddings = embed_texts(batch)
        except Exception as e:
            print(f"Embedding Error: {e}")
            return False
        if not embeddings or len(embeddings) != len(batch):
            print(f"Embedding Error: no vectors returned for {filename}")
            return False
        prepared.append((batch, embeddings))
    with _write_lock:
        collection = _get_collection()
        for batch, embeddings in prepared:
            collection.add(
                embeddings=embeddings,
                documents=batch,
                metadatas=[{"source": filename} for _ in batch],
                ids=[str(uuid.uuid4()) for _ in batch],
            )
    return True


def search_knowledge_base_entries(query, n_results=3):
    emb = get_embedding(query)
    if not emb:
        return []
    collection = _get_collection()
    count = collection.count()
    if count == 0:
        return []
    results = collection.query(query_embeddings=[emb], n_results=min(n_results, count), include=["documents", "metadatas"])
    documents = (results.get("documents") or [[]])[0] or []
    metadatas = (results.get("metadatas") or [[]])[0] or []
    entries = []
    for index, document in enumerate(documents):
        if not document:
            continue
        meta = metadatas[index] if index < len(metadatas) and metadatas[index] else {}
        entries.append({"document": document, "source": meta.get("source", "")})
    return entries


def search_knowledge_base(query, n_results=3):
    return "\n\n".join(entry["document"] for entry in search_knowledge_base_entries(query, n_results))


def get_all_sources():
    results = _get_collection().get(include=['metadatas'])
    sources = set()
    for meta in results.get('metadatas', []):
        if meta and 'source' in meta:
            sources.add(meta['source'])
    return list(sources)


def delete_document_by_source(source):
    with _write_lock:
        _get_collection().delete(where={"source": source})


def get_document_content(source):
    results = _get_collection().get(where={"source": source}, include=['documents'])
    docs = results.get('documents', [])
    return "\n\n--- Chunk Separator ---\n\n".join(docs)
