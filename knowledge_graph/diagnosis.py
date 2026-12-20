"""Supplemental manual references. No scoring, execution or implied site topology."""

from .extractor import canonical
from .retriever import FAULTS
from .schema import CAUSE_TERMS


def graph_hints(store, cause_ids):
    if not hasattr(store, "related"):
        return []
    seen = set()
    result = []
    for cause_id in cause_ids:
        for term in CAUSE_TERMS.get(cause_id, ()):
            for row in store.related(term, depth=1):
                if row["relation"] not in FAULTS:
                    continue
                a, b = canonical(row["subject"]), canonical(row["object"])
                if canonical(term) not in (a, b):
                    continue
                ref = row["evidence"][0]
                key = (row["source_id"], row["target_id"], row["relation"])
                if key in seen:
                    continue
                seen.add(key)
                result.append(
                    dict(
                        cause_id=cause_id,
                        node_id=key[0] if a == canonical(term) else key[1],
                        subject=row["subject"],
                        label=row["label"],
                        object=row["object"],
                        source=ref["source"],
                        uid=ref["uid"],
                        quote=ref["quote"],
                        relation=row["relation"],
                    )
                )
                if len(result) >= 6:
                    return result
    return result
