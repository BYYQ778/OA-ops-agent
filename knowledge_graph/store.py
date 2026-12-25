"""SQLite is authoritative. Publish a new graph only after a successful commit."""

import hashlib
import json
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path
from threading import RLock

import networkx as nx

from utils.kg_store import KGStore
from .extractor import canonical, family, supported, validate_rows
from .schema import Chunk, RELATIONS
from .retriever import QueryMixin

CONTEXT_VERSION = "context1:"


def node_id(kind, name, scope):
    return hashlib.sha256(json.dumps([scope, kind, canonical(name)]).encode()).hexdigest()[:24]


def _insert(graph, fact, ref):
    scope = ref.get("deployment") or "doc:" + hashlib.sha256(
        json.dumps([ref["source"], ref["file_hash"]]).encode()
    ).hexdigest()
    ids = []
    for kind, name in [(fact.subject_type, fact.subject), (fact.object_type, fact.object)]:
        key = node_id(kind, name, scope)
        ids.append(key)
        if key not in graph:
            graph.add_node(key, type=kind, name=name, scope=scope, sources=[], frequency=0, aliases=[], description="文档关系")
        node = graph.nodes[key]
        node["frequency"] += 1
        for field, value in (("sources", ref["source"]), ("aliases", name)):
            if value not in node[field]:
                node[field].append(value)
    a, b = ids
    r = fact.relation
    if not graph.has_edge(a, b, r):
        graph.add_edge(
            a, b, key=r, relation=r, label=RELATIONS[r][0], weight=0, sources=[], evidence=[], confidence=0.0
        )
    edge = graph[a][b][r]
    edge["weight"] += 1
    edge["confidence"] = max(edge["confidence"], fact.confidence)
    edge["evidence"].append(
        dict(
            ref,
            quote=fact.evidence,
            anchor=f"[{fact.subject}]" if fact.evidence.endswith("=") else "",
            confidence=fact.confidence,
        )
    )
    if ref["source"] not in edge["sources"]:
        edge["sources"].append(ref["source"])


class Store(QueryMixin):
    def __init__(self, folder, deployment=""):
        self.deployment = deployment
        self.storage_dir = str(folder)
        path = Path(folder)
        path.mkdir(parents=True, exist_ok=True)
        self.path = path / "ops-v2.sqlite3"
        self.lock = RLock()
        self._verified_causes = set()
        with closing(self.connect()) as db, db:
            if db.execute("PRAGMA user_version").fetchone()[0] not in (0, 2):
                raise ValueError("unknown graph version")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS chunks(uid TEXT PRIMARY KEY,source TEXT NOT NULL,
                    digest TEXT NOT NULL, ref TEXT NOT NULL, facts TEXT NOT NULL, rejected INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS legacy(id INTEGER PRIMARY KEY, payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS state(id INTEGER PRIMARY KEY, revision INTEGER NOT NULL);
                INSERT OR IGNORE INTO state VALUES(1,0);
                CREATE TABLE IF NOT EXISTS pending(uid TEXT PRIMARY KEY,source TEXT,digest TEXT,ref TEXT,facts TEXT,rejected INTEGER);
                PRAGMA user_version=2;
            """)
            if not db.execute("SELECT 1 FROM legacy").fetchone():
                old = KGStore(str(path)).graph
                # JSONL is never modified by this store.
                db.execute(
                    "INSERT INTO legacy VALUES(1,?)",
                    (json.dumps([list(old.nodes(data=True)), list(old.edges(data=True))], ensure_ascii=False),),
                )
            self.graph = self._load(db)

    def connect(self):
        return sqlite3.connect(self.path, timeout=10)

    def _load(self, db):
        from .schema import Fact

        graph = nx.MultiDiGraph()
        nodes, edges = json.loads(db.execute("SELECT payload FROM legacy").fetchone()[0])
        graph.add_nodes_from(nodes)
        for a, b, edge in edges:
            if a in graph and b in graph:
                graph.add_edge(
                    a,
                    b,
                    key="CO_OCCURS",
                    relation="CO_OCCURS",
                    label="历史共现",
                    weight=edge["weight"],
                    sources=edge["sources"],
                    confidence=0.0,
                    evidence=[],
                )
        counts = Counter()
        for digest, meta, rows, rejected in db.execute("SELECT digest,ref,facts,rejected FROM chunks ORDER BY uid"):
            counts["chunks"] += 1
            counts["rejected"] += rejected
            ref = json.loads(meta)
            if self.deployment and ref.get("deployment") != self.deployment:
                raise ValueError("图谱与当前部署不符")
            for row in json.loads(rows):
                fact = Fact.model_validate(row)
                # A pre-upgrade quote may have lost a retraction after a comma.
                if fact.relation == "MAY_CAUSE" and not digest.startswith(CONTEXT_VERSION):
                    if (digest, fact) not in self._verified_causes:
                        counts["unverified_causes"] += 1
                        continue
                # Older releases accepted negative clauses. Keep the database intact.
                if fact.relation not in {"CONFIGURED_BY", "HAS_PARAMETER"} and not supported(fact, fact.evidence):
                    counts["rejected"] += 1
                    continue
                _insert(graph, fact, ref)
                counts["evidence"] += 1
        graph.graph.update(counts)
        graph.graph["revision"] = db.execute("SELECT revision FROM state").fetchone()[0]
        return graph

    def _commit(self, update):
        with self.lock, closing(self.connect()) as db:
            with db:
                db.execute("BEGIN IMMEDIATE")
                update(db)
                db.execute("UPDATE state SET revision=revision+1")
                snapshot = self._load(db)
            self.graph = snapshot

    @staticmethod
    def _source_digest(chunk):
        exclude = set() if chunk.deployment else {"deployment"}
        return hashlib.sha256(chunk.model_dump_json(exclude=exclude).encode()).hexdigest()

    @classmethod
    def digest(cls, chunk):
        # Force re-extraction on reimport, including pre-upgrade pending rows.
        return CONTEXT_VERSION + cls._source_digest(chunk)

    def verify_legacy_causes(self, chunks):
        """Check old causal quotes against matching original chunks without changing the database."""
        from .schema import Fact

        with self.lock, closing(self.connect()) as db:
            old = {}
            for digest, rows in db.execute(
                "SELECT digest,facts FROM chunks WHERE digest NOT LIKE ?", (CONTEXT_VERSION + "%",)
            ):
                causes = [Fact.model_validate(row) for row in json.loads(rows) if row["relation"] == "MAY_CAUSE"]
                if causes:
                    old[digest] = causes
            verified = set()
            for chunk in chunks:
                digest = self._source_digest(chunk)
                for fact in old.get(digest, ()):
                    if supported(fact, chunk.text):
                        verified.add((digest, fact))
            self._verified_causes = verified
            self.graph = self._load(db)

    def known(self):
        with closing(self.connect()) as db:
            return dict(db.execute("SELECT uid,digest FROM chunks UNION ALL SELECT uid,digest FROM pending"))

    def stage(self, chunk: Chunk, batch):
        if self.deployment and chunk.deployment != self.deployment:
            raise ValueError("分块与当前部署不符")
        checked = validate_rows([f.model_dump() for f in batch.facts], chunk.text)
        if checked.facts != batch.facts:
            raise ValueError("unverified fact")
        ref = chunk.model_dump(exclude={"text"})
        with closing(self.connect()) as db, db:
            db.execute(
                "INSERT OR REPLACE INTO pending VALUES(?,?,?,?,?,?)",
                (
                    chunk.storage_uid,
                    chunk.source,
                    self.digest(chunk),
                    json.dumps(ref, ensure_ascii=False),
                    json.dumps([f.model_dump() for f in checked.facts], ensure_ascii=False),
                    batch.rejected,
                ),
            )

    def publish(self, chunks):
        def update(db):
            for chunk in chunks:
                uid = chunk.storage_uid
                db.execute("INSERT OR REPLACE INTO chunks SELECT * FROM pending WHERE uid=?", (uid,))
                if db.execute("SELECT digest FROM chunks WHERE uid=?", (uid,)).fetchone() != (self.digest(chunk),):
                    raise ValueError("incomplete graph build")
                db.execute("DELETE FROM pending WHERE uid=?", (uid,))

        self._commit(update)

    def reconcile(self, metadata):
        """Invalidate stale semantic evidence after an interrupted vector deletion."""
        from utils.config import deployment_id

        live = {
            (self.deployment or deployment_id(m), m["source"],
             m.get("chunk_uid") or f"{m['source']}#{m['chunk_index']}", m["file_hash"])
            for m in metadata
            if m and m.get("source") and m.get("file_hash") and (m.get("chunk_uid") or "chunk_index" in m)
        }
        with self.lock, closing(self.connect()) as db:
            missing = set()
            for (raw,) in db.execute("SELECT ref FROM chunks UNION ALL SELECT ref FROM pending"):
                ref = json.loads(raw)
                site = ref.get("deployment", "")
                if (site, ref["source"], ref["uid"], ref["file_hash"]) not in live:
                    missing.add((site, ref["source"]))
            for site, name in missing:
                self._prune(name, site)
        return len(missing)

    def _prune(self, source=None, deployment=None):
        def update(db):
            if source is not None and deployment is None:
                scopes = {json.loads(raw).get("deployment", "") for (raw,) in db.execute(
                    "SELECT ref FROM chunks WHERE source=? UNION ALL SELECT ref FROM pending WHERE source=?",
                    (source, source),
                )}
                if len(scopes) > 1:
                    raise ValueError("同名文档属于多个部署，需指定部署")
            for table in ("chunks", "pending"):
                if source is None:
                    db.execute(f"DELETE FROM {table}")
                elif deployment is not None:
                    db.execute(f"DELETE FROM {table} WHERE source=? AND COALESCE(json_extract(ref,'$.deployment'),'')=?",
                               (source, deployment))
                else:
                    db.execute(f"DELETE FROM {table} WHERE source=?", (source,))
            if deployment:
                return
            nodes, edges = json.loads(db.execute("SELECT payload FROM legacy").fetchone()[0])

            def keep(attrs):
                if source is None:
                    return False
                if source not in attrs["sources"]:
                    return True
                attrs["sources"].remove(source)
                return bool(attrs["sources"])

            nodes = [(k, d) for k, d in nodes if keep(d)]
            keys = {k for k, _ in nodes}
            edges = [(a, b, d) for a, b, d in edges if a in keys and b in keys and keep(d)]
            db.execute("UPDATE legacy SET payload=?", (json.dumps([nodes, edges], ensure_ascii=False),))

        self._commit(update)

    def remove_document(self, source, deployment=None):
        self._prune(source, deployment)

    def clear(self):
        self._prune()

    def get_stats(self):
        graph = self.graph
        return dict(
            graph.graph,
            total_nodes=len(graph),
            total_edges=graph.number_of_edges(),
            nodes_by_type=dict(Counter(d["type"] for _, d in graph.nodes(data=True))),
            relations=dict(Counter(d["relation"] for _, _, d in graph.edges(data=True))),
            storage_dir=self.storage_dir,
        )

    def search_nodes(self, query, entity_type=None, limit=20):
        q = canonical(query)
        results = []
        for nid, d in self.graph.nodes(data=True):
            if entity_type and entity_type != d["type"]:
                continue
            name = canonical(d["name"])
            rank = (
                0
                if q == name
                else 1
                if family(name) == q
                else 2
                if q in name or (len(name) >= 2 and name in q)
                else 3
                if q in canonical(d["description"])
                else 4
            )
            if rank < 4:
                results.append(((rank, "aliases" not in d, -d["frequency"], nid), dict(d, id=nid)))
        return [node for _, node in sorted(results)[:limit]]

    def save(self):
        # Compatibility with the v1 builder. All operations already commit.
        pass

    def checkpoint(self, target):
        """Create a standalone rollback file without overwriting an earlier release."""
        dest = Path(target)
        dest.touch(exist_ok=False)
        with self.lock, closing(self.connect()) as db, closing(sqlite3.connect(dest)) as backup:
            db.backup(backup)
            if backup.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                raise ValueError("graph backup failed integrity check")

    def restore(self, snapshot):
        with self.lock, closing(sqlite3.connect(Path(snapshot).resolve().as_uri() + "?mode=ro", uri=True)) as src:
            if src.execute("PRAGMA user_version").fetchone() != (2,) or src.execute(
                "PRAGMA integrity_check"
            ).fetchone() != ("ok",):
                raise ValueError("invalid graph checkpoint")
            graph = self._load(src)
            with closing(self.connect()) as db:
                src.backup(db)
            self.graph = graph
