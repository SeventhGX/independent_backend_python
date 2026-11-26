from uuid import UUID

from fastapi import HTTPException
from sqlmodel import Session, col, select

from app.models.tables.databaseTables import Search_Record
from app.utils.database import engine


def _owned(session: Session, user_id: UUID, record_id: UUID):
    record = session.exec(select(Search_Record).where(
        Search_Record.user_id == user_id, Search_Record.id == record_id,
    )).one_or_none()
    if record is None:
        raise HTTPException(404, "搜索记录不存在")
    return record


def create(user_id: UUID, question: str, data: dict):
    with Session(engine) as session:
        record = Search_Record(user_id=user_id, question=question, search_data=data)
        session.add(record)
        session.commit()
        session.refresh(record)
        return record


def history(user_id: UUID):
    with Session(engine) as session:
        stmt = select(Search_Record.id, Search_Record.question, Search_Record.favorite,
                      Search_Record.create_time).where(Search_Record.user_id == user_id).order_by(
                          col(Search_Record.create_time).desc(), col(Search_Record.id).desc())
        favorites = session.exec(stmt.where(col(Search_Record.favorite).is_(True))).all()
        recent = session.exec(stmt.where(col(Search_Record.favorite).is_(False))
                              .limit(max(5, 10 - len(favorites)))).all()
        return [dict(row._mapping) for row in [*favorites, *recent]]


def detail(user_id: UUID, record_id: UUID):
    with Session(engine) as session:
        return _owned(session, user_id, record_id)


def save_summary(user_id: UUID, record_id: UUID, summary: dict):
    with Session(engine) as session:
        _owned(session, user_id, record_id).selected_summary = summary
        session.commit()


def favorite(user_id: UUID, record_id: UUID, value: bool):
    with Session(engine) as session:
        _owned(session, user_id, record_id).favorite = value
        session.commit()


def delete(user_id: UUID, record_id: UUID):
    with Session(engine) as session:
        session.delete(_owned(session, user_id, record_id))
        session.commit()
