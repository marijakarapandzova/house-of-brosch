"""Миграција од командна линија: python -m scripts.migrate data/stari_naracki.xlsx

Ја користи истата логика како /admin/migration (app/services/migration.py).
"""
import sys

from app.database import Base, SessionLocal, engine
from app.seed import seed
from app.services import migration


def main(path: str) -> None:
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        seed(db)  # каталогот мора да постои за да се препознаат производите
        result = migration.run(db, path)
    if result.get("error"):
        print("Грешка:", result["error"])
        sys.exit(1)
    print(f"{'извор':<12}{'прочитани':>10}{'увезени':>10}{'дупликати':>11}{'грешки':>8}")
    for s in result["sources"]:
        print(f"{s['source']:<12}{s['read']:>10}{s['imported']:>10}{s['duplicates']:>11}{s['errors']:>8}")
        for e in s["error_rows"]:
            print("   рачна проверка:", e)
    print(f"Купувачи: {result['customers']}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "data/stari_naracki.xlsx")
