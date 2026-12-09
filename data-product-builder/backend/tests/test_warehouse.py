"""Warehouse queries succeed only when the warehouse says SUCCEEDED; the personal-data lookup fails closed."""

from types import SimpleNamespace as NS

import pytest
from databricks.sdk.service.sql import StatementState

from app import catalog, warehouse
from app.settings import Settings


class FakeStatements:
    def __init__(self, *states, rows=None, error=None):
        self.states, self.rows, self.error, self.sent, self.cancelled = list(states), rows, error, None, False

    def _response(self):
        state = self.states.pop(0)
        done = state == StatementState.SUCCEEDED
        return NS(statement_id="s1", status=NS(state=state, error=NS(message=self.error) if self.error else None),
                  manifest=NS(schema=NS(columns=[NS(name="column_name")])) if done else None,
                  result=NS(data_array=self.rows) if done else None)

    def execute_statement(self, **sent):
        self.sent = sent
        return self._response()

    def get_statement(self, statement_id):
        return self._response()

    def cancel_execution(self, statement_id):
        self.cancelled = True


def client(*states, **kw):
    return NS(statement_execution=FakeStatements(*states, **kw))


def test_a_statement_that_succeeds_returns_its_rows_and_sends_values_as_parameters():
    fake = client(StatementState.SUCCEEDED, rows=[["reported_by"]])
    names, rows = warehouse.run(fake, "wh", "select :x", parameters={"x": "a'b"})
    assert (names, rows) == (["column_name"], [["reported_by"]])
    assert fake.statement_execution.sent["parameters"][0].value == "a'b"


def test_an_empty_result_is_no_rows():
    assert warehouse.run(client(StatementState.SUCCEEDED, rows=None), "wh", "select 1") == (["column_name"], [])


@pytest.mark.parametrize("state", [StatementState.FAILED, StatementState.CANCELED, StatementState.CLOSED])
def test_anything_but_succeeded_is_a_failure(state):
    with pytest.raises(warehouse.QueryFailed):
        warehouse.run(client(state, error="boom"), "wh", "select 1")


def test_no_warehouse_is_a_failure_not_an_empty_answer():
    with pytest.raises(warehouse.QueryFailed):
        warehouse.run(client(StatementState.SUCCEEDED), "", "select 1")


def test_a_statement_past_its_deadline_is_cancelled(monkeypatch):
    fake = client(StatementState.RUNNING, StatementState.RUNNING)
    monkeypatch.setattr(warehouse.time, "sleep", lambda s: None)
    monkeypatch.setattr(warehouse.time, "time", iter([0, 999]).__next__)
    with pytest.raises(warehouse.QueryFailed):
        warehouse.run(fake, "wh", "select 1", seconds=60)
    assert fake.statement_execution.cancelled


def test_the_personal_data_lookup_fails_closed():
    reader = catalog.DatabricksCatalog.__new__(catalog.DatabricksCatalog)
    reader.client, reader.warehouse_id = client(StatementState.FAILED, error="no access"), "wh"
    with pytest.raises(catalog.PiiUnknown):
        reader._pii_columns("hse_dev", "silver", "slv_hse_incidents")
    reader.client, reader.warehouse_id = client(StatementState.SUCCEEDED, rows=[["reported_by"]]), ""
    with pytest.raises(catalog.PiiUnknown):
        reader._pii_columns("hse_dev", "silver", "slv_hse_incidents")


def test_databricks_needs_a_warehouse(monkeypatch):
    monkeypatch.setenv("PLATFORM", "databricks")
    monkeypatch.delenv("WAREHOUSE_ID", raising=False)
    with pytest.raises(ValueError, match="WAREHOUSE_ID"):
        Settings().check()
