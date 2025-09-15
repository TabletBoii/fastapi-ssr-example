from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.samo.country_model import CountryModel


async def get_country_name_offset(
    session: AsyncSession,
    query: str,
    offset: int,
    limit: int
):
    stmt = select(CountryModel).where(CountryModel.name.ilike(f"{query}%")).order_by(CountryModel.inc).offset(offset).limit(limit)
    result = await session.execute(stmt)
    items = result.scalars().all()

    return items


async def get_state_id_by_name(session: AsyncSession, state_name: str):
    stmt = select(CountryModel.inc).where(CountryModel.name == state_name)
    result = await session.execute(stmt)

    return result.first()


async def get_state_name_by_id(session: AsyncSession, state_inc: int):
    stmt = select(CountryModel.name).where(CountryModel.inc == state_inc)
    result = await session.execute(stmt)

    return result.first()
