import os
import threading
import uuid
import chromadb
from blueprints.config import get_knowledge_db_path
from blueprints.ai_models import embed_texts, EMBEDDING_MODEL_NAME

COLLECTION_NAME = "document_knowledge_bge_m3"
NEWS_COLLECTION_NAME = "rss_news_bge_m3"
NEWS_SOURCE_PREFIX = "RSS_"
NEWS_MIGRATION_MARKER = ".rss_news_split_done"
KIND_DOCUMENTS = "documents"
KIND_NEWS = "news"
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


def _create_collection(client, name):
    return client.get_or_create_collection(
        name=name,
        metadata={"hnsw:space": "cosine", "embedding_model": EMBEDDING_MODEL_NAME},
    )


def _split_news_out(path, documents, news):
    marker = os.path.join(path, NEWS_MIGRATION_MARKER)
    if os.path.exists(marker):
        return
    try:
        data = documents.get(include=["documents", "metadatas", "embeddings"])
        ids = data.get("ids") or []
        docs = data.get("documents")
        metas = data.get("metadatas")
        embeds = data.get("embeddings")
        docs = list(docs) if docs is not None else []
        metas = list(metas) if metas is not None else []
        embeds = list(embeds) if embeds is not None else []
        selected = [
            i for i, meta in enumerate(metas)
            if meta and str(meta.get("source", "")).startswith(NEWS_SOURCE_PREFIX)
        ]
        for start in range(0, len(selected), EMBED_BATCH_SIZE):
            batch = selected[start:start + EMBED_BATCH_SIZE]
            news.add(
                ids=[ids[i] for i in batch],
                documents=[docs[i] for i in batch],
                metadatas=[metas[i] for i in batch],
                embeddings=[list(embeds[i]) for i in batch],
            )
            documents.delete(ids=[ids[i] for i in batch])
        with open(marker, "w", encoding="utf-8") as marker_file:
            marker_file.write(f"Moved {len(selected)} RSS chunks to {NEWS_COLLECTION_NAME}.\n")
        if selected:
            print(f"Knowledge base: moved {len(selected)} RSS chunks to the news collection.")
    except Exception as exc:
        print(f"News collection migration warning: {exc}")


def _get_collection(kind=KIND_DOCUMENTS):
    path = os.path.abspath(get_knowledge_db_path())
    with _collection_lock:
        collections = _collections.get(path)
        if collections is None:
            client = _clients.get(path)
            if client is None:
                client = chromadb.PersistentClient(path=path)
                _clients[path] = client
            documents = _create_collection(client, COLLECTION_NAME)
            _migrate_legacy_collection(client, documents)
            news = _create_collection(client, NEWS_COLLECTION_NAME)
            _split_news_out(path, documents, news)
            collections = {KIND_DOCUMENTS: documents, KIND_NEWS: news}
            _collections[path] = collections
        return collections[kind]


def _kind_for_source(source):
    return KIND_NEWS if str(source or "").startswith(NEWS_SOURCE_PREFIX) else KIND_DOCUMENTS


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
        collection = _get_collection(_kind_for_source(filename))
        for batch, embeddings in prepared:
            collection.add(
                embeddings=embeddings,
                documents=batch,
                metadatas=[{"source": filename} for _ in batch],
                ids=[str(uuid.uuid4()) for _ in batch],
            )
    return True


def search_knowledge_base_entries(query, n_results=3, kind=KIND_DOCUMENTS):
    emb = get_embedding(query)
    if not emb:
        return []
    collection = _get_collection(kind)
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


def search_news_entries(query, n_results=3):
    return search_knowledge_base_entries(query, n_results, kind=KIND_NEWS)


def get_all_sources(kind=KIND_DOCUMENTS):
    results = _get_collection(kind).get(include=['metadatas'])
    sources = set()
    for meta in results.get('metadatas', []):
        if meta and 'source' in meta:
            sources.add(meta['source'])
    return list(sources)


def delete_document_by_source(source):
    with _write_lock:
        _get_collection(_kind_for_source(source)).delete(where={"source": source})


def get_document_content(source):
    results = _get_collection(_kind_for_source(source)).get(where={"source": source}, include=['documents'])
    docs = results.get('documents', [])
    return "\n\n--- Chunk Separator ---\n\n".join(docs)
