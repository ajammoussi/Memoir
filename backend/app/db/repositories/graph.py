"""Knowledge-graph persistence: entities, mentions, relations, document edges."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence

from sqlalchemy import delete, func, or_, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import DocEdge, DocEntity, Entity, EntityAlias, Mention, Relation
from app.domain.models import EdgeRecord, EntityRecord

TRIGRAM_SQL = text(
    """
    SELECT id, type, canonical_name, description, mention_count, doc_count
    FROM entities
    WHERE type = :type
      AND canonical_name % :name
      AND similarity(canonical_name, :name) > :threshold
    ORDER BY similarity(canonical_name, :name) DESC
    LIMIT 5
    """
)


class GraphRepo:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    # ── entities ────────────────────────────────────────────────
    async def exact_entity(self, entity_type: str, name: str) -> EntityRecord | None:
        row = (
            await self.s.execute(
                select(Entity).where(
                    Entity.type == entity_type, func.lower(Entity.canonical_name) == name.lower()
                )
            )
        ).scalar_one_or_none()
        return EntityRecord.from_row(row) if row else None

    async def alias_entity(self, name: str) -> EntityRecord | None:
        stmt = (
            select(Entity)
            .join(EntityAlias, EntityAlias.entity_id == Entity.id)
            .where(func.lower(EntityAlias.alias) == name.lower())
            .limit(1)
        )
        row = (await self.s.execute(stmt)).scalar_one_or_none()
        return EntityRecord.from_row(row) if row else None

    async def trigram_candidates(self, entity_type: str, name: str) -> list[EntityRecord]:
        rows = (
            await self.s.execute(
                TRIGRAM_SQL, {"type": entity_type, "name": name, "threshold": 0.55}
            )
        ).all()
        return [
            EntityRecord(
                id=row.id,
                type=row.type,
                canonical_name=row.canonical_name,
                description=row.description or "",
                mention_count=row.mention_count,
                doc_count=row.doc_count,
            )
            for row in rows
        ]

    async def create_entity(self, entity_type: str, name: str, source: str = "rule") -> EntityRecord:
        existing = await self.exact_entity(entity_type, name)
        if existing is not None:
            return existing
        entity = Entity(id=uuid.uuid4(), type=entity_type, canonical_name=name, description="")
        self.s.add(entity)
        try:
            async with self.s.begin_nested():
                self.s.add(
                    EntityAlias(
                        entity_id=entity.id, alias=name, source=source, confidence=1.0
                    )
                )
            await self.s.flush()
        except Exception:
            found = await self.exact_entity(entity_type, name)
            if found is None:
                raise
            return found
        await self.s.refresh(entity)
        return EntityRecord.from_row(entity)

    async def add_alias(
        self, entity_id: uuid.UUID, alias: str, *, source: str, confidence: float = 1.0
    ) -> None:
        stmt = (
            pg_insert(EntityAlias)
            .values(
                id=uuid.uuid4(),
                entity_id=entity_id,
                alias=alias,
                source=source,
                confidence=confidence,
            )
            .on_conflict_do_nothing(index_elements=["entity_id", text("lower(alias)")])
        )
        await self.s.execute(stmt)

    async def bump_entity_counts(
        self, counts: dict[uuid.UUID, tuple[int, int]]
    ) -> None:
        """entity_id -> (new_mentions, new_docs) absolute increments."""
        for entity_id, (mentions, docs) in counts.items():
            await self.s.execute(
                Entity.__table__.update()
                .where(Entity.id == entity_id)
                .values(
                    mention_count=Entity.mention_count + mentions,
                    doc_count=Entity.doc_count + docs,
                )
            )

    async def recompute_entity_counts(self) -> None:
        await self.s.execute(text("UPDATE entities SET mention_count = 0, doc_count = 0"))
        await self.s.execute(
            text(
                """
                UPDATE entities e
                SET mention_count = stats.mentions, doc_count = stats.docs
                FROM (
                    SELECT entity_id, COUNT(*) AS mentions, COUNT(DISTINCT doc_id) AS docs
                    FROM mentions GROUP BY entity_id
                ) AS stats
                WHERE e.id = stats.entity_id
                """
            )
        )

    # ── mentions ────────────────────────────────────────────────
    async def insert_mentions(self, rows: Sequence[dict]) -> None:
        if rows:
            await self.s.execute(pg_insert(Mention).values(list(rows)).on_conflict_do_nothing())

    async def replace_doc_entities(self, doc_id: uuid.UUID, counts: dict[uuid.UUID, int]) -> None:
        await self.s.execute(delete(DocEntity).where(DocEntity.doc_id == doc_id))
        if counts:
            await self.s.execute(
                pg_insert(DocEntity).values(
                    [
                        {"doc_id": doc_id, "entity_id": eid, "mention_count": count}
                        for eid, count in counts.items()
                    ]
                )
            )

    async def doc_entity_names(self, doc_ids: Sequence[uuid.UUID], *, limit: int = 50) -> dict:
        if not doc_ids:
            return {}
        rows = (
            await self.s.execute(
                select(DocEntity.doc_id, Entity.id, Entity.canonical_name, Entity.type, Entity.doc_count)
                .join(Entity, Entity.id == DocEntity.entity_id)
                .where(DocEntity.doc_id.in_(list(doc_ids)))
                .order_by(Entity.doc_count.desc())
            )
        ).all()
        out: dict[uuid.UUID, list[dict]] = {}
        for doc_id, entity_id, name, etype, doc_count in rows:
            out.setdefault(doc_id, []).append(
                {
                    "id": str(entity_id),
                    "entity_id": entity_id,
                    "name": name,
                    "type": etype,
                    "doc_count": doc_count,
                }
            )
        return out

    async def entities_for_query(self, names: Sequence[str]) -> list[EntityRecord]:
        if not names:
            return []
        lowered = [n.lower() for n in names]
        rows = (
            (
                await self.s.execute(
                    select(Entity).where(func.lower(Entity.canonical_name).in_(lowered))
                )
            )
            .scalars()
            .all()
        )
        found = {r.canonical_name.lower(): EntityRecord.from_row(r) for r in rows}
        missing = [n for n in names if n.lower() not in found]
        for name in missing:
            candidates = await self.trigram_candidates_for_any(name)
            if candidates:
                found[name.lower()] = candidates[0]
        return list(found.values())

    async def trigram_candidates_for_any(self, name: str) -> list[EntityRecord]:
        rows = (
            await self.s.execute(
                text(
                    """
                    SELECT id, type, canonical_name, description, mention_count, doc_count
                    FROM entities
                    WHERE canonical_name % :name AND similarity(canonical_name, :name) > 0.6
                    ORDER BY similarity(canonical_name, :name) DESC
                    LIMIT 3
                    """
                ),
                {"name": name},
            )
        ).all()
        return [
            EntityRecord(
                id=row.id,
                type=row.type,
                canonical_name=row.canonical_name,
                description=row.description or "",
                mention_count=row.mention_count,
                doc_count=row.doc_count,
            )
            for row in rows
        ]

    async def doc_ids_for_entities(self, entity_ids: Sequence[uuid.UUID]) -> list[uuid.UUID]:
        if not entity_ids:
            return []
        rows = (
            await self.s.execute(
                select(DocEntity.doc_id).where(DocEntity.entity_id.in_(list(entity_ids)))
            )
        ).scalars().all()
        return list(dict.fromkeys(rows))

    # ── relations ───────────────────────────────────────────────
    async def insert_relations(self, rows: Sequence[dict]) -> None:
        if rows:
            await self.s.execute(
                pg_insert(Relation).values(list(rows)).on_conflict_do_nothing()
            )

    async def relations_for_docs(self, doc_ids: Sequence[uuid.UUID], *, limit: int = 100) -> list[dict]:
        if not doc_ids:
            return []
        subject = Entity.__table__.alias("subject")
        obj = Entity.__table__.alias("object")
        rows = (
            await self.s.execute(
                select(
                    Relation.doc_id,
                    Relation.chunk_id,
                    Relation.predicate,
                    Relation.confidence,
                    subject.c.canonical_name,
                    obj.c.canonical_name,
                )
                .join(subject, subject.c.id == Relation.subject_id)
                .join(obj, obj.c.id == Relation.object_id)
                .where(Relation.doc_id.in_(list(doc_ids)))
                .order_by(Relation.confidence.desc())
                .limit(limit)
            )
        ).all()
        return [
            {
                "doc_id": doc_id,
                "chunk_id": chunk_id,
                "predicate": predicate,
                "confidence": confidence,
                "subject": s_name,
                "object": o_name,
            }
            for doc_id, chunk_id, predicate, confidence, s_name, o_name in rows
        ]

    # ── document edges ──────────────────────────────────────────
    async def replace_doc_edges(self, doc_id: uuid.UUID, edges: Iterable[EdgeRecord]) -> None:
        await self.s.execute(
            delete(DocEdge).where(
                or_(DocEdge.src_doc_id == doc_id, DocEdge.dst_doc_id == doc_id)
            )
        )
        rows = [
            {
                "src_doc_id": min(edge.src_doc_id, edge.dst_doc_id),
                "dst_doc_id": max(edge.src_doc_id, edge.dst_doc_id),
                "kind": edge.kind,
                "score": edge.score,
                "evidence": edge.evidence,
                "algorithm": edge.algorithm,
            }
            for edge in edges
            if edge.src_doc_id != edge.dst_doc_id
        ]
        if rows:
            await self.s.execute(pg_insert(DocEdge).values(rows).on_conflict_do_nothing())

    async def insert_edges(self, edges: Iterable[EdgeRecord]) -> None:
        rows = [
            {
                "src_doc_id": min(edge.src_doc_id, edge.dst_doc_id),
                "dst_doc_id": max(edge.src_doc_id, edge.dst_doc_id),
                "kind": edge.kind,
                "score": edge.score,
                "evidence": edge.evidence,
                "algorithm": edge.algorithm,
            }
            for edge in edges
            if edge.src_doc_id != edge.dst_doc_id
        ]
        if rows:
            await self.s.execute(pg_insert(DocEdge).values(rows).on_conflict_do_nothing())

    async def clear_edges(self) -> None:
        await self.s.execute(delete(DocEdge))

    async def incident_edges(
        self, doc_ids: Sequence[uuid.UUID], *, limit: int = 2000
    ) -> list[EdgeRecord]:
        if not doc_ids:
            return []
        ids = list(doc_ids)
        rows = (
            (
                await self.s.execute(
                    select(DocEdge)
                    .where(or_(DocEdge.src_doc_id.in_(ids), DocEdge.dst_doc_id.in_(ids)))
                    .order_by(DocEdge.score.desc())
                    .limit(limit)
                )
            )
            .scalars()
            .all()
        )
        return [EdgeRecord.from_row(r) for r in rows]

    async def subgraph_edges(
        self, doc_ids: Sequence[uuid.UUID], *, limit: int = 4000
    ) -> list[EdgeRecord]:
        if not doc_ids:
            return []
        ids = list(doc_ids)
        rows = (
            (
                await self.s.execute(
                    select(DocEdge)
                    .where(DocEdge.src_doc_id.in_(ids), DocEdge.dst_doc_id.in_(ids))
                    .order_by(DocEdge.score.desc())
                    .limit(limit)
                )
            )
            .scalars()
            .all()
        )
        return [EdgeRecord.from_row(r) for r in rows]

    async def all_edges(self, *, limit: int = 5000) -> list[EdgeRecord]:
        rows = (
            (await self.s.execute(select(DocEdge).order_by(DocEdge.score.desc()).limit(limit)))
            .scalars()
            .all()
        )
        return [EdgeRecord.from_row(r) for r in rows]

    async def degrees(self) -> dict[uuid.UUID, int]:
        rows = (
            await self.s.execute(
                text(
                    """
                    SELECT doc_id, COUNT(*) AS degree FROM (
                      SELECT src_doc_id AS doc_id FROM doc_edges
                      UNION ALL
                      SELECT dst_doc_id AS doc_id FROM doc_edges
                    ) AS incident
                    GROUP BY doc_id
                    """
                )
            )
        ).all()
        return {row.doc_id: int(row.degree) for row in rows}

    async def edge_revision(self):
        return (await self.s.execute(select(func.max(DocEdge.computed_at)))).scalar_one_or_none()

    async def delete_doc_graph_rows(self, doc_id: uuid.UUID) -> None:
        await self.s.execute(
            delete(DocEdge).where(
                or_(DocEdge.src_doc_id == doc_id, DocEdge.dst_doc_id == doc_id)
            )
        )
        await self.s.execute(delete(DocEntity).where(DocEntity.doc_id == doc_id))
        await self.s.execute(delete(Relation).where(Relation.doc_id == doc_id))


__all__ = ["GraphRepo"]
