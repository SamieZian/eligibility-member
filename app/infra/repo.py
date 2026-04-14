"""Repository — the only place that touches the DB for Member + Dependent."""
from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.member import (
    Dependent,
    Member,
    Relationship,
    new_id,
    now_utc,
)
from app.infra.models import Dependent as DependentORM
from app.infra.models import Member as MemberORM


class MemberRepo:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def find_by_card(self, tenant_id: UUID, card_number: str) -> Member | None:
        stmt = (
            select(MemberORM)
            .where(MemberORM.tenant_id == tenant_id, MemberORM.card_number == card_number)
            .limit(1)
        )
        row = (await self.s.execute(stmt)).scalar_one_or_none()
        return _row_to_member(row) if row else None

    async def find_by_id(self, member_id: UUID) -> Member | None:
        stmt = select(MemberORM).where(MemberORM.id == member_id).limit(1)
        row = (await self.s.execute(stmt)).scalar_one_or_none()
        return _row_to_member(row) if row else None

    async def insert(self, m: Member) -> None:
        orm = MemberORM(
            id=m.id,
            tenant_id=m.tenant_id,
            employer_id=m.employer_id,
            payer_member_id=m.payer_member_id,
            card_number=m.card_number,
            first_name=m.first_name,
            last_name=m.last_name,
            dob=m.dob,
            gender=m.gender,
            ssn_last4=m.ssn_last4,
            ssn_sha256=m.ssn_sha256,
            ssn_ciphertext=m.ssn_ciphertext,
            address=m.address,
            version=m.version,
            created_at=m.created_at or now_utc(),
            updated_at=m.updated_at or now_utc(),
        )
        self.s.add(orm)
        await self.s.flush()

    async def update(self, m: Member) -> None:
        """Optimistic UPDATE — requires ``version`` to match the row's current
        version. If another writer bumped ``version`` in between, 0 rows are
        affected and we raise :class:`ConflictError` (HTTP 412). The caller
        is expected to re-fetch and retry (or surface the conflict to the UI).
        """
        from eligibility_common.errors import ConflictError

        stmt = (
            update(MemberORM)
            .where(MemberORM.id == m.id, MemberORM.version == m.version)
            .values(
                employer_id=m.employer_id,
                payer_member_id=m.payer_member_id,
                card_number=m.card_number,
                first_name=m.first_name,
                last_name=m.last_name,
                dob=m.dob,
                gender=m.gender,
                ssn_last4=m.ssn_last4,
                ssn_sha256=m.ssn_sha256,
                ssn_ciphertext=m.ssn_ciphertext,
                address=m.address,
                version=MemberORM.version + 1,
                updated_at=now_utc(),
            )
        )
        result = await self.s.execute(stmt)
        if result.rowcount == 0:
            raise ConflictError(
                "MEMBER_VERSION_CONFLICT",
                f"Member {m.id} was modified by another writer; re-fetch and retry",
            )

    async def insert_dependent(self, d: Dependent) -> None:
        orm = DependentORM(
            id=d.id,
            member_id=d.member_id,
            relationship=d.relationship.value,
            first_name=d.first_name,
            last_name=d.last_name,
            dob=d.dob,
            gender=d.gender,
        )
        self.s.add(orm)
        await self.s.flush()

    async def list_dependents(self, member_id: UUID) -> list[Dependent]:
        stmt = (
            select(DependentORM)
            .where(DependentORM.member_id == member_id)
            .order_by(DependentORM.dob.asc())
        )
        rows = (await self.s.execute(stmt)).scalars().all()
        return [
            Dependent(
                id=r.id,
                member_id=r.member_id,
                relationship=Relationship(r.relationship),
                first_name=r.first_name,
                last_name=r.last_name,
                dob=r.dob,
                gender=r.gender,
            )
            for r in rows
        ]


def _row_to_member(r: Any) -> Member:
    return Member(
        id=r.id,
        tenant_id=r.tenant_id,
        employer_id=r.employer_id,
        payer_member_id=r.payer_member_id,
        card_number=r.card_number,
        first_name=r.first_name,
        last_name=r.last_name,
        dob=r.dob,
        gender=r.gender,
        ssn_last4=r.ssn_last4,
        ssn_sha256=bytes(r.ssn_sha256) if r.ssn_sha256 else None,
        ssn_ciphertext=r.ssn_ciphertext,
        address=dict(r.address) if r.address else None,
        version=r.version,
        created_at=r.created_at,
        updated_at=r.updated_at,
    )
