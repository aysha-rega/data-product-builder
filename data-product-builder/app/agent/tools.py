"""The agent's tools: thin wrappers around the builder (app/builder.py), where the work and the checks are.

Each turn's session state carries the request id and who's asking ("request_id", "user"), and for this turn only the
user's token and a decline reason ("temp:token", "temp:reason"). A tool that shows something ends the turn with it
({"user_sees": {...}}); a tool that finds problems returns them, and the agent tells the user.

  read     browse_catalog · describe_table · lookup_kpi · find_existing_product
  fill     set_inputs · choose_kpi · set_custom_kpi · set_output · edit · request_model_change
  screen   ask_user · show_contract_card · retry_preview
  act      approve_contract · approve_model · decline · cancel · start_over · hand_off   (each only on a tap)
"""

import asyncio
from uuid import uuid4

from google.adk.tools import ToolContext

from .. import catalog, store
from ..builder import Builder, plain

BUILDER: dict[str, Builder] = {}   # set by the app at start: {"builder": Builder(...)}

SAYS = {"contract": "Here's the data contract. Please check it, then approve it, edit it, or decline.",
        "model": "Here are the results from the real data. Nothing is saved yet. Please check them, then approve.",
        "receipt": ""}


def builder() -> Builder:
    return BUILDER["builder"]


def who(tool_context: ToolContext) -> tuple[str, str]:
    return tool_context.state["request_id"], tool_context.state["user"]


def said(tool_context: ToolContext) -> str:
    parts = tool_context.user_content.parts if tool_context.user_content else []
    return "".join(part.text or "" for part in parts).strip()


def show(tool_context: ToolContext, text: str, component: dict | None = None) -> dict:
    """Ends the turn with this on the screen."""
    tool_context.actions.skip_summarization = True
    return {"user_sees": {"text": text, "component": component}}


def answer(tool_context: ToolContext, result: dict) -> dict:
    """A builder result: a card goes on the screen; anything else goes back to the agent."""
    if "card" in result and result["card"]:
        card = result["card"]
        text = card.get("say") or SAYS.get(card.get("kind") or card.get("type"), "") or card.get("title", "")
        return show(tool_context, text, card)
    return result


async def in_thread(function, *arguments, **keywords):
    """dbt, GitHub and the warehouse are slow and blocking: they run off the event loop."""
    return await asyncio.to_thread(function, *arguments, **keywords)


# --- read ------------------------------------------------------------------------------------------------------

async def browse_catalog(tool_context: ToolContext, catalog_name: str | None = None,
                         schema: str | None = None) -> dict:
    """The catalogs the user can see; or a catalog's schemas; or a schema's tables.

    Args:
      catalog_name: a catalog, to list its schemas.
      schema: with catalog_name, to list that schema's tables.
    """
    reader = builder().catalog_for(tool_context.state.get("temp:token"))
    try:
        if catalog_name and schema:
            return {"tables": await in_thread(reader.tables, catalog_name, schema)}
        if catalog_name:
            return {"schemas": await in_thread(reader.schemas, catalog_name)}
        return {"catalogs": await in_thread(reader.catalogs)}
    except catalog.NotPermitted:
        return {"problems": ["That isn't there, or the user can't read it."]}


async def describe_table(tool_context: ToolContext, full_name: str) -> dict:
    """A table's columns: name, type, comment, and whether it's personal data.

    Args:
      full_name: catalog.schema.table, like "hse_dev.silver.slv_hse_incidents".
    """
    parts = full_name.split(".")
    if len(parts) != 3:
        return {"problems": ["Name the table as catalog.schema.table."]}
    try:
        detail = await in_thread(builder().catalog_for(tool_context.state.get("temp:token")).table, *parts)
    except catalog.NotPermitted:
        return {"problems": [f"{full_name} isn't there, or the user can't read it."]}
    except catalog.PiiUnknown as error:
        return {"problems": [f"{full_name} couldn't be checked for personal data ({error}), so it can't be used yet. "
                             "Say so and ask the user to try again in a minute."]}
    return detail.as_dict()


async def lookup_kpi(tool_context: ToolContext, words: str = "") -> dict:
    """The KPI library: each KPI's name, title, definition and the tables it needs. Matches words against the
    names and titles; empty words lists them all.

    Args:
      words: what the user asked for, like "recordable incident rate" or "TRIR".
    """
    entries = await in_thread(builder().library)
    available = await in_thread(builder().silver_models, tool_context.state.get("request_id"))
    wanted = [word for word in words.lower().replace("-", " ").split() if len(word) > 2]
    def score(entry):   # how many of the user's words its name and title hold
        text = f"{entry['name']} {entry['title']}".lower().replace("_", " ")
        return sum(word in text for word in wanted)
    scores = {name: score(entry) for name, entry in entries.items()}
    best = max(scores.values(), default=0)
    # the best fits only ("corrective action closure rate" → CA closure, not every other "rate")
    matches = [entry for name, entry in entries.items() if not wanted or (best and scores[name] == best)]
    def needs(entry):
        parts = [entry.get("numerator"), entry.get("denominator")] + entry.get("measures", [])
        return sorted({part["source"] for part in parts if part} | ({entry["source"]} if entry.get("source") else set()))
    found = [{"name": e["name"], "title": e["title"], "definition": e["definition"], "shape": e["shape"],
              "needs_tables": needs(e), "available": not set(needs(e)) - available,
              "missing_tables": sorted(set(needs(e)) - available)} for e in matches]
    missing = [k for k in found if not k["available"]]
    note = "None match: build a custom KPI." if not found else ""
    request_id = tool_context.state.get("request_id")
    request = store.get(builder().engine, request_id) if request_id else None
    first = next((m["text"] for m in store.conversation(builder().engine, request_id) if m["role"] == "user"), "") \
        if request else ""
    domains = {f"{t['domain']}_" for t in builder().source_tables() if t.get("domain")}
    names_data = bool(request and request["details"].get("inputs")) or any(
        hint in first.lower() for hint in ("use the ", "from the ", " table", *domains))
    if len(found) == 1 and missing and names_data:   # the user named their data: build it from that, custom
        return {"kpis": found, "note": f"The library's {found[0]['title']} needs tables that aren't here, but the user "
                                       "named their data: use those tables (set_inputs) and build it with "
                                       "set_custom_kpi, with the same idea as the library definition."}
    if len(found) == 1 and missing:
        # The one KPI asked for needs data that isn't in the catalog: the question is fixed wording, from code, so
        # it's said the same way every time. The user names a table (set_inputs, then choose_kpi) or cancels.
        data = " and ".join(plain(t) for t in missing[0]["missing_tables"])
        return show(tool_context, f"I couldn't find the **{data}** data that {found[0]['title']} needs.\n\n"
                                  "- If you know where it is, share its catalog, schema and table and I'll check it.\n"
                                  "- Otherwise, you can cancel this request.",
                    {"type": "question", "id": f"q-{uuid4().hex[:6]}", "detail": "source_table",
                     "options": ["Cancel request"], "input": "text"})
    return {"kpis": found, "note": note}


async def find_existing_product(tool_context: ToolContext, product_id: str) -> dict:
    """Whether a data product is already merged on main, or waiting in a pull request.

    Args:
      product_id: like "hse-trir".
    """
    pending = await in_thread(builder().open_pr_for, product_id)
    return {"product_id": product_id, "open_pull_request": pending}


# --- fill ------------------------------------------------------------------------------------------------------

async def set_inputs(tool_context: ToolContext, tables: list[str], dbt_project: str | None = None) -> dict:
    """The input tables, checked as the user. Use the full names the user picked or named.

    Args:
      tables: full names, like ["hse_dev.silver.slv_hse_incidents", "hse_dev.silver.slv_hse_hours_worked"].
      dbt_project: only when the user picked one after you asked which.
    """
    request_id, user = who(tool_context)
    return await in_thread(builder().set_inputs, request_id, user, tables, tool_context.state.get("temp:token"),
                           dbt_project)


async def choose_kpi(tool_context: ToolContext, name: str) -> dict:
    """Uses a KPI from the library, by its name from lookup_kpi.

    Args:
      name: like "trir".
    """
    request_id, user = who(tool_context)
    return answer(tool_context, await in_thread(builder().choose_kpi, request_id, user, name))


async def set_custom_kpi(tool_context: ToolContext, spec: dict) -> dict:
    """A KPI that isn't in the library, described as data (never SQL). Shapes:
    Every shape also takes "title": the measure in plain words, as the user would say it ("High-severity incidents
    per site and month"), shown to business readers.
    ratio: {"name","shape":"ratio","definition","grain":{"columns":[...],"time_grain":"month"},
            "numerator":{"name","source","aggregate","column","filters":[{"column","op","value"}],"time_column"},
            "denominator":{...},"constant":200000,"output":"rate_name"}
    aggregate: {"name","shape":"aggregate","definition","grain":{...},"measures":[{"name","source","aggregate",
            "column","filters":[...],"time_column"}]}
    detail: {"name","shape":"detail","definition","source","columns":[...],"filters":[...]}
    aggregate: count, count_distinct, sum, avg, min, max. op: = != > >= < <= in. time_grain: day, week, month,
    quarter, year (time_column then names each source's date column). name: lowercase words joined by _.

    Args:
      spec: the KPI, as above.
    """
    request_id, user = who(tool_context)
    return answer(tool_context, await in_thread(builder().set_custom_kpi, request_id, user, spec))


async def set_output(tool_context: ToolContext, owner: str | None = None, purpose: str | None = None,
                     title: str | None = None, refresh: str | None = None, review_every: str | None = None,
                     retire_on: str | None = None) -> dict:
    """The output's details. Only what the user said; the rest stays as it is.

    Args:
      owner: the team that owns it.
      purpose: what it's for, one sentence.
      title: the data product's title, if the user wants a different one.
      refresh: hourly, daily or weekly (daily if not said).
      review_every: how often the owner reviews it, in months: 3, 6 or 12 (6 if not said).
      retire_on: a date it should retire, like 2027-06-30, only if the user gives one.
    """
    request_id, user = who(tool_context)
    fields = {k: v for k, v in {"owner": owner, "purpose": purpose, "title": title, "refresh": refresh,
                                "review_every": review_every, "retire_on": retire_on}.items() if v}
    if store.get(builder().engine, request_id)["state"] != "DRAFT":
        return answer(tool_context, await in_thread(builder().edit, request_id, user, fields))
    return await in_thread(builder().set_output, request_id, user, **fields)


async def edit(tool_context: ToolContext, changes: dict) -> dict:
    """A change the user asked for while a card is on screen: the contract card comes back as a new version.

    Args:
      changes: any of {"owner","purpose","title","refresh","review_every","retire_on"}, and/or {"kpi": <the whole
        changed KPI spec>}.
    """
    request_id, user = who(tool_context)
    return answer(tool_context, await in_thread(builder().edit, request_id, user, changes))


async def request_model_change(tool_context: ToolContext, rules: list[dict] | None = None,
                               remove: list[dict] | None = None) -> dict:
    """Checks the user asked to add or remove on the results card ("Change: ..."). Each rule is data, never SQL:
    {"rule": "not_null" | "unique" | "accepted_values" | "between" | "min_rows", "column": "<a results column>",
     "values": [...] (accepted_values), "min": <number>, "max": <number> (between; min_rows uses min)}.
    Only the bounds the user said: "never negative" is {"rule": "between", "column": ..., "min": 0} with no max.
    The contract gets a new version and the results card comes back. Ends your turn. If it returns problems (a
    required check can't be removed, say), tell the user plainly that nothing changed.

    Args:
      rules: checks to add, as above.
      remove: checks to remove: {"rule": ..., "column": ...}.
    """
    request_id, user = who(tool_context)
    return answer(tool_context, await in_thread(builder().request_model_change, request_id, user, rules,
                                                tool_context.state.get("temp:token"), remove))


# --- screen ----------------------------------------------------------------------------------------------------

async def ask_user(tool_context: ToolContext, question: str, detail: str, options: list[str] | None = None,
                   input_type: str | None = None) -> dict:
    """Asks the user one question, and ends your turn.

    Args:
      question: the question, in one short sentence.
      detail: what it asks for, like "owner" or "kpi".
      options: buttons, when there are choices.
      input_type: "text" when the user should type the answer.
    """
    return show(tool_context, question, {"type": "question", "id": f"q-{uuid4().hex[:6]}", "detail": detail,
                                         "options": options or [], "input": input_type})


async def show_contract_card(tool_context: ToolContext) -> dict:
    """Generates the data contract from the details, checks it, and shows the contract card. Ends your turn. If it
    returns problems, ask the user about them."""
    request_id, user = who(tool_context)
    return answer(tool_context, await in_thread(builder().contract_card, request_id, user))


async def retry_preview(tool_context: ToolContext) -> dict:
    """Runs the model's preview again after it failed. Ends your turn."""
    request_id, user = who(tool_context)
    return answer(tool_context, await in_thread(builder().model_card, request_id, user,
                                                tool_context.state.get("temp:token")))


# --- act (each only for the user's tap on the card's button) ----------------------------------------------------

async def approve_contract(tool_context: ToolContext) -> dict:
    """The user tapped Approve contract: generates the dbt model and shows its preview card. Ends your turn."""
    request_id, user = who(tool_context)
    return answer(tool_context, await in_thread(builder().approve_contract, request_id, user, said(tool_context),
                                                tool_context.state.get("temp:token")))


async def approve_model(tool_context: ToolContext) -> dict:
    """The user tapped Approve model: builds it in DEV, then raises the pull request. Ends your turn."""
    request_id, user = who(tool_context)
    return answer(tool_context, await in_thread(builder().approve_model, request_id, user, said(tool_context),
                                                tool_context.state.get("temp:token")))


async def decline(tool_context: ToolContext) -> dict:
    """The user tapped Decline: closes the request, with their reason. Ends your turn."""
    request_id, user = who(tool_context)
    return answer(tool_context, await in_thread(builder().decline, request_id, user, said(tool_context),
                                                tool_context.state.get("temp:reason")))


async def cancel(tool_context: ToolContext, reason: str) -> dict:
    """The user chose "Cancel request" (for example, the data the measure needs doesn't exist). Closes the request
    before anything is built. Ends your turn.

    Args:
      reason: why, in a few words, like "Source data not available".
    """
    request_id, user = who(tool_context)
    if said(tool_context).lower() not in ("cancel request", "cancel", "cancel the request"):
        return {"not_done": "Only when the user chooses Cancel request. Ask them first, with that as a button."}
    return answer(tool_context, await in_thread(builder().cancel, request_id, user, reason))


# --- a live product: the owner's review, retiring ---------------------------------------------------------------

async def show_review_card(tool_context: ToolContext) -> dict:
    """The owner's review of the live product this request is about: usage, dates, Keep it or Retire it. Ends your
    turn."""
    request_id, user = who(tool_context)
    return answer(tool_context, await in_thread(builder().lifecycle.review_card, request_id, user))


async def show_retire_card(tool_context: ToolContext, reason: str, retire_on: str | None = None) -> dict:
    """What retiring the product this request is about means (or, past its retire date, removing it). Ends your turn.

    Args:
      reason: why it's being retired, in the user's words (kept in the record).
      retire_on: the date it retires, like 2027-06-30, only if the user gave one (30 days from today otherwise).
    """
    request_id, user = who(tool_context)
    return answer(tool_context, await in_thread(builder().lifecycle.retire_card, request_id, user, reason, retire_on))


async def approve_retire(tool_context: ToolContext) -> dict:
    """The user tapped Retire data product or Remove data product: raises the pull request. Ends your turn."""
    request_id, user = who(tool_context)
    return answer(tool_context, await in_thread(builder().lifecycle.approve, request_id, user, said(tool_context),
                                                "approve_retire"))


async def keep_product(tool_context: ToolContext) -> dict:
    """The user tapped Keep it on the review card: raises the pull request that moves the next review date. Ends
    your turn."""
    request_id, user = who(tool_context)
    return answer(tool_context, await in_thread(builder().lifecycle.approve, request_id, user, said(tool_context),
                                                "keep_product"))


async def show_version_card(tool_context: ToolContext) -> dict:
    """For a request of kind promote or drop_version: switching everyone to the product's newer version, or removing
    its older version. Ends your turn."""
    request_id, user = who(tool_context)
    return answer(tool_context, await in_thread(builder().lifecycle.version_card, request_id, user))


async def approve_version(tool_context: ToolContext) -> dict:
    """The user tapped Switch everyone over or Remove old version: raises the pull request. Ends your turn."""
    request_id, user = who(tool_context)
    return answer(tool_context, await in_thread(builder().lifecycle.approve, request_id, user, said(tool_context),
                                                "approve_version"))


async def start_over(tool_context: ToolContext) -> dict:
    """After the edit limit: start this request again from the details (the user chose "Start over")."""
    request_id, user = who(tool_context)
    return await in_thread(builder().start_over, request_id, user)


async def hand_off(tool_context: ToolContext) -> dict:
    """After the edit limit: hand the request to a data engineer (the user chose "Hand off")."""
    request_id, user = who(tool_context)
    return answer(tool_context, await in_thread(builder().hand_off, request_id, user))


ALWAYS = [browse_catalog, describe_table, lookup_kpi, find_existing_product]
JOURNEY = [ask_user, set_inputs, choose_kpi, set_custom_kpi, set_output, edit, request_model_change,
           show_contract_card, retry_preview,
           approve_contract, approve_model, decline, cancel, start_over, hand_off, show_review_card,
           show_retire_card, approve_retire, keep_product, show_version_card, approve_version]

# Which tools exist in each state: the request's state decides, not the model.
# no ask_user while a contract or model card is on screen: a question would replace the card, and its buttons
# can't approve anything. The agent answers in words; the card keeps its buttons.
_review = {"edit", "set_output", "choose_kpi", "set_custom_kpi", "decline"}
BY_STATE = {
    "DRAFT": {"set_inputs", "choose_kpi", "set_custom_kpi", "set_output", "ask_user", "show_contract_card", "cancel",
              "show_review_card", "show_retire_card", "show_version_card"},
    # a review or retire card is on screen: its buttons, or switching from a review to retiring
    "LIFECYCLE_REVIEW": {"approve_retire", "keep_product", "approve_version", "show_retire_card", "cancel"},
    "CONTRACT_REVIEW": _review | {"show_contract_card", "approve_contract", "cancel"},
    "MODEL_REVIEW": _review | {"approve_model", "request_model_change"},
    "PREVIEW_FAILED": {"retry_preview", "edit", "ask_user", "decline"},
    "DEV_BUILD_FAILED": {"approve_model", "ask_user", "decline"},
    "PR_FAILED": {"approve_model", "ask_user"},
    "PRECHECK": {"approve_model", "ask_user"},
    "CAP_REACHED": {"start_over", "hand_off", "ask_user"},
}
ACTION_FOR = {"Approve contract": "approve_contract", "Approve model": "approve_model", "Decline": "decline",
              "Retire data product": "approve_retire", "Remove data product": "approve_retire",
              "Keep it": "keep_product", "Switch everyone over": "approve_version",
              "Remove old version": "approve_version"}
