import site_notes


def turn(*blocks):
    return {"role": "assistant", "content": list(blocks)}


def test_the_log_keeps_browser_actions_and_what_the_page_showed():
    messages = [
        turn({"toolUse": {"toolUseId": "1", "name": "list_events", "input": {}}}),
        turn({"toolUse": {"toolUseId": "2", "name": "browser_click", "input": {"ref": "132"}}}),
        {"role": "user", "content": [{"toolResult": {"toolUseId": "2", "status": "success",
                                                     "content": [{"text": "Show bus journeys\n  now off"}]}}]},
        turn({"text": "Done."}),
    ]
    log = site_notes.browser_log(messages)
    assert log == 'browser_click {"ref": "132"}\n  → Show bus journeys now off'
    assert "list_events" not in log


def test_no_browser_no_log_and_long_results_are_cut():
    assert site_notes.browser_log([turn({"text": "hi"}), {"role": "user", "content": "plain"}]) == ""
    messages = [turn({"toolUse": {"toolUseId": "a", "name": "browser_open", "input": {"url": "https://x.ie"}}}),
                {"role": "user", "content": [{"toolResult": {"toolUseId": "a", "content": [{"text": "y" * 5000}]}}]}]
    assert len(site_notes.browser_log(messages)) < 400


def test_the_learner_is_told_what_was_asked():
    assert site_notes.request("book a train", "browser_open {}").startswith("The user asked: book a train")
    assert "never the user's name" in site_notes.LEARN
