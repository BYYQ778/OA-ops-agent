"""Bounded, directional traversal and document-grounded retrieval."""

from collections import deque
from abc import ABC, abstractmethod

import networkx as nx

from .extractor import canonical, family
from .schema import RELATIONS

TOPOLOGY = {"DEPENDS_ON", "DEPLOYED_ON", "CONNECTS_TO", "PROXIES_TO", "CONTAINS", "CONFIGURED_BY", "HAS_PARAMETER"}
FAULTS = set(RELATIONS) - TOPOLOGY - {"CO_OCCURS"}
VIEWS = {
    "all": set(RELATIONS),
    "topology": TOPOLOGY,
    "fault": FAULTS,
    "impact": {"DEPENDS_ON", "DEPLOYED_ON", "CONNECTS_TO", "PROXIES_TO", "MAY_CAUSE", "AFFECTS", "MANIFESTS_AS"},
    "semantic": set(RELATIONS) - {"CO_OCCURS"},
}


def edge_dict(a, b, d):
    return dict(d, source_id=a, target_id=b, evidence=d["evidence"][:5])


def walk(g, seed, depth, mode="semantic", relation="", minimum=0.0, limit=100):
    allowed = VIEWS[mode]
    seen = {seed}
    frontier = deque([(seed, 0)])
    edges = {}
    while frontier:
        n, level = frontier.popleft()
        if level >= depth:
            continue
        for incoming, links in [(False, g.out_edges(n, data=True)), (True, g.in_edges(n, data=True))]:
            for a, b, d in links:
                r = d["relation"]
                if r not in allowed or (relation and r != relation) or d["confidence"] < minimum:
                    continue
                # A depends on B: failure of B may affect A. Causal edges run forwards.
                if mode == "impact" and incoming != (r in TOPOLOGY):
                    continue
                other = a if incoming else b
                key = (a, b, r)
                if key in edges:
                    continue
                if other not in seen:
                    if len(seen) >= limit:
                        continue
                    seen.add(other)
                    frontier.append((other, level + 1))
                edges[key] = edge_dict(a, b, d)
                if len(edges) >= limit * 2:
                    return list(edges.values())
    return list(edges.values())


class QueryMixin(ABC):
    graph: nx.MultiDiGraph

    @abstractmethod
    def search_nodes(self, query, entity_type=None, limit=20):
        """Locate normalized terms in the active graph."""
        raise NotImplementedError

    def extract_subgraph(self, node_id, depth=2, mode="all", relation="", minimum=0.0):
        g = self.graph
        if node_id not in g:
            return {"nodes": [], "edges": []}
        edges = walk(g, node_id, min(3, max(0, depth)), mode, relation, minimum)
        ids = dict.fromkeys([node_id] + [e[k] for e in edges for k in ("source_id", "target_id")])
        return {
            "nodes": [dict(g.nodes[n], id=n) for n in ids],
            "edges": edges,
            "bounded": len(ids) >= 100 or len(edges) >= 200,
        }

    def overview(self, mode="all", relation="", minimum=0.0, offset=0):
        g = self.graph
        matched = [
            (a, b, d)
            for a, b, d in g.edges(data=True)
            if d["relation"] in VIEWS[mode]
            and (not relation or d["relation"] == relation)
            and d["confidence"] >= minimum
        ]
        matched.sort(key=lambda row: (not bool(row[2]["evidence"]), -row[2]["weight"], row[0], row[1]))
        page = matched[offset : offset + 60]
        ids = dict.fromkeys(n for a, b, _ in page for n in (a, b))
        return {
            "nodes": [dict(g.nodes[n], id=n) for n in ids],
            "edges": [edge_dict(a, b, d) for a, b, d in page],
            "total": len(matched),
            "offset": offset,
        }

    def find_shortest_path(self, source, target, mode="semantic"):
        g = self.graph
        view = nx.DiGraph()
        for a, b, d in g.edges(data=True):
            r = d["relation"]
            if r not in VIEWS[mode] or not d["evidence"]:
                continue
            u, v = (b, a) if mode == "impact" and r in TOPOLOGY else (a, b)
            view.add_edge(u, v, edge=edge_dict(a, b, d))

        def lookup(q):
            if q in view:
                return q
            matches = [n for n in view if canonical(g.nodes[n]["name"]) == canonical(q)]
            return matches[0] if len(matches) == 1 else None

        a, b = lookup(source), lookup(target)
        try:
            if not a or not b:
                raise nx.NodeNotFound()
            ids = nx.shortest_path(view, a, b)
            return dict(
                path=[g.nodes[n]["name"] for n in ids],
                length=len(ids) - 1,
                nodes=[dict(g.nodes[n], id=n) for n in ids],
                edges=[view[u][v]["edge"] for u, v in zip(ids, ids[1:])],
            )
        except (nx.NodeNotFound, nx.NetworkXNoPath):
            return dict(error="未找到唯一且有原文证据的有向路径，同名实体请使用节点 ID", path=[], length=-1)

    def related(self, query, depth=2, dense_ids=()):
        q = canonical(query)
        if not q:
            return []
        g = self.graph
        seeds = []
        for n, d in g.nodes(data=True):
            if not d.get("aliases"):
                continue
            name = canonical(d["name"])
            if len(name) >= 2 and (name in q or family(name) == q):
                seeds.append((name != q, -len(name), n))
        # If no explicit entity matches, use the strongest semantic document as an anchor.
        if not seeds and dense_ids:
            best = dense_ids[0]
            for a, b, d in g.edges(data=True):
                if any(ref["uid"] == best for ref in d["evidence"]):
                    seeds.append((True, 0, a))
        if len({g.nodes[node]["scope"] for _, _, node in seeds}) != 1:
            return []
        rows = {}
        for _, _, node in sorted(seeds)[:3]:
            for edge in walk(g, node, max(1, min(depth, 3)), limit=30):
                a, b = edge["source_id"], edge["target_id"]
                key = (a, b, edge["relation"])
                rows[key] = dict(edge, subject=g.nodes[a]["name"], object=g.nodes[b]["name"])
        return list(rows.values())

    def rank_chunks(self, query, dense_ids):
        return list(
            dict.fromkeys(ref["uid"] for e in self.related(query, dense_ids=dense_ids) for ref in e["evidence"])
        )[:10]

    def to_context_string(self, query="", limit=10, depth=1):
        lines = []
        for row in self.related(query, depth)[:limit]:
            ref = row["evidence"][0]
            lines.append(
                f"{row['subject']} —{row['label']}→ {row['object']} 《{ref['source']}》 {ref['uid']} {ref['quote']}"
            )
        return "\n".join(lines)
