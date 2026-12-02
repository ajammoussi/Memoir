from __future__ import annotations

import uuid

from app.domain.models import EntityRecord
from app.kg.entities import MentionDraft
from app.kg.resolve import normalize_surface, resolve_mentions


class FakeGraphRepo:
    def __init__(self) -> None:
        self.entities: dict[uuid.UUID, EntityRecord] = {}
        self.aliases: dict[str, uuid.UUID] = {}
        self.created: list[EntityRecord] = []

    async def alias_entity(self, name: str):
        entity_id = self.aliases.get(name.casefold())
        return self.entities.get(entity_id) if entity_id else None

    async def exact_entity(self, entity_type: str, name: str):
        for entity in self.entities.values():
            if entity.type == entity_type and entity.canonical_name.casefold() == name.casefold():
                return entity
        return None

    async def trigram_candidates(self, entity_type: str, name: str):
        return [
            entity
            for entity in self.entities.values()
            if entity.type == entity_type and entity.canonical_name.casefold()[:3] == name.casefold()[:3]
        ]

    async def create_entity(self, entity_type: str, name: str, source: str = "rule"):
        entity = EntityRecord(
            id=uuid.uuid4(),
            type=entity_type,
            canonical_name=name,
            description="",
            mention_count=0,
            doc_count=0,
        )
        self.entities[entity.id] = entity
        self.aliases[name.casefold()] = entity.id
        self.created.append(entity)
        return entity

    async def add_alias(self, entity_id, alias, *, source, confidence=1.0):
        self.aliases.setdefault(alias.casefold(), entity_id)


class FakeRepos:
    def __init__(self, graph: FakeGraphRepo) -> None:
        self.graph = graph


def _mention(surface: str, entity_type: str = "organization") -> MentionDraft:
    return MentionDraft(
        surface=surface,
        type=entity_type,
        char_start=0,
        char_end=len(surface),
        confidence=0.9,
        extractor="gliner",
    )


def test_normalize_surface_strips_punctuation_and_whitespace():
    assert normalize_surface('  "Acme   Corp." ') == "Acme Corp"


async def test_exact_alias_reuses_entity():
    graph = FakeGraphRepo()
    repos = FakeRepos(graph)
    first = await resolve_mentions(repos, [_mention("Acme Corp")])
    second = await resolve_mentions(repos, [_mention("acme corp")])
    assert first[0].entity_id == second[0].entity_id
    assert len(graph.entities) == 1


async def test_fuzzy_match_above_threshold_merges():
    graph = FakeGraphRepo()
    repos = FakeRepos(graph)
    base = await resolve_mentions(repos, [_mention("Acme Corporation")])
    fuzzy = await resolve_mentions(repos, [_mention("Acme Corporaton")])
    assert fuzzy[0].entity_id == base[0].entity_id
    assert len(graph.entities) == 1


async def test_different_types_never_merge():
    graph = FakeGraphRepo()
    repos = FakeRepos(graph)
    org = await resolve_mentions(repos, [_mention("Acme", "organization")])
    product = await resolve_mentions(repos, [_mention("Acme", "product")])
    assert org[0].entity_id != product[0].entity_id
    assert len(graph.entities) == 2


async def test_weak_fuzzy_creates_new_entity_with_candidate_alias():
    graph = FakeGraphRepo()
    repos = FakeRepos(graph)
    await resolve_mentions(repos, [_mention("Acme Corporation")])
    result = await resolve_mentions(repos, [_mention("Acme Corp International")])
    assert len(graph.entities) == 2
    assert result[0].entity_id in graph.entities
