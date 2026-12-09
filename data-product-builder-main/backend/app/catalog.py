"""Unity Catalog, for the pickers: catalogs → schemas → tables → columns, as the signed-in user.

On Databricks the app reads the catalog with the user's own token (Apps user authorization), so people see only what
they're allowed to see. Locally it reads sample_catalog.json, the HSE sample, so the interface works without a
workspace.
"""

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Protocol

NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,254}")   # a catalog, schema or table name; anything else is refused


class PiiUnknown(RuntimeError):
    """The personal-data tags couldn't be read, so whether a column is personal data is unknown. Nothing is shown or
    built from the table until they can be read."""


class NotPermitted(Exception):
    """The user can't see this, or it doesn't exist (Unity Catalog doesn't say which)."""


@dataclass
class Column:
    name: str
    type: str
    comment: str = ""
    pii: bool = False


@dataclass
class TableDetail:
    catalog: str
    schema: str
    name: str
    comment: str = ""
    columns: list[Column] = field(default_factory=list)

    @property
    def full_name(self) -> str:
        return f"{self.catalog}.{self.schema}.{self.name}"

    def as_dict(self) -> dict:
        return asdict(self) | {"full_name": self.full_name}


class Catalog(Protocol):
    def catalogs(self) -> list[dict]: ...
    def schemas(self, catalog: str) -> list[dict]: ...
    def tables(self, catalog: str, schema: str) -> list[dict]: ...
    def table(self, catalog: str, schema: str, name: str) -> TableDetail: ...


def checked(*names: str) -> None:
    for name in names:
        if not NAME.fullmatch(name or ""):
            raise NotPermitted(f"Not a Unity Catalog name: {name!r}")


class SampleCatalog:
    """The HSE sample, for local work and tests."""

    def __init__(self, path: Path = Path(__file__).parent / "sample_catalog.json"):
        self.data = json.loads(path.read_text())

    def catalogs(self) -> list[dict]:
        return [{"name": name, "comment": item["comment"]} for name, item in sorted(self.data.items())]

    def schemas(self, catalog: str) -> list[dict]:
        checked(catalog)
        if catalog not in self.data:
            raise NotPermitted(catalog)
        return [{"name": name, "comment": item["comment"]} for name, item in self.data[catalog]["schemas"].items()]

    def tables(self, catalog: str, schema: str) -> list[dict]:
        checked(catalog, schema)
        try:
            tables = self.data[catalog]["schemas"][schema]["tables"]
        except KeyError:
            raise NotPermitted(f"{catalog}.{schema}") from None
        return [{"name": name, "comment": item["comment"]} for name, item in sorted(tables.items())]

    def table(self, catalog: str, schema: str, name: str) -> TableDetail:
        checked(catalog, schema, name)
        try:
            item = self.data[catalog]["schemas"][schema]["tables"][name]
        except KeyError:
            raise NotPermitted(f"{catalog}.{schema}.{name}") from None
        return TableDetail(catalog, schema, name, item["comment"],
                           [Column(*column) for column in item["columns"]])


def user_client(token: str | None):
    """A workspace client signed in as the user (their forwarded token), or, without one, as whoever runs the app
    (a CLI profile locally, the app's service principal on Databricks). Inside a Databricks App the app's own
    credentials are in the environment too, so the user's token is used as a personal token explicitly
    (vendored skill databricks-apps-python, references/1-authorization.md)."""
    from databricks.sdk import WorkspaceClient
    from databricks.sdk.core import Config
    if not token:
        return WorkspaceClient()
    return WorkspaceClient(host=Config().host, token=token, auth_type="pat")


class DatabricksCatalog:
    """Unity Catalog as the signed-in user, read through SQL on the warehouse (SHOW and information_schema), so the
    app only needs the user's "sql" permission. Unity Catalog decides what they can see. Personal-data columns are
    the ones tagged pii; if the tags can't be read, the table isn't shown as free of personal data (PiiUnknown)."""

    def __init__(self, host: str | None = None, token: str | None = None, warehouse_id: str | None = None):
        self.client = user_client(token)
        self.warehouse_id = warehouse_id

    def _rows(self, statement: str, what: str, parameters: dict | None = None) -> list[list]:
        from . import warehouse
        try:
            return warehouse.run(self.client, self.warehouse_id, statement, parameters=parameters, seconds=60,
                                 what=what)[1]
        except warehouse.QueryFailed as error:
            text = str(error).lower()
            if any(word in text for word in ("not found", "does not exist", "permission", "privilege", "denied",
                                             "cannot be found")):
                raise NotPermitted(str(error)) from None
            raise

    def catalogs(self) -> list[dict]:
        rows = self._rows("select catalog_name, comment from system.information_schema.catalogs "
                          "order by catalog_name", "Listing catalogs")
        return [{"name": name, "comment": comment or ""} for name, comment in rows
                if name not in ("system", "samples", "__databricks_internal")]

    def schemas(self, catalog: str) -> list[dict]:
        checked(catalog)
        rows = self._rows(f"select schema_name, comment from `{catalog}`.information_schema.schemata "
                          "where schema_name <> 'information_schema' order by schema_name", "Listing schemas")
        return [{"name": name, "comment": comment or ""} for name, comment in rows]

    def tables(self, catalog: str, schema: str) -> list[dict]:
        checked(catalog, schema)
        rows = self._rows(f"select table_name, comment from `{catalog}`.information_schema.tables "
                          "where table_schema = :schema order by table_name", "Listing tables", {"schema": schema})
        return [{"name": name, "comment": comment or ""} for name, comment in rows]

    def table(self, catalog: str, schema: str, name: str) -> TableDetail:
        checked(catalog, schema, name)
        found = self._rows(f"select comment from `{catalog}`.information_schema.tables "
                           "where table_schema = :schema and table_name = :table", "Reading the table",
                           {"schema": schema, "table": name})
        if not found:
            raise NotPermitted(f"{catalog}.{schema}.{name} isn't there, or you can't read it.")
        columns = self._rows(f"select column_name, full_data_type, comment from `{catalog}`.information_schema.columns "
                             "where table_schema = :schema and table_name = :table order by ordinal_position",
                             "Reading the columns", {"schema": schema, "table": name})
        pii = self._pii_columns(catalog, schema, name)
        return TableDetail(catalog, schema, name, found[0][0] or "",
                           [Column(column, (kind or "").lower(), comment or "", column in pii)
                            for column, kind, comment in columns])

    def _pii_columns(self, catalog: str, schema: str, name: str) -> set[str]:
        """The columns tagged pii. Fails closed: if the tags can't be read, the table isn't shown as free of
        personal data; the caller gets PiiUnknown."""
        from . import warehouse
        try:
            _, rows = warehouse.run(
                self.client, self.warehouse_id, catalog=catalog, seconds=60, what="Reading the personal-data tags",
                statement=f"select column_name from `{catalog}`.information_schema.column_tags "
                          "where schema_name = :schema and table_name = :table and lower(tag_name) = 'pii'",
                parameters={"schema": schema, "table": name})
        except warehouse.QueryFailed as error:
            raise PiiUnknown(str(error)) from None
        return {row[0] for row in rows}
