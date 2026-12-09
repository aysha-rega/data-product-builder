"""One SQL statement on a SQL warehouse, the way Databricks' SDK guidance says (vendored skill
databricks-python-sdk, examples/3-sql-and-warehouses.py): wait, poll until it finishes, cancel at the deadline, and
treat anything but SUCCEEDED as a failure. Values go in as named parameters, never into the SQL text.

Used for the personal-data lookup (catalog.py), the personal-data tags (builder.tag_pii) and previews (dbt.query), so
none of them can quietly report success when the warehouse didn't answer.
"""

import time


class QueryFailed(RuntimeError):
    """The warehouse didn't run the statement to the end: failed, cancelled, or past the deadline."""


def run(client, warehouse_id: str, statement: str, *, catalog: str | None = None,
        parameters: dict[str, str] | None = None, seconds: int = 120, what: str = "The query"):
    """(column names, rows). Raises QueryFailed unless the statement SUCCEEDED."""
    from databricks.sdk.service.sql import StatementParameterListItem, StatementState
    if not warehouse_id:
        raise QueryFailed(f"{what} needs a SQL warehouse, and none is set (WAREHOUSE_ID).")
    response = client.statement_execution.execute_statement(
        statement=statement, warehouse_id=warehouse_id, catalog=catalog, wait_timeout="30s",
        parameters=[StatementParameterListItem(name=name, value=str(value), type="STRING")
                    for name, value in (parameters or {}).items()] or None)
    deadline = time.time() + seconds
    while response.status.state in (StatementState.PENDING, StatementState.RUNNING):
        if time.time() > deadline:
            client.statement_execution.cancel_execution(response.statement_id)
            raise QueryFailed(f"{what} took more than {seconds // 60 or 1} minute(s), so it was stopped.")
        time.sleep(2)
        response = client.statement_execution.get_statement(response.statement_id)
    if response.status.state != StatementState.SUCCEEDED:
        error = response.status.error.message if response.status.error else response.status.state
        raise QueryFailed(f"{what} failed: {error}")
    names = [c.name for c in response.manifest.schema.columns] if response.manifest and response.manifest.schema else []
    rows = [list(row) for row in (response.result.data_array or [])] if response.result else []
    return names, rows
