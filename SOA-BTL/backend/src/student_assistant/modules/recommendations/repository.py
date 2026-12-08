"""Truy cập dữ liệu phân tích học tập và chủ đề kiến thức (UC10)."""

from uuid import UUID

import sqlalchemy as sa

from ...extensions import db
from .models import (
    AnalysisDocument,
    KnowledgeTopic,
    LearningAnalysis,
    LearningEvidence,
    LearningRecommendation,
)


def get_analysis_for_owner(analysis_id: UUID, owner_id: UUID) -> LearningAnalysis | None:
    statement = sa.select(LearningAnalysis).where(
        LearningAnalysis.id == analysis_id,
        LearningAnalysis.client_session_id == owner_id,
    ).execution_options(populate_existing=True)
    return db.session.scalar(statement)


def list_analyses(owner_id: UUID, course_id: str | None = None) -> list[LearningAnalysis]:
    statement = sa.select(LearningAnalysis).where(LearningAnalysis.client_session_id == owner_id)
    if course_id is not None:
        statement = statement.where(LearningAnalysis.course_id == course_id)
    statement = statement.order_by(LearningAnalysis.created_at.desc(), LearningAnalysis.id.asc())
    return list(db.session.scalars(statement).all())


def get_evidence_for_analysis(analysis_id: UUID) -> list[LearningEvidence]:
    statement = sa.select(LearningEvidence).where(LearningEvidence.analysis_id == analysis_id)
    return list(db.session.scalars(statement).all())


def get_recommendations_with_topics(analysis_id: UUID) -> list[tuple[LearningRecommendation, KnowledgeTopic]]:
    statement = (
        sa.select(LearningRecommendation, KnowledgeTopic)
        .join(KnowledgeTopic, KnowledgeTopic.id == LearningRecommendation.topic_id)
        .where(LearningRecommendation.analysis_id == analysis_id)
        .order_by(LearningRecommendation.priority_rank.asc())
    )
    return [(row[0], row[1]) for row in db.session.execute(statement).all()]


def get_or_create_topics(owner_id: UUID, course_id: str, names: list[str]) -> dict[str, KnowledgeTopic]:
    existing = list(
        db.session.scalars(
            sa.select(KnowledgeTopic).where(
                KnowledgeTopic.client_session_id == owner_id,
                KnowledgeTopic.course_id == course_id,
                KnowledgeTopic.name.in_(names),
            )
        ).all()
    )
    by_name = {topic.name: topic for topic in existing}
    created: list[KnowledgeTopic] = []
    for name in names:
        if name not in by_name:
            topic = KnowledgeTopic(client_session_id=owner_id, course_id=course_id, name=name)
            by_name[name] = topic
            created.append(topic)
    if created:
        db.session.add_all(created)
        db.session.flush()
    return by_name


def save_analysis(
    analysis: LearningAnalysis,
    evidence_rows: list[LearningEvidence],
    analysis_docs: list[AnalysisDocument],
    recommendation_rows: list[LearningRecommendation],
) -> LearningAnalysis:
    db.session.add(analysis)
    db.session.flush()
    for ev in evidence_rows:
        ev.analysis_id = analysis.id
    for doc_link in analysis_docs:
        doc_link.analysis_id = analysis.id
    for rec in recommendation_rows:
        rec.analysis_id = analysis.id
    if evidence_rows:
        db.session.add_all(evidence_rows)
    if analysis_docs:
        db.session.add_all(analysis_docs)
    db.session.add_all(recommendation_rows)
    db.session.commit()
    return analysis
