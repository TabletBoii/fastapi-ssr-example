from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.samo.partner_model import Partner


async def get_partner_name_offset(
    session: AsyncSession,
    query: str,
    offset: int,
    limit: int
):
    stmt = select(Partner).where(Partner.name.ilike(f"{query}%")).order_by(Partner.inc).offset(offset).limit(limit)
    result = await session.execute(stmt)
    items = result.scalars().all()

    return items


async def get_partner_id_by_name(session: AsyncSession, partner_name: str):
    stmt = select(Partner.inc).where(Partner.name == partner_name)
    result = await session.execute(stmt)

    return result.first()


async def get_partner_name_by_id(session: AsyncSession, partner_inc: int):
    stmt = select(Partner.name).where(Partner.inc == partner_inc)
    result = await session.execute(stmt)

    return result.first()
