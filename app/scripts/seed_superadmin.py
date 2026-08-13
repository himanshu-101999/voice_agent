import asyncio
from sqlalchemy.future import select

from app.database.connection import async_session
from app.models.superadmin_model import SuperAdmin
from app.core.security import hash_password

SUPERADMIN_EMAIL = "supertest@test.com"
SUPERADMIN_PASSWORD = "123456"

async def seed_superadmin():
    async with async_session() as db:
        result = await db.execute(
            select(SuperAdmin).where(SuperAdmin.email == SUPERADMIN_EMAIL)
        )
        existing_admin = result.scalar_one_or_none()

        if existing_admin:
            print(" Super Admin already exists")
            return

        admin = SuperAdmin(
            name="Main Super Admin",
            email=SUPERADMIN_EMAIL,
            hashed_password=hash_password(SUPERADMIN_PASSWORD),
            role=1,
        )

        db.add(admin)
        await db.commit()

        print("Super Admin created with hashed password successfully")


if __name__ == "__main__":
    asyncio.run(seed_superadmin())
