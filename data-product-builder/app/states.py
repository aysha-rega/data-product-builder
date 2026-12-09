"""The request's states, and the only moves between them.

A request follows the five steps of the flow:
  1. inputs and outputs are collected          DRAFT
  2. the contract is reviewed                  CONTRACT_REVIEW  (edit loops back, up to EDIT_CAP times)
  3. the dbt model is previewed and reviewed   MODEL_GENERATING → PREVIEW_RUNNING → MODEL_REVIEW
  4. it's built in DEV                         PRECHECK → DEV_BUILD_RUNNING → DEV_BUILT
  5. a pull request is raised                  PR_RAISING (branch, commit, PR) → PR_OPEN → MERGED → PROD_DEPLOYED
The DEV build comes first, so a build that fails never leaves a branch behind.

Any move not listed in MOVES is refused, so no code path can skip a step or approve something twice.
"""

from enum import StrEnum

EDIT_CAP = 3   # edits per review stage, then start over or hand off (the HSE reference runbook)
ABANDON_AFTER_DAYS = 14


class State(StrEnum):
    DRAFT = "DRAFT"
    CONTRACT_REVIEW = "CONTRACT_REVIEW"
    MODEL_GENERATING = "MODEL_GENERATING"
    PREVIEW_RUNNING = "PREVIEW_RUNNING"
    PREVIEW_FAILED = "PREVIEW_FAILED"
    MODEL_REVIEW = "MODEL_REVIEW"
    PRECHECK = "PRECHECK"
    DEV_BUILD_RUNNING = "DEV_BUILD_RUNNING"
    DEV_BUILD_FAILED = "DEV_BUILD_FAILED"
    DEV_BUILT = "DEV_BUILT"
    PR_RAISING = "PR_RAISING"
    PR_FAILED = "PR_FAILED"
    PR_OPEN = "PR_OPEN"
    PR_CLOSED = "PR_CLOSED"
    MERGED = "MERGED"
    PROD_DEPLOYED = "PROD_DEPLOYED"
    PROD_DEPLOY_FAILED = "PROD_DEPLOY_FAILED"
    DECLINED = "DECLINED"
    CAP_REACHED = "CAP_REACHED"
    HANDED_OFF = "HANDED_OFF"
    ABANDONED = "ABANDONED"
    LIFECYCLE_REVIEW = "LIFECYCLE_REVIEW"      # a review or retire card is on screen (a request about a live product)


class Event(StrEnum):
    """What happened. Each one is a move in MOVES."""
    DETAILS_COMPLETE = "details_complete"      # inputs and outputs collected, contract card shown
    EDIT = "edit"                              # a quick edit or a chat edit: a new version of the card
    APPROVE_CONTRACT = "approve_contract"
    MODEL_GENERATED = "model_generated"
    PREVIEW_DONE = "preview_done"
    PREVIEW_FAILED = "preview_failed"
    RETRY = "retry"
    BACK_TO_CONTRACT = "back_to_contract"      # a contract field changed during model review
    APPROVE_MODEL = "approve_model"
    PRECHECK_PASSED = "precheck_passed"
    PRECHECK_FAILED = "precheck_failed"        # main moved, an open PR, or the product is claimed
    DEV_BUILD_SUCCEEDED = "dev_build_succeeded"
    DEV_BUILD_FAILED = "dev_build_failed"
    PR_REQUESTED = "pr_requested"
    PR_RAISED = "pr_raised"
    PR_FAILED = "pr_failed"
    PR_MERGED = "pr_merged"
    PR_CLOSED = "pr_closed"
    PROD_DEPLOYED = "prod_deployed"
    PROD_DEPLOY_FAILED = "prod_deploy_failed"
    DECLINE = "decline"
    CAP_REACHED = "cap_reached"
    START_OVER = "start_over"
    HAND_OFF = "hand_off"
    ABANDON = "abandon"
    CANCEL = "cancel"                          # the user cancelled before approving anything (e.g. no source data)
    SHOW_LIFECYCLE = "show_lifecycle"          # a review or retire card shown for a live product
    APPROVE_LIFECYCLE = "approve_lifecycle"    # Keep it / Retire / Remove tapped: the pull request is raised


S, E = State, Event
MOVES: dict[tuple[State, Event], State] = {
    (S.DRAFT, E.DETAILS_COMPLETE): S.CONTRACT_REVIEW,
    (S.DRAFT, E.CANCEL): S.DECLINED,
    (S.DRAFT, E.SHOW_LIFECYCLE): S.LIFECYCLE_REVIEW,
    (S.LIFECYCLE_REVIEW, E.SHOW_LIFECYCLE): S.LIFECYCLE_REVIEW,
    (S.LIFECYCLE_REVIEW, E.APPROVE_LIFECYCLE): S.PR_RAISING,
    (S.LIFECYCLE_REVIEW, E.CANCEL): S.DECLINED,
    (S.CONTRACT_REVIEW, E.CANCEL): S.DECLINED,

    (S.CONTRACT_REVIEW, E.EDIT): S.CONTRACT_REVIEW,
    (S.CONTRACT_REVIEW, E.CAP_REACHED): S.CAP_REACHED,
    (S.CONTRACT_REVIEW, E.DECLINE): S.DECLINED,
    (S.CONTRACT_REVIEW, E.APPROVE_CONTRACT): S.MODEL_GENERATING,

    (S.MODEL_GENERATING, E.MODEL_GENERATED): S.PREVIEW_RUNNING,
    (S.PREVIEW_RUNNING, E.PREVIEW_DONE): S.MODEL_REVIEW,
    (S.PREVIEW_RUNNING, E.PREVIEW_FAILED): S.PREVIEW_FAILED,
    (S.PREVIEW_FAILED, E.RETRY): S.PREVIEW_RUNNING,
    (S.PREVIEW_FAILED, E.EDIT): S.MODEL_GENERATING,
    (S.PREVIEW_FAILED, E.DECLINE): S.DECLINED,

    (S.MODEL_REVIEW, E.EDIT): S.MODEL_GENERATING,
    (S.MODEL_REVIEW, E.CAP_REACHED): S.CAP_REACHED,
    (S.MODEL_REVIEW, E.BACK_TO_CONTRACT): S.CONTRACT_REVIEW,
    (S.MODEL_REVIEW, E.DECLINE): S.DECLINED,
    (S.MODEL_REVIEW, E.APPROVE_MODEL): S.PRECHECK,

    (S.PRECHECK, E.PRECHECK_PASSED): S.DEV_BUILD_RUNNING,
    (S.PRECHECK, E.PRECHECK_FAILED): S.MODEL_REVIEW,
    (S.DEV_BUILD_RUNNING, E.DEV_BUILD_SUCCEEDED): S.DEV_BUILT,
    (S.DEV_BUILD_RUNNING, E.DEV_BUILD_FAILED): S.DEV_BUILD_FAILED,
    (S.DEV_BUILD_FAILED, E.RETRY): S.DEV_BUILD_RUNNING,
    (S.DEV_BUILD_FAILED, E.EDIT): S.MODEL_GENERATING,

    (S.DEV_BUILT, E.PR_REQUESTED): S.PR_RAISING,
    (S.PR_RAISING, E.PR_RAISED): S.PR_OPEN,
    (S.PR_RAISING, E.PR_FAILED): S.PR_FAILED,
    (S.PR_FAILED, E.RETRY): S.PR_RAISING,
    (S.PR_OPEN, E.PR_MERGED): S.MERGED,
    (S.PR_OPEN, E.PR_CLOSED): S.PR_CLOSED,
    (S.MERGED, E.PROD_DEPLOYED): S.PROD_DEPLOYED,
    (S.MERGED, E.PROD_DEPLOY_FAILED): S.PROD_DEPLOY_FAILED,
    (S.PROD_DEPLOY_FAILED, E.RETRY): S.MERGED,

    (S.CAP_REACHED, E.START_OVER): S.DRAFT,
    (S.CAP_REACHED, E.HAND_OFF): S.HANDED_OFF,
}

FINAL = {S.PROD_DEPLOYED, S.DECLINED, S.HANDED_OFF, S.ABANDONED, S.PR_CLOSED}
# Steps that run outside a request (a SQL statement, a job run, a pull request): after a restart the reconciler
# looks them up by the id saved on the request.
RUNNING = {S.PREVIEW_RUNNING, S.DEV_BUILD_RUNNING, S.PR_RAISING, S.PR_OPEN, S.MERGED}
STAGE_OF = {S.CONTRACT_REVIEW: "contract", S.MODEL_REVIEW: "model", S.PREVIEW_FAILED: "model",
            S.DEV_BUILD_FAILED: "model"}   # where an edit counts against the cap

# Approved and merged: it's on main, so it can't be abandoned; it waits for gold (gold_sync.py) however long it takes.
NEVER_ABANDONED = {S.MERGED, S.PROD_DEPLOY_FAILED}

# Any other request that isn't finished can be abandoned after ABANDON_AFTER_DAYS idle.
for _state in State:
    if _state not in FINAL | NEVER_ABANDONED:
        MOVES[(_state, E.ABANDON)] = S.ABANDONED


def next_state(state: State, event: Event) -> State | None:
    """The state this event moves to, or None when it isn't allowed from here."""
    return MOVES.get((State(state), Event(event)))


def allowed_events(state: State) -> list[Event]:
    return [event for (from_state, event) in MOVES if from_state == State(state)]
