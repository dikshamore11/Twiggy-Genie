from __future__ import annotations

import uuid

from fastapi import APIRouter, Response, status

from app.api.deps import CurrentUser, DbSession
from app.schemas.address import AddressCreate, AddressOut, AddressUpdate
from app.schemas.user import ProfileUpdate, UserOut
from app.services import address_service, user_service

router = APIRouter(prefix="/api", tags=["profile"])


@router.get("/profile", response_model=UserOut)
async def get_profile(user: CurrentUser) -> UserOut:
    return UserOut.model_validate(user)


@router.patch("/profile", response_model=UserOut)
async def update_profile(body: ProfileUpdate, user: CurrentUser, session: DbSession) -> UserOut:
    return UserOut.model_validate(await user_service.update_profile(session, user, body))


@router.get("/addresses", response_model=list[AddressOut])
async def list_addresses(user: CurrentUser, session: DbSession):
    return await address_service.list_addresses(session, user.id)


@router.post("/addresses", response_model=AddressOut, status_code=status.HTTP_201_CREATED)
async def create_address(body: AddressCreate, user: CurrentUser, session: DbSession):
    return await address_service.create_address(session, user.id, body)


@router.get("/addresses/{address_id}", response_model=AddressOut)
async def get_address(address_id: uuid.UUID, user: CurrentUser, session: DbSession):
    return await address_service.get_address(session, user.id, address_id)


@router.patch("/addresses/{address_id}", response_model=AddressOut)
async def update_address(address_id: uuid.UUID, body: AddressUpdate, user: CurrentUser, session: DbSession):
    return await address_service.update_address(session, user.id, address_id, body)


@router.post("/addresses/{address_id}/default", response_model=AddressOut)
async def set_default_address(address_id: uuid.UUID, user: CurrentUser, session: DbSession):
    return await address_service.set_default(session, user.id, address_id)


@router.delete("/addresses/{address_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_address(address_id: uuid.UUID, user: CurrentUser, session: DbSession) -> Response:
    await address_service.delete_address(session, user.id, address_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
