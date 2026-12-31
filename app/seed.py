"""Заполнение БД: администратор и демонстрационная глава (2 параграфа, 36 вопросов).

Запуск: python -m app.seed
"""

from __future__ import annotations

import json
import secrets
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import get_settings
from .database import get_session_factory
from .models import AnswerKey, Block, Chapter, Paragraph, Question, User
from .security import hash_secret, normalize_answer

SEED_CONTENT_PATH = Path(__file__).with_name("seed_content.json")


def load_seed_data(path: Path = SEED_CONTENT_PATH) -> dict:
    with path.open(encoding="utf-8") as seed_file:
        return json.load(seed_file)


def seed_database(
    db: Session,
    *,
    data: dict | None = None,
    create_admin: bool = True,
    admin_login: str | None = None,
    admin_password: str | None = None,
) -> dict:
    """Идемпотентно добавляет главу и администратора. Возвращает сводку."""

    settings = get_settings()
    seed_data = data if data is not None else load_seed_data()
    summary: dict = {
        "chapter_id": None,
        "chapter_created": False,
        "admin_login": None,
        "admin_created": False,
        "generated_admin_password": None,
        "paragraphs": 0,
        "blocks": 0,
        "questions": 0,
    }

    chapter = db.scalars(select(Chapter).where(Chapter.title == seed_data["title"])).first()
    if chapter is None:
        chapter = Chapter(
            title=seed_data["title"],
            description=seed_data.get("description", ""),
            is_published=True,
        )
        db.add(chapter)
        db.flush()
        summary["chapter_created"] = True

        for paragraph_data in seed_data["paragraphs"]:
            paragraph = Paragraph(
                chapter_id=chapter.id,
                position=paragraph_data["position"],
                title=paragraph_data["title"],
            )
            db.add(paragraph)
            db.flush()
            summary["paragraphs"] += 1
            for block_data in paragraph_data["blocks"]:
                block = Block(
                    paragraph_id=paragraph.id,
                    position=block_data["position"],
                    difficulty=block_data["difficulty"],
                    title=block_data["title"],
                    text=block_data["text"],
                )
                db.add(block)
                db.flush()
                summary["blocks"] += 1
                for question_data in block_data["questions"]:
                    question = Question(
                        block_id=block.id,
                        position=question_data["position"],
                        text=question_data["text"],
                        semantic_group=question_data["semantic_group"],
                        is_final_base=bool(question_data.get("is_final_base", False)),
                    )
                    question.answer_key = AnswerKey(
                        key_hash=hash_secret(
                            normalize_answer(question_data["answer_key"]),
                            settings.hash_iterations,
                        )
                    )
                    db.add(question)
                    summary["questions"] += 1
    summary["chapter_id"] = chapter.id

    if create_admin:
        login = admin_login or settings.admin_login
        admin = db.scalars(select(User).where(User.login == login)).first()
        if admin is None:
            configured_password = (
                admin_password if admin_password is not None else settings.admin_password
            )
            generated = not configured_password
            password = configured_password or secrets.token_urlsafe(12)
            admin = User(
                login=login,
                group_no="ADMIN",
                list_no=1,
                password_hash=hash_secret(password, settings.hash_iterations),
                is_admin=True,
            )
            db.add(admin)
            summary["admin_login"] = login
            summary["admin_created"] = True
            if generated:
                summary["generated_admin_password"] = password
        else:
            summary["admin_login"] = admin.login

    db.commit()
    return summary


def main() -> None:
    settings = get_settings()
    session_factory = get_session_factory()
    with session_factory() as db:
        summary = seed_database(db)
    print("Seed завершён.")
    print(
        f"Глава: id={summary['chapter_id']}, создана={summary['chapter_created']}; "
        f"параграфов={summary['paragraphs']}, абзацев={summary['blocks']}, "
        f"вопросов={summary['questions']}."
    )
    if summary["admin_created"]:
        print(f"Администратор создан: логин «{summary['admin_login']}».")
        if summary["generated_admin_password"]:
            print(
                "Пароль администратора (сохраните его, повторно он не выводится): "
                f"{summary['generated_admin_password']}"
            )
        elif not settings.admin_password:
            print("Пароль администратора взят из ADMIN_PASSWORD.")
    else:
        print(f"Администратор «{summary['admin_login']}» уже существует — не изменялся.")


if __name__ == "__main__":
    main()
