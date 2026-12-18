"""Project Cerebro: SQLite knowledge graph + TF-IDF vector embeddings with multi-hop recall."""
from __future__ import annotations

import json
import math
import re
import sqlite3
import threading
import time
import zlib
from collections import Counter
from pathlib import Path

import numpy as np

from .utils import short_hash

TOKEN_RE = re.compile(r"[a-zA-Z0-9_]+|[\u0900-\u097F]+")
STOPWORDS = {
    "the", "a", "an", "is", "are", "was", "were", "to", "of", "in", "on", "for", "and",
    "or", "it", "this", "that", "with", "as", "at", "by", "be", "from", "my", "me", "i",
    "you", "your", "we", "our", "do", "did", "does", "please", "can", "could", "would",
    "should", "what", "which", "who", "how", "when", "where", "about", "into", "than",
}


def tokenize(text: str):
    tokens = []
    for raw in TOKEN_RE.findall(str(text or "").lower()):
        if raw in STOPWORDS:
            continue
        tokens.append(raw)
        if "_" in raw:
            for part in raw.split("_"):
                if len(part) > 1 and part not in STOPWORDS:
                    tokens.append(part)
    return tokens


class TfidfEmbedder:
    """Hashing TF-IDF embedder with incremental document-frequency statistics."""

    def __init__(self, dim: int = 512, df=None, n_docs: int = 0):
        self.dim = int(dim)
        self.df = dict(df or {})
        self.n_docs = int(n_docs)

    def embed(self, text: str, update: bool = False):
        tokens = tokenize(text)
        vec = np.zeros(self.dim, dtype=np.float32)
        if not tokens:
            return vec
        counts = Counter(tokens)
        for tok, count in counts.items():
            h = zlib.crc32(tok.encode("utf-8")) % self.dim
            sign = 1.0 if (zlib.crc32(("s:" + tok).encode("utf-8")) & 1) == 0 else -1.0
            idf = math.log((1.0 + self.n_docs) / (1.0 + self.df.get(tok, 0))) + 1.0
            vec[h] += sign * (1.0 + math.log(count)) * idf
        norm = float(np.linalg.norm(vec))
        if norm > 0:
            vec /= norm
        if update:
            self.n_docs += 1
            for tok in counts:
                self.df[tok] = self.df.get(tok, 0) + 1
        return vec

    def to_dict(self):
        return {"dim": self.dim, "df": self.df, "n_docs": self.n_docs}

    @classmethod
    def from_dict(cls, data):
        if not isinstance(data, dict):
            return cls()
        return cls(dim=data.get("dim", 512), df=data.get("df", {}), n_docs=data.get("n_docs", 0))


def _vec_to_blob(vec: np.ndarray) -> bytes:
    return np.asarray(vec, dtype="<f4").tobytes()


def _blob_to_vec(blob) -> np.ndarray:
    if not blob:
        return np.zeros(0, dtype=np.float32)
    try:
        return np.frombuffer(blob, dtype="<f4").astype(np.float32)
    except Exception:
        return np.zeros(0, dtype=np.float32)


class CerebroMemory:
    """Persistent local knowledge graph with semantic recall."""

    def __init__(self, db_path, logger=None):
        self.db_path = str(db_path)
        self.log = logger
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(self.db_path, check_same_thread=False, timeout=15)
        self.conn.row_factory = sqlite3.Row
        try:
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA synchronous=NORMAL")
        except Exception:
            pass
        self._init_schema()
        self.embedder = self._load_embedder()
        self._reindex_all()
        self._ensure_entity("Boss", "The user and commander of Chikki.")

    # ------------------------------------------------------------- schema
    def _init_schema(self):
        with self._lock:
            self.conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS nodes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kind TEXT NOT NULL DEFAULT 'note',
                    name TEXT NOT NULL,
                    content TEXT NOT NULL DEFAULT '',
                    meta TEXT NOT NULL DEFAULT '{}',
                    created REAL NOT NULL,
                    updated REAL NOT NULL,
                    embedding BLOB
                );
                CREATE INDEX IF NOT EXISTS idx_nodes_kind ON nodes(kind);
                CREATE INDEX IF NOT EXISTS idx_nodes_name ON nodes(name);
                CREATE TABLE IF NOT EXISTS edges (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    src INTEGER NOT NULL,
                    dst INTEGER NOT NULL,
                    relation TEXT NOT NULL DEFAULT 'related',
                    weight REAL NOT NULL DEFAULT 1.0,
                    created REAL NOT NULL,
                    UNIQUE(src, dst, relation)
                );
                CREATE INDEX IF NOT EXISTS idx_edges_src ON edges(src);
                CREATE INDEX IF NOT EXISTS idx_edges_dst ON edges(dst);
                CREATE TABLE IF NOT EXISTS meta (
                    key TEXT PRIMARY KEY,
                    value TEXT
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    started REAL NOT NULL,
                    ended REAL,
                    summary TEXT
                );
                """
            )
            self.conn.commit()

    def _load_embedder(self):
        try:
            row = self.conn.execute("SELECT value FROM meta WHERE key='tfidf'").fetchone()
            if row and row["value"]:
                return TfidfEmbedder.from_dict(json.loads(row["value"]))
        except Exception:
            pass
        return TfidfEmbedder()

    def _save_embedder(self):
        try:
            self.conn.execute(
                "INSERT INTO meta(key, value) VALUES('tfidf', ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (json.dumps(self.embedder.to_dict()),),
            )
            self.conn.commit()
        except Exception:
            pass

    def _reindex_all(self):
        """Recompute node embeddings with the persisted IDF statistics for consistency."""
        try:
            rows = self.conn.execute("SELECT id, name, content FROM nodes").fetchall()
            for row in rows:
                vec = self.embedder.embed(f"{row['name']} {row['content']}")
                self.conn.execute("UPDATE nodes SET embedding=? WHERE id=?",
                                  (_vec_to_blob(vec), row["id"]))
            if rows:
                self.conn.commit()
        except Exception as exc:
            if self.log:
                self.log.debug("Reindex failed: %s", exc)

    # ------------------------------------------------------------ helpers
    def _ensure_entity(self, name: str, content: str = "") -> int:
        row = self.conn.execute("SELECT id FROM nodes WHERE kind='entity' AND lower(name)=lower(?)",
                                (name,)).fetchone()
        if row:
            return int(row["id"])
        return self.remember("entity", name, content, meta={"role": "entity"})

    @staticmethod
    def _row_to_node(row, include_embedding=False):
        node = {
            "id": row["id"], "kind": row["kind"], "name": row["name"],
            "content": row["content"], "created": row["created"], "updated": row["updated"],
        }
        try:
            node["meta"] = json.loads(row["meta"] or "{}")
        except Exception:
            node["meta"] = {}
        if include_embedding:
            node["embedding"] = _blob_to_vec(row["embedding"])
        return node

    # ------------------------------------------------------------ writing
    def remember(self, kind: str, name: str, content: str = "", meta=None, links=None,
                 auto_link: bool = True) -> int:
        kind = re.sub(r"[^a-zA-Z0-9_\- ]", "", str(kind or "note")).strip().lower() or "note"
        content = str(content or "")
        name = str(name or "").strip() or f"{kind}-{short_hash(content)}"
        meta = dict(meta or {})
        now = time.time()
        with self._lock:
            row = self.conn.execute("SELECT id, content, meta FROM nodes WHERE kind=? AND name=?",
                                    (kind, name)).fetchone()
            text = f"{name} {content}"
            if row:
                node_id = int(row["id"])
                changed = row["content"] != content
                old_meta = {}
                try:
                    old_meta = json.loads(row["meta"] or "{}")
                except Exception:
                    pass
                old_meta.update(meta)
                if changed:
                    vec = self.embedder.embed(text, update=True)
                    self.conn.execute(
                        "UPDATE nodes SET content=?, meta=?, updated=?, embedding=? WHERE id=?",
                        (content, json.dumps(old_meta, default=str), now, _vec_to_blob(vec), node_id),
                    )
                    self._save_embedder()
                else:
                    self.conn.execute("UPDATE nodes SET meta=?, updated=? WHERE id=?",
                                      (json.dumps(old_meta, default=str), now, node_id))
            else:
                vec = self.embedder.embed(text, update=True)
                cur = self.conn.execute(
                    "INSERT INTO nodes(kind, name, content, meta, created, updated, embedding) "
                    "VALUES(?,?,?,?,?,?,?)",
                    (kind, name, content, json.dumps(meta, default=str), now, now, _vec_to_blob(vec)),
                )
                node_id = int(cur.lastrowid)
                self._save_embedder()
            self.conn.commit()

            for spec in links or []:
                target_id = None
                relation = "related"
                weight = 1.0
                target_kind = "entity"
                target_name = None
                if isinstance(spec, dict):
                    target_name = spec.get("name") or spec.get("target")
                    target_kind = spec.get("kind", "entity")
                    relation = spec.get("relation", "related")
                    weight = float(spec.get("weight", 1.0))
                elif isinstance(spec, (tuple, list)):
                    if len(spec) == 2:
                        target_name, relation = spec
                    elif len(spec) == 3:
                        target_name, relation, weight = spec
                    elif len(spec) >= 4:
                        target_kind, target_name, relation, weight = spec[:4]
                elif isinstance(spec, str):
                    target_name = spec
                if not target_name:
                    continue
                trow = self.conn.execute(
                    "SELECT id FROM nodes WHERE lower(name)=lower(?) ORDER BY id LIMIT 1",
                    (str(target_name),)).fetchone()
                if trow:
                    target_id = int(trow["id"])
                else:
                    target_id = self.remember(target_kind, str(target_name), "",
                                              meta={"auto_created": True}, auto_link=False)
                if target_id and target_id != node_id:
                    self.link(node_id, target_id, str(relation), float(weight))

            if auto_link and content:
                self._auto_link(node_id, content)
            self.conn.commit()
        return node_id

    def _auto_link(self, node_id: int, content: str):
        try:
            text = content.lower()
            rows = self.conn.execute(
                "SELECT id, name FROM nodes WHERE id != ? AND length(name) >= 4 ORDER BY updated DESC LIMIT 400",
                (node_id,),
            ).fetchall()
            linked = 0
            for row in rows:
                nm = (row["name"] or "").strip().lower()
                if len(nm) < 4 or nm in ("boss",):
                    continue
                if re.search(r"(?<![a-z0-9])" + re.escape(nm) + r"(?![a-z0-9])", text):
                    self.link(node_id, int(row["id"]), "mentions", 0.5)
                    linked += 1
                    if linked >= 6:
                        break
        except Exception:
            pass

    def link(self, src_id: int, dst_id: int, relation: str = "related", weight: float = 1.0):
        if not src_id or not dst_id or int(src_id) == int(dst_id):
            return
        with self._lock:
            self.conn.execute(
                "INSERT INTO edges(src, dst, relation, weight, created) VALUES(?,?,?,?,?) "
                "ON CONFLICT(src, dst, relation) DO UPDATE SET weight=MAX(weight, excluded.weight)",
                (int(src_id), int(dst_id), str(relation or "related"), float(weight), time.time()),
            )
            self.conn.commit()

    def remember_fact(self, text: str, category: str = "general", name: str | None = None) -> int:
        text = str(text or "").strip()
        if not text:
            raise ValueError("empty fact")
        with self._lock:
            row = self.conn.execute(
                "SELECT id FROM nodes WHERE kind='fact' AND content=? LIMIT 1", (text,)).fetchone()
            if row:
                return int(row["id"])
            name = name or f"{category}-{short_hash(text.lower(), 8)}"
            return self.remember("fact", name, text, meta={"category": category},
                                 links=[("Boss", "belongs_to")])

    def remember_preference(self, key: str, value: str) -> int:
        return self.remember("preference", str(key), str(value),
                             meta={"category": "preference"}, links=[("Boss", "preference_of")])

    def remember_project(self, name: str, path: str, stack: str, prompt: str,
                         features=None, verified=None) -> int:
        content = f"{name}: {prompt} | stack={stack} | path={path}"
        meta = {"path": str(path), "stack": stack, "prompt": prompt, "features": features or [],
                "verified": verified}
        return self.remember("project", name, content, meta=meta,
                             links=[(str(stack), "built_with"), ("Boss", "built_for")])

    def remember_file(self, path: str, note: str = "") -> int:
        return self.remember("file", str(path), str(note or f"file at {path}"),
                             meta={"path": str(path)}, links=[("Boss", "owned_by")])

    def remember_conversation(self, user_text: str, reply: str, source: str = "console") -> int | None:
        content = f"Boss: {user_text}\nChikki: {reply}"
        with self._lock:
            row = self.conn.execute(
                "SELECT id FROM nodes WHERE kind='conversation' AND content=? LIMIT 1",
                (content,)).fetchone()
            if row:
                return int(row["id"])
        return self.remember("conversation", f"turn-{int(time.time() * 1000)}-{short_hash(user_text, 4)}",
                             content, meta={"source": source}, auto_link=True)

    # ------------------------------------------------------------ reading
    def get(self, node_id: int):
        with self._lock:
            row = self.conn.execute("SELECT * FROM nodes WHERE id=?", (int(node_id),)).fetchone()
        return self._row_to_node(row) if row else None

    def search_kind(self, kind: str, limit: int = 20):
        with self._lock:
            rows = self.conn.execute(
                "SELECT * FROM nodes WHERE kind=? ORDER BY updated DESC LIMIT ?",
                (str(kind), int(limit))).fetchall()
        return [self._row_to_node(r) for r in rows]

    def neighbors(self, node_id: int):
        with self._lock:
            rows = self.conn.execute(
                "SELECT e.relation, e.weight, n.id, n.kind, n.name, n.content FROM edges e "
                "JOIN nodes n ON (CASE WHEN e.src=? THEN e.dst ELSE e.src END) = n.id "
                "WHERE e.src=? OR e.dst=? ORDER BY e.weight DESC LIMIT 30",
                (int(node_id), int(node_id), int(node_id))).fetchall()
        return [{"relation": r["relation"], "weight": r["weight"], "id": r["id"], "kind": r["kind"],
                 "name": r["name"], "content": r["content"]} for r in rows]

    def recall(self, query: str, k: int = 5, hops: int = 1):
        query = str(query or "").strip()
        with self._lock:
            rows = self.conn.execute("SELECT * FROM nodes ORDER BY id").fetchall()
            if not rows:
                return []
            nodes = {}
            vectors = []
            ids = []
            for row in rows:
                node = self._row_to_node(row, include_embedding=True)
                nodes[node["id"]] = node
                vec = node["embedding"]
                if len(vec) != self.embedder.dim:
                    vec = self.embedder.embed(f"{node['name']} {node['content']}")
                    nodes[node["id"]]["embedding"] = vec
                vectors.append(vec)
                ids.append(node["id"])
            if not query:
                recent = sorted(nodes.values(), key=lambda n: n["updated"], reverse=True)[:k]
                return [self._result(n, 1.0 - i * 0.01, []) for i, n in enumerate(recent)]

            qvec = self.embedder.embed(query)
            matrix = np.vstack(vectors) if vectors else np.zeros((0, self.embedder.dim), dtype=np.float32)
            sims = matrix @ qvec if len(matrix) else np.zeros(0, dtype=np.float32)
            q_tokens = set(tokenize(query))
            seed_scores = {}
            for idx, nid in enumerate(ids):
                node = nodes[nid]
                name_tokens = set(tokenize(node["name"]))
                bonus = 0.0
                if q_tokens and name_tokens:
                    overlap = len(q_tokens & name_tokens)
                    if overlap:
                        bonus += 0.22 * (overlap / max(1, len(q_tokens)))
                if query.lower() in node["name"].lower():
                    bonus += 0.18
                score = float(sims[idx]) + bonus
                seed_scores[nid] = score

            ranked = sorted(seed_scores.items(), key=lambda kv: kv[1], reverse=True)
            scores = {}
            paths = {}
            for nid, score in ranked[: max(k * 3, 10)]:
                if score <= 0.015 and len(scores) >= min(k, len(ranked)):
                    continue
                scores[nid] = score
                paths[nid] = []

            frontier = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)[:10]
            for depth in range(max(0, int(hops))):
                next_frontier = []
                decay = 0.62 ** (depth + 1)
                for nid, score in frontier:
                    for nb in self.neighbors(nid):
                        nb_id = nb["id"]
                        if nb_id == nid:
                            continue
                        candidate = score * decay * min(1.0, max(0.2, float(nb["weight"])))
                        candidate += 0.08 * max(0.0, float(sims[ids.index(nb_id)])) if nb_id in ids else 0.0
                        if candidate <= 0.02:
                            continue
                        if nb_id not in scores or candidate > scores[nb_id]:
                            prev = paths.get(nid, [])
                            scores[nb_id] = max(candidate, scores.get(nb_id, 0.0))
                            paths[nb_id] = prev + [{"from": nodes[nid]["name"], "relation": nb["relation"],
                                                    "to": nodes[nb_id]["name"]}]
                            next_frontier.append((nb_id, candidate))
                next_frontier.sort(key=lambda kv: kv[1], reverse=True)
                frontier = next_frontier[:10]
                if not frontier:
                    break

            ordered = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
            results = []
            for nid, score in ordered[: max(k, 1)]:
                node = nodes.get(nid)
                if not node:
                    continue
                results.append(self._result(node, round(float(score), 4), paths.get(nid, [])))
            return results

    @staticmethod
    def _result(node, score, path):
        return {
            "id": node["id"], "kind": node["kind"], "name": node["name"],
            "content": node["content"], "meta": node.get("meta", {}),
            "score": score, "path": path,
        }

    def context(self, query: str, k: int = 4, hops: int = 1, max_chars: int = 1100) -> str:
        try:
            results = self.recall(query, k=k, hops=hops)
        except Exception:
            return ""
        lines = []
        for r in results:
            content = re.sub(r"\s+", " ", r["content"]).strip()
            line = f"- [{r['kind']}] {r['name']}: {content[:220]}"
            if r.get("path"):
                path_str = " -> ".join(f"{p['from']} -{p['relation']}-> {p['to']}" for p in r["path"][-2:])
                line += f" (via {path_str})"
            lines.append(line)
        text = "\n".join(lines)
        if len(text) > max_chars:
            text = text[: max_chars - 1] + "…"
        return text

    # ----------------------------------------------------------- lifecycle
    def forget(self, name: str | None = None, node_id: int | None = None) -> bool:
        with self._lock:
            if node_id is not None:
                row = self.conn.execute("SELECT id FROM nodes WHERE id=?", (int(node_id),)).fetchone()
            elif name:
                row = self.conn.execute("SELECT id FROM nodes WHERE lower(name)=lower(?) LIMIT 1",
                                        (str(name),)).fetchone()
            else:
                return False
            if not row:
                return False
            nid = int(row["id"])
            self.conn.execute("DELETE FROM edges WHERE src=? OR dst=?", (nid, nid))
            self.conn.execute("DELETE FROM nodes WHERE id=?", (nid,))
            self.conn.commit()
            return True

    def start_session(self) -> int:
        with self._lock:
            cur = self.conn.execute("INSERT INTO sessions(started) VALUES(?)", (time.time(),))
            self.conn.commit()
            return int(cur.lastrowid)

    def end_session(self, session_id: int | None = None, summary: str = ""):
        with self._lock:
            if session_id is not None:
                self.conn.execute("UPDATE sessions SET ended=?, summary=? WHERE id=?",
                                  (time.time(), summary, int(session_id)))
            else:
                self.conn.execute("UPDATE sessions SET ended=?, summary=? WHERE ended IS NULL",
                                  (time.time(), summary))
            self.conn.commit()

    def stats(self) -> dict:
        with self._lock:
            nodes = self.conn.execute("SELECT COUNT(*) AS c FROM nodes").fetchone()["c"]
            edges = self.conn.execute("SELECT COUNT(*) AS c FROM edges").fetchone()["c"]
            sessions = self.conn.execute("SELECT COUNT(*) AS c FROM sessions").fetchone()["c"]
            kinds = {r["kind"]: r["c"] for r in self.conn.execute(
                "SELECT kind, COUNT(*) AS c FROM nodes GROUP BY kind ORDER BY c DESC").fetchall()}
        try:
            size = Path(self.db_path).stat().st_size
        except Exception:
            size = 0
        return {"nodes": nodes, "edges": edges, "kinds": kinds, "sessions": sessions,
                "db_path": self.db_path, "db_size": size, "embedding_dim": self.embedder.dim,
                "documents": self.embedder.n_docs}

    def close(self):
        with self._lock:
            try:
                self.conn.commit()
                self.conn.close()
            except Exception:
                pass
