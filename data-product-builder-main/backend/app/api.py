"""The API the React app calls (Phase 1: requests, their history, and the catalog pickers).

  GET  /api/health                         the app and its database
  GET  /api/me                             the signed-in user
  POST /api/requests                       start a request             {"title": "...", "kind", "product_id"}
  DELETE /api/requests/{id}                delete from my list (closed first if in progress; history kept)
  PUT  /api/requests/{id}/folder           file it in one of my folders {"folder_id": ... | null}
  GET/POST /api/folders, PATCH/DELETE /api/folders/{id}   my folders (deleting one unfiles its requests)
  GET  /api/requests                       my requests (?all=1 for everyone's)
  GET  /api/requests/{id}                  one request, with the moves allowed from its state
  GET  /api/requests/{id}/history          everything that happened to it
  GET  /api/catalog/catalogs               the catalogs the user can see
  GET  /api/catalog/schemas?catalog=
  GET  /api/catalog/tables?catalog=&schema=
  GET  /api/catalog/table?catalog=&schema=&name=   columns, types, comments, personal-data tags

Approve, edit and decline aren't routes here: they're messages to the agent (Phase 2), which acts only through the
gate. The pickers run as the user: their token on Databricks, so Unity Catalog decides what they see.
"""

from dataclasses import dataclass

from fastapi import APIRouter, Depends, HTTPException, Request
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy.engine import Engine

from . import catalog, db, store
from .settings import Settings


@dataclass
class User:
    email: str
    token: str | None   # on Databricks: the user's own token, for reading Unity Catalog as them


class NewRequest(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    kind: Literal["retire", "review", "promote", "drop_version"] | None = None   # about a live product; none = build
    product_id: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9-]{1,80}$")


class FolderName(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class Filing(BaseModel):
    folder_id: str | None = None   # None: out of any folder


def user_for(settings: Settings):
    """Who's asking: on Databricks the signed-in user (and their token); locally DEV_USER."""
    def user(request: Request) -> User:
        if settings.on_databricks:
            email = request.headers.get("x-forwarded-email")
            if not email:
                raise HTTPException(401, "No signed-in user.")
            return User(email, request.headers.get("x-forwarded-access-token"))
        return User(settings.dev_user, None)
    return user


def router(settings: Settings, engine: Engine) -> APIRouter:
    api = APIRouter(prefix="/api")
    user = user_for(settings)

    def catalog_for(who: User) -> catalog.Catalog:
        if settings.catalog_source == "sample":
            return catalog.SampleCatalog()
        if settings.on_databricks and not who.token:
            raise HTTPException(403, "The app needs user authorization to read Unity Catalog as you.")
        return catalog.DatabricksCatalog(token=who.token, warehouse_id=settings.warehouse_id or None)

    def found(action):
        try:
            return action()
        except store.NotFound:
            raise HTTPException(404, "No such request.") from None
        except catalog.NotPermitted:
            raise HTTPException(404, "Not found, or you don't have access.") from None
        except catalog.PiiUnknown:
            raise HTTPException(503, "Couldn't check this table for personal data just now. Please try again in a "
                                     "minute.") from None

    @api.get("/health")
    def health():
        return {"ok": db.ping(engine), "platform": settings.platform, "catalog": settings.catalog_source}

    @api.get("/me")
    def me(who: User = Depends(user)):
        return {"email": who.email, "org": settings.org_name}

    @api.post("/requests", status_code=201)
    def create(body: NewRequest, who: User = Depends(user)):
        if (body.kind is None) != (body.product_id is None):
            raise HTTPException(422, "A review or retire request names its data product; a new build doesn't.")
        details = {"kind": body.kind, "product_id": body.product_id} if body.kind else None
        return store.create(engine, body.title, who.email, details)

    @api.get("/requests")
    def mine(all: bool = False, who: User = Depends(user)):
        return store.list_requests(engine, None if all else who.email)

    @api.get("/requests/{request_id}")
    def one(request_id: str, who: User = Depends(user)):
        return found(lambda: store.get(engine, request_id))

    @api.delete("/requests/{request_id}", status_code=204)
    def remove(request_id: str, who: User = Depends(user)):
        """Deletes the request from its owner's list (closing it first if it's in progress); its history stays."""
        found(lambda: store.delete_request(engine, who.email, request_id))

    @api.put("/requests/{request_id}/folder", status_code=204)
    def file_in(request_id: str, body: Filing, who: User = Depends(user)):
        found(lambda: store.file_request(engine, who.email, request_id, body.folder_id))

    @api.get("/folders")
    def my_folders(who: User = Depends(user)):
        return store.folders(engine, who.email)

    @api.post("/folders", status_code=201)
    def new_folder(body: FolderName, who: User = Depends(user)):
        return store.create_folder(engine, who.email, body.name)

    @api.patch("/folders/{folder_id}", status_code=204)
    def rename(folder_id: str, body: FolderName, who: User = Depends(user)):
        found(lambda: store.rename_folder(engine, who.email, folder_id, body.name))

    @api.delete("/folders/{folder_id}", status_code=204)
    def drop_folder(folder_id: str, who: User = Depends(user)):
        found(lambda: store.delete_folder(engine, who.email, folder_id))

    @api.get("/requests/{request_id}/history")
    def history(request_id: str, who: User = Depends(user)):
        found(lambda: store.get(engine, request_id))
        return store.history(engine, request_id)

    @api.get("/catalog/catalogs")
    def catalogs(who: User = Depends(user)):
        return found(lambda: catalog_for(who).catalogs())

    @api.get("/catalog/schemas")
    def schemas(catalog: str, who: User = Depends(user)):
        return found(lambda: catalog_for(who).schemas(catalog))

    @api.get("/catalog/tables")
    def tables(catalog: str, schema: str, who: User = Depends(user)):
        return found(lambda: catalog_for(who).tables(catalog, schema))

    @api.get("/catalog/table")
    def table(catalog: str, schema: str, name: str, who: User = Depends(user)):
        return found(lambda: catalog_for(who).table(catalog, schema, name).as_dict())

    return api
