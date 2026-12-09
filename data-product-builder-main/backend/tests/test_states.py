from app.states import FINAL, MOVES, Event, State, allowed_events, next_state


def test_happy_path_follows_the_five_steps():
    path = [Event.DETAILS_COMPLETE, Event.APPROVE_CONTRACT, Event.MODEL_GENERATED, Event.PREVIEW_DONE,
            Event.APPROVE_MODEL, Event.PRECHECK_PASSED, Event.DEV_BUILD_SUCCEEDED,
            Event.PR_REQUESTED, Event.PR_RAISED, Event.PR_MERGED, Event.PROD_DEPLOYED]
    state = State.DRAFT
    for event in path:
        state = next_state(state, event)
        assert state is not None, f"{event} refused"
    assert state == State.PROD_DEPLOYED


def test_nothing_skips_a_step():
    assert next_state(State.DRAFT, Event.APPROVE_CONTRACT) is None
    assert next_state(State.CONTRACT_REVIEW, Event.APPROVE_MODEL) is None
    assert next_state(State.MODEL_REVIEW, Event.PR_REQUESTED) is None
    assert next_state(State.PREVIEW_RUNNING, Event.APPROVE_MODEL) is None


def test_final_states_have_no_way_out():
    for state in FINAL:
        assert allowed_events(state) == [], state


def test_every_unfinished_state_can_be_abandoned():
    for state in State:
        if state not in FINAL:
            assert next_state(state, Event.ABANDON) == State.ABANDONED


def test_every_state_is_reachable_from_draft():
    reached, frontier = {State.DRAFT}, [State.DRAFT]
    while frontier:
        state = frontier.pop()
        for (source, _), target in MOVES.items():
            if source == state and target not in reached:
                reached.add(target)
                frontier.append(target)
    assert reached == set(State)
