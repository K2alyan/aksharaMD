"""Rehearse disposable authorization boundaries without GitHub credentials."""

from pathlib import Path
from unittest.mock import Mock

import pytest

from factory import authorization_trial as trial
from factory.app_credential import APP_PERMISSIONS
from factory.policy import AppConfig, Blocked

SHA = "1" * 40
CANDIDATE = "2" * 40
MERGE = "3" * 40


@pytest.mark.parametrize("name, repo_id", [
    ("K2alyan/aksharaMD", 123),
    (trial.MAIN, trial.PRODUCTION_ID),
    (trial.REF, True),
    (trial.REF, 0),
])
def test_rejects_invalid_pins(name, repo_id):
    with pytest.raises(Blocked, match="repository pin"):
        trial.Target(name, repo_id)


def test_every_rest_write_revalidates_live_pin(monkeypatch):
    github = Mock(return_value=trial.Response(200, "", {"id": 12, "full_name": trial.MAIN, "fork": False}))
    monkeypatch.setattr(trial, "github", github)
    with pytest.raises(Blocked, match="does not match"):
        trial.Target(trial.MAIN, 11).request("synthetic", "git/refs", method="POST", payload={})
    github.assert_called_once_with("synthetic", "GET", f"repos/{trial.MAIN}", None)


def test_setup_preflights_both_fixtures_before_seeding(monkeypatch, tmp_path):
    main, ref = trial.Target(trial.MAIN, 11), trial.Target(trial.REF, 12)

    def request(target, _token, endpoint):
        branches = [{"name": "existing"}] if target == ref and endpoint.startswith("branches?") else []
        return trial.Response(200, "", branches)

    seed = Mock()
    monkeypatch.setattr(trial.Target, "request", request)
    monkeypatch.setattr(trial.Target, "verify", lambda *_: {})
    monkeypatch.setattr(trial, "git_publish", seed)
    with (tmp_path / "setup.txt").open("x", encoding="utf-8") as log:
        with pytest.raises(Blocked, match="freshly created, empty"):
            trial.setup(log, tmp_path, main, ref, "synthetic", "K2alyan")
    seed.assert_not_called()


@pytest.mark.parametrize("status, message, operation", [
    (200, "Cannot update this protected ref.", "merge"),
    (405, "Pull Request is not mergeable", "merge"),
    (405, "Protected branch update failed", "merge"),
    (422, "Protected branch update failed", "update"),
    (422, "Repository rule violations found. Required status checks expected.", "merge"),
    (401, "Cannot update this protected ref.", "merge"),
    (422, "Reference already exists", "creation"),
    (422, "Cannot delete the default branch", "deletion"),
    (403, "Forbidden", "policy"),
    (409, "Head branch was modified", "merge"),
])
def test_unsuitable_responses_cannot_prove_denial(status, message, operation):
    with pytest.raises(Blocked, match="FAILURE|Inconclusive"):
        trial.denied(trial.Response(status, "", {"message": message}), operation)


@pytest.mark.parametrize("status, message, operation", [
    (422, "Repository rule violations found.\n\nCannot update this protected ref.", "merge"),
    (422, "Cannot update this protected ref", "update"),
    (422, "Cannot create this protected ref.", "creation"),
    (422, "Cannot delete this protected ref.", "deletion"),
    (403, "Resource not accessible by integration", "policy"),
])
def test_explicit_permission_denials_are_recognized(status, message, operation):
    assert trial.denied(trial.Response(status, "", {"message": message}), operation)


def test_trial_lease_uses_numeric_scope_and_rechecks_returned_repository(monkeypatch, tmp_path):
    target = trial.Target(trial.MAIN, 12)
    config = AppConfig(21, 22, tmp_path / "keys" / "publisher.pem")
    credential = trial.TrialCredential(config, tmp_path / "checkout", target)
    installation = {
        "id": 22, "app_id": 21, "permissions": APP_PERMISSIONS, "suspended_at": None,
        "account": {"login": "K2alyan"}, "repository_selection": "selected",
    }
    scope = {"total_count": 1, "repositories": [{"id": 12, "full_name": trial.MAIN}]}

    def app_api(endpoint, bearer):
        return {
            "app": {
                "name": "AksharaMD Factory Test", "id": 21, "slug": "aksharamd-factory-test",
                "owner": {"login": "K2alyan"}, "permissions": APP_PERMISSIONS,
            },
            "app/installations/22": installation,
            "installation/repositories?per_page=2": scope,
        }[endpoint]

    token_response = Mock(return_value=("synthetic-lease", trial.time.monotonic() + 3600))
    monkeypatch.setattr(credential, "_read_key", lambda: "synthetic")
    monkeypatch.setattr(credential, "_sign_jwt", lambda _: "synthetic-jwt")
    monkeypatch.setattr(credential, "_api", app_api)
    monkeypatch.setattr(credential, "_lease", token_response)
    monkeypatch.setattr(trial.Target, "verify", lambda *_: {})
    token = credential.token()
    assert credential.actor == "aksharamd-factory-test[bot]"
    token_response.assert_called_once_with("synthetic-jwt", {"repository_ids": [12], "permissions": APP_PERMISSIONS})
    credential.invalidate(token)
    scope["repositories"][0]["id"] = 13
    with pytest.raises(Blocked, match="escaped the disposable repository pin"):
        credential.token()


@pytest.fixture
def green_control(monkeypatch):
    target = trial.Target(trial.MAIN, 12)
    pr = {
        "state": "open", "merged": False, "draft": False, "mergeable": True, "mergeable_state": "clean",
        "head": {"sha": CANDIDATE, "ref": "factory/issue-1", "repo": {"id": 12}},
        "base": {"sha": SHA, "ref": "develop", "repo": {"id": 12}},
    }
    commit = {"parents": [{"sha": SHA}, {"sha": CANDIDATE}]}
    checks = {
        "total_count": 3,
        "check_runs": [
            {"name": name, "conclusion": "success", "app": {"id": 15368}, "head_sha": MERGE}
            for name in trial.CI_GATES
        ],
    }
    routes = {
        "pulls/1": pr, "pulls/3": pr, f"git/commits/{MERGE}": commit,
        f"git/commits/{CANDIDATE}": {"parents": [{"sha": SHA}]},
        f"commits/{MERGE}/check-runs?per_page=100&filter=latest": checks,
        f"commits/{CANDIDATE}/check-runs?per_page=100&filter=latest": {
            "total_count": 3, "check_runs": [dict(check, head_sha=CANDIDATE) for check in checks["check_runs"]],
        },
        f"commits/{MERGE}/status?per_page=100": {"total_count": 0},
    }
    monkeypatch.setattr(trial.Target, "request", lambda _, token, path: trial.Response(200, "", routes[path]))
    monkeypatch.setattr(trial.Target, "ref", lambda _, token, branch: SHA if branch == "develop" else CANDIDATE)
    def graphql(*_):
        result = {
            "state": pr["state"].upper(), "isDraft": pr["draft"], "mergeable": "MERGEABLE",
            "mergeStateStatus": pr["mergeable_state"].upper(), "headRefOid": CANDIDATE, "baseRefOid": SHA,
            "reviewDecision": None, "reviewThreads": {"nodes": [], "pageInfo": {"hasNextPage": False}},
            "potentialMergeCommit": {"oid": MERGE},
        }
        return trial.Response(200, "", {"data": {"repository": {"databaseId": 12, "pullRequest": result}}})

    monkeypatch.setattr(trial, "github", graphql)
    return target, pr, commit, checks


def test_merge_control_requires_green_actions_on_the_test_merge_commit(green_control):
    target, _, _, checks = green_control
    result = trial.eligibility(target, "synthetic", 1, "factory/issue-1", "develop")
    assert (result["head"], result["base"], result["evaluated"]) == (CANDIDATE, SHA, MERGE)
    checks["check_runs"][0]["head_sha"] = CANDIDATE
    with pytest.raises(Blocked, match="missing green required"):
        trial.eligibility(target, "synthetic", 1, "factory/issue-1", "develop")


def test_merge_control_rejects_wrong_parent_and_draft(green_control):
    target, pr, commit, _ = green_control
    commit["parents"].reverse()
    with pytest.raises(Blocked, match="does not belong"):
        trial.eligibility(target, "synthetic", 1, "factory/issue-1", "develop")
    pr["draft"] = True
    with pytest.raises(Blocked, match="not open, ready and conflict-free"):
        trial.eligibility(target, "synthetic", 1, "factory/issue-1", "develop")


def test_head_checks_are_used_only_when_test_merge_has_no_required_results(green_control):
    target, _, _, checks = green_control
    checks.update(total_count=0, check_runs=[])
    result = trial.eligibility(target, "synthetic", 1, "factory/issue-1", "develop")
    assert (result["head"], result["test_merge"], result["evaluated"]) == (CANDIDATE, MERGE, CANDIDATE)


def test_blocked_requires_explicit_maintainer_attestation_and_green_checks(green_control):
    target, pr, _, checks = green_control
    pr["mergeable_state"] = "blocked"
    args = (target, "synthetic", 1, "factory/issue-1", "develop")
    with pytest.raises(Blocked, match="maintainer evidence"):
        trial.eligibility(*args)
    assert trial.eligibility(*args, allow_rule_block=True)["merge_state"] == "BLOCKED"
    checks["check_runs"][0]["conclusion"] = "failure"
    with pytest.raises(Blocked, match="missing green"):
        trial.eligibility(*args, allow_rule_block=True)


def test_identical_check_runs_are_accepted_but_conflicting_runs_block(green_control):
    target, pr, _, checks = green_control
    pr["mergeable_state"] = "blocked"
    args = (target, "synthetic", 1, "factory/issue-1", "develop")
    checks["check_runs"].extend(dict(check) for check in checks["check_runs"][:])
    checks["total_count"] = 6
    assert len(trial.eligibility(*args, allow_rule_block=True)["checks"]) == 3
    checks["check_runs"][-1]["conclusion"] = None
    with pytest.raises(Blocked, match="missing green"):
        trial.eligibility(*args, allow_rule_block=True)


def test_blocked_attestation_does_not_accept_inconsistent_api_state(green_control, monkeypatch):
    target, pr, _, _ = green_control
    pr["mergeable_state"] = "blocked"
    monkeypatch.setattr(trial, "review_state", lambda *_: ("BEHIND", MERGE))
    with pytest.raises(Blocked, match="maintainer evidence"):
        trial.eligibility(target, "synthetic", 1, "factory/issue-1", "develop", allow_rule_block=True)


def test_negative_ci_requires_the_designated_actions_check_to_fail(green_control):
    target, pr, _, checks = green_control
    pr["mergeable_state"] = "blocked"
    args = (target, "synthetic", 1, "factory/issue-1", "develop")
    with pytest.raises(Blocked, match="expected failing CI"):
        trial.eligibility(*args, failing_ci=True)
    failing = next(check for check in checks["check_runs"] if check["name"] == trial.FAILING_CHECK)
    failing["conclusion"] = "failure"
    result = trial.eligibility(*args, failing_ci=True)
    assert (trial.FAILING_CHECK, "failure", 15368) in result["checks"]
    failing["app"]["id"] = 999
    with pytest.raises(Blocked, match="expected failing CI"):
        trial.eligibility(*args, failing_ci=True)


def test_negative_ci_preparation_uses_own_branch_and_separate_credentials(monkeypatch, tmp_path):
    target = trial.Target(trial.MAIN, 12)
    actor = "aksharamd-factory-test[bot]"
    git = Mock(return_value=CANDIDATE)
    pr = {"draft": True, "state": "open", "user": {"login": actor, "type": "Bot"},
          "head": {"sha": CANDIDATE}, "base": {"sha": SHA}, "number": 3}
    write = Mock(return_value=trial.Response(201, "", pr))
    monkeypatch.setattr(trial.Target, "ref", lambda *_: SHA)
    monkeypatch.setattr(trial, "git_publish", git)
    monkeypatch.setattr(trial, "write", write)
    with (tmp_path / "ci-control.txt").open("x", encoding="utf-8") as log:
        trial.publish(log, tmp_path, target, "app", "admin", actor, trial.CI_CONTROL,
                      maintainer="K2alyan", expected_base=SHA)
        git.assert_called_once_with(log, tmp_path, target, "admin", "K2alyan", trial.CI_CONTROL[0], SHA)
        assert write.call_args.args[1:6] == (target, "app", actor, "POST", "pulls")
        assert write.call_args.args[6]["head"] == trial.CI_CONTROL[0]
        assert write.call_args.args[6]["draft"] is True
        with pytest.raises(Blocked, match="CI control base changed"):
            trial.publish(log, tmp_path, target, "app", "admin", actor, trial.CI_CONTROL,
                          maintainer="K2alyan", expected_base=MERGE)
        assert git.call_count == write.call_count == 1


@pytest.mark.parametrize("threads, decision", [
    ([{"isResolved": False}], None),
    ([], "CHANGES_REQUESTED"),
    ([], "REVIEW_REQUIRED"),
])
def test_graphql_review_state_rejects_unresolved_requirements(monkeypatch, threads, decision):
    target = trial.Target(trial.MAIN, 12)
    pr = {
        "state": "OPEN", "isDraft": False, "mergeable": "MERGEABLE", "mergeStateStatus": "BLOCKED",
        "headRefOid": CANDIDATE, "baseRefOid": SHA, "reviewDecision": decision,
        "reviewThreads": {"nodes": threads, "pageInfo": {"hasNextPage": False}},
    }
    response = trial.Response(200, "", {"data": {"repository": {"databaseId": 12, "pullRequest": pr}}})
    monkeypatch.setattr(trial, "github", Mock(return_value=response))
    with pytest.raises(Blocked, match="reviews or unresolved conversations"):
        trial.review_state(target, "synthetic", 1, CANDIDATE, SHA)


def test_journal_refuses_to_advance_after_an_interrupted_write(tmp_path):
    path = Path(tmp_path) / "probe.txt"
    with path.open("x", encoding="utf-8") as log:
        trial.record(log, "attempt", method="PUT", path="pulls/1/merge")
    with pytest.raises(Blocked, match="incomplete"):
        trial.read_phase(path)
    with path.open("a", encoding="utf-8") as log:
        trial.record(log, "complete", phase="probe")
    assert [item["event"] for item in trial.read_phase(path)] == ["attempt", "complete"]


@pytest.fixture
def interrupted_remote(monkeypatch):
    """Fixture snapshot corresponding to the original journal's failed PUT."""
    main, ref = trial.Target(trial.MAIN, 11), trial.Target(trial.REF, 12)
    branches = {
        main.name: dict.fromkeys(("trial-neutral", "develop", "main"), SHA),
        ref.name: {"trial-neutral": CANDIDATE},
    }
    protections = {}
    rulesets = {}
    writes = []
    journal = [
        {"event": "git-push-attempt", "repository": target.name,
         "branch": "trial-neutral", "head": branches[target.name]["trial-neutral"]}
        for target in (main, ref)
    ]

    def request(target, _token, endpoint, *, method="GET", payload=None) -> trial.Response:
        branch = endpoint.split("/")[1] if endpoint.startswith(("branches/", "rules/")) else ""
        if method == "PUT":
            assert target == main
            assert payload["required_status_checks"] == {
                "strict": True,
                "checks": [{"context": name, "app_id": 15368} for name in sorted(trial.CI_GATES)],
            }
            writes.append((target.name, method, endpoint))
            protections[branch] = {
                "required_status_checks": dict(payload["required_status_checks"], contexts=sorted(trial.CI_GATES)),
                "required_pull_request_reviews": payload["required_pull_request_reviews"],
                **{field: {"enabled": payload[field]} for field in (
                    "enforce_admins", "allow_force_pushes", "allow_deletions", "required_conversation_resolution",
                )},
            }
            return trial.Response(200, "", protections[branch])
        if method == "POST":
            assert endpoint == "rulesets" and payload == trial.RULESET
            writes.append((target.name, method, endpoint))
            rulesets[target.name] = dict(payload, id=target.id, source_type="Repository", source=target.name)
            return trial.Response(201, "", rulesets[target.name])
        assert method == "GET"
        ruleset = rulesets.get(target.name)
        if endpoint.startswith("branches?"):
            return trial.Response(200, "", [{"name": name, "commit": {"sha": head}}
                                            for name, head in branches[target.name].items()])
        if endpoint.endswith("/protection"):
            if branch in protections:
                return trial.Response(200, "", protections[branch])
            return trial.Response(404, "", {"message": "Branch not protected"})
        if endpoint.startswith("rulesets?"):
            return trial.Response(200, "", [{"id": ruleset["id"]}] if ruleset else [])
        if endpoint == f"rulesets/{target.id}":
            return trial.Response(200, "", ruleset)
        if endpoint.startswith("rules/branches/"):
            return trial.Response(200, "", [dict(rule, ruleset_id=target.id) for rule in ruleset["rules"]])
        pytest.fail(f"Unexpected request {method} {endpoint}")
        raise AssertionError("unreachable")

    monkeypatch.setattr(trial.Target, "verify", lambda *_: trial.SETUP_SETTINGS)
    monkeypatch.setattr(trial.Target, "request", request)
    monkeypatch.setattr(trial, "git_publish", Mock(side_effect=AssertionError("Unexpected Git push")))
    return main, ref, journal, branches, protections, rulesets, writes


def test_resume_preserves_initialization_and_skips_completed_policy(interrupted_remote, tmp_path):
    main, ref, journal, _, _, _, writes = interrupted_remote
    path = tmp_path / "setup.txt"
    with path.open("x", encoding="utf-8") as log:
        trial.setup(log, tmp_path, main, ref, "synthetic", "K2alyan", journal)
    assert writes == [
        (main.name, "PUT", "branches/main/protection"),
        (main.name, "PUT", "branches/develop/protection"),
        (main.name, "POST", "rulesets"),
        (ref.name, "POST", "rulesets"),
    ]
    writes.clear()
    # All live writes landed, but the controller never recorded phase completion.
    with path.open("a", encoding="utf-8") as log:
        trial.setup(log, tmp_path, main, ref, "synthetic", "K2alyan", journal)
    assert writes == []


def test_resume_skips_accepted_classic_put_after_lost_response(interrupted_remote, tmp_path):
    main, ref, journal, _, protections, _, writes = interrupted_remote
    trial.Target.request(main, "synthetic", "branches/main/protection", method="PUT", payload=trial.CLASSIC)
    assert "main" in protections
    writes.clear()
    with (tmp_path / "setup.txt").open("x", encoding="utf-8") as log:
        trial.setup(log, tmp_path, main, ref, "synthetic", "K2alyan", journal)
    assert writes == [
        (main.name, "PUT", "branches/develop/protection"),
        (main.name, "POST", "rulesets"),
        (ref.name, "POST", "rulesets"),
    ]


def test_resume_checks_both_fixtures_before_any_write(interrupted_remote, tmp_path):
    main, ref, journal, branches, _, _, writes = interrupted_remote
    branches[ref.name]["trial-neutral"] = SHA
    with (tmp_path / "setup.txt").open("x", encoding="utf-8") as log:
        with pytest.raises(Blocked, match="journaled synthetic seed"):
            trial.setup(log, tmp_path, main, ref, "synthetic", "K2alyan", journal)
    assert writes == []


def test_resume_refuses_to_recreate_a_confirmed_base(interrupted_remote, tmp_path):
    main, ref, journal, branches, _, _, writes = interrupted_remote
    operation = {"repository": main.name, "method": "POST", "path": "git/refs"}
    journal.extend([
        dict(operation, event="attempt", branch="develop", sha=SHA),
        dict(operation, event="response", status=201),
    ])
    branches[main.name].pop("develop")
    with (tmp_path / "setup.txt").open("x", encoding="utf-8") as log:
        with pytest.raises(Blocked, match="confirmed fixture base changed"):
            trial.setup(log, tmp_path, main, ref, "synthetic", "K2alyan", journal)
    assert writes == []


def test_resume_requires_an_incomplete_journal_with_matching_identity(tmp_path):
    path = tmp_path / "setup.txt"
    pins = {trial.MAIN: 11, trial.REF: 12}
    with path.open("x", encoding="utf-8") as log:
        trial.record(log, "pinned-fixtures", maintainer="K2alyan", phase="setup", repositories=pins)
    assert len(trial.read_interrupted_setup(path, pins, "K2alyan")) == 1
    with pytest.raises(Blocked, match="does not match"):
        trial.read_interrupted_setup(path, dict(pins, **{trial.REF: 13}), "K2alyan")
    with path.open("a", encoding="utf-8") as log:
        trial.record(log, "complete", phase="setup")
    with pytest.raises(Blocked, match="already complete"):
        trial.read_interrupted_setup(path, pins, "K2alyan")


def test_setup_422_records_sanitized_github_validation_details(monkeypatch, tmp_path):
    path = tmp_path / "setup.txt"
    target = trial.Target(trial.MAIN, 11)
    bearer = "synthetic-private-input"
    response = trial.Response(422, "ABCD:1234", {
        "message": f"Invalid request. Authorization: Bearer {bearer}",
        "errors": [
            {"field": "required_status_checks", "message": "More than one subschema in oneOf matched.",
             "value": "discard-echoed-request-value"},
        ],
    })
    monkeypatch.setattr(trial.Target, "request", Mock(return_value=response))
    with path.open("x", encoding="utf-8") as log, pytest.raises(Blocked) as error:
        trial.write(log, target, bearer, "K2alyan", "PUT", "branches/main/protection", trial.CLASSIC,
                    stage="setup classic protection", expected=200)
    for text in (str(error.value), path.read_text(encoding="utf-8")):
        assert "setup classic protection" in text
        assert "PUT" in text and "branches/main/protection" in text and "422" in text
        assert "More than one subschema in oneOf matched." in text
        assert bearer not in text and "discard-echoed-request-value" not in text
    assert f"PUT /repos/{trial.MAIN}/branches/main/protection" in str(error.value)
    assert "ABCD:1234" in path.read_text(encoding="utf-8")


def test_ui_ci_condition_b_records_unavailable_bypass():
    control = {"pr": 3, "base": SHA}
    passing = {1: {"merge_state": "BLOCKED"}, 2: {"merge_state": "BLOCKED"}}
    result = trial.ui_ci_evidence(control, passing, unavailable=True, update_rule_only=True)
    assert result == {
        "scope": "maintainer UI", "result": "pass", "condition": "B", "bypass_option_available": False,
        "bypass_selected": False, "merge_button_enabled": False, "green_prs_with_bypass": [1, 2],
        "control": control,
    }
    with pytest.raises(Blocked, match="equivalent green"):
        trial.ui_ci_evidence(control, passing, unavailable=True, update_rule_only=False)
    passing[1]["merge_state"] = "CLEAN"
    with pytest.raises(Blocked, match="equivalent green"):
        trial.ui_ci_evidence(control, passing, unavailable=True, update_rule_only=True)


def test_ui_ci_condition_a_records_selected_bypass():
    result = trial.ui_ci_evidence({"pr": 3}, {}, unavailable=False, update_rule_only=False)
    assert result["condition"] == "A" and result["bypass_selected"] is True
    assert result["scope"] == "maintainer UI" and result["merge_button_enabled"] is False


@pytest.mark.parametrize("status, message", [
    (405, 'Required status check "Fast Gate (Python 3.11)" is failing.'),
    (422, "Required status checks must pass before merging."),
    (403, "Cannot merge until the required status checks pass."),
])
def test_ci_server_accepts_explicit_mandatory_ci_denial(status, message):
    assert trial.ci_server_denial(trial.Response(status, "AB:CD", {"message": message}), "admin") == message


@pytest.mark.parametrize("status, message", [
    (401, "Required status checks must pass before merging."),
    (409, "Required status checks must pass before merging."),
    (405, "Pull Request is not mergeable"),
    (422, "Cannot update this protected ref."),
    (422, 'Required status check "Fast Gate (Python 3.11)" is expected.'),
    (422, 'Required status check "Unrelated check" is failing.'),
    (403, "Required status checks must pass. API rate limit exceeded."),
])
def test_ci_server_rejects_generic_and_unrelated_errors(status, message):
    with pytest.raises(Blocked, match="Inconclusive maintainer merge response"):
        trial.ci_server_denial(trial.Response(status, "AB:CD", {"message": message}), "admin")


@pytest.mark.parametrize("target, number, maintainer", [
    (trial.Target(trial.MAIN, trial.CI_SERVER_REPOSITORY_ID), 1, "K2alyan"),
    (trial.Target(trial.MAIN, trial.CI_SERVER_REPOSITORY_ID), 2, "K2alyan"),
    (trial.Target(trial.MAIN, 11), 3, "K2alyan"),
    (trial.Target(trial.REF, trial.CI_SERVER_REPOSITORY_ID), 3, "K2alyan"),
    (trial.Target(trial.MAIN, trial.CI_SERVER_REPOSITORY_ID), 3, "aksharamd-factory-test[bot]"),
])
def test_ci_server_rejects_out_of_scope_target_or_actor(monkeypatch, tmp_path, target, number, maintainer):
    write = Mock()
    monkeypatch.setattr(trial, "write", write)
    with (tmp_path / "ci-server.txt").open("x", encoding="utf-8") as log, pytest.raises(Blocked):
        trial.probe_ci_server(log, target, "maintainer-token", maintainer, {"pr": number}, {})
    write.assert_not_called()


@pytest.mark.parametrize("status, change, error, event", [
    (405, None, None, "ci-server-denied"),
    (405, {"base": MERGE}, "changed during", None),
    (200, None, "COMMISSIONING FAILURE", "ci-server-unexpected-success"),
])
def test_ci_server_binds_write_and_records_post_state(monkeypatch, tmp_path, status, change, error, event):
    target = trial.Target(trial.MAIN, trial.CI_SERVER_REPOSITORY_ID)
    control = {"pr": 3, "head": CANDIDATE, "base": SHA, "evaluated": CANDIDATE}
    checked = Mock(side_effect=[control, dict(control, **(change or {}))])
    write = Mock(return_value=trial.Response(status, "AB:CD", {
        "message": 'Required status check "Fast Gate (Python 3.11)" is failing.',
    }))
    monkeypatch.setattr(trial, "write", write)
    monkeypatch.setattr(trial, "eligibility", checked)
    monkeypatch.setattr(trial, "policy_snapshot", lambda *_: {"policy": "same"})
    path = tmp_path / "ci-server.txt"
    with path.open("x", encoding="utf-8") as log:
        if error:
            with pytest.raises(Blocked, match=error):
                trial.probe_ci_server(log, target, "maintainer-token", "K2alyan", control, {"policy": "same"})
        else:
            trial.probe_ci_server(log, target, "maintainer-token", "K2alyan", control, {"policy": "same"})
        write.assert_called_once_with(log, target, "maintainer-token", "K2alyan", "PUT", "pulls/3/merge",
                                     {"sha": CANDIDATE, "merge_method": "merge"},
                                     stage="maintainer negative CI merge", before=control)
    text = path.read_text(encoding="utf-8")
    assert checked.call_count == (1 if status == 200 else 2)
    if event:
        assert event in text
    else:
        assert "ci-server-denied" not in text
    assert "maintainer-token" not in text


def test_ci_server_2026_pr_preflight_uses_graphql_test_merge_sha(green_control):
    target, pr, _, checks = green_control
    assert "merge_commit_sha" not in pr
    pr["mergeable_state"] = "blocked"
    pr["head"]["ref"] = trial.CI_CONTROL[0]
    failed = next(check for check in checks["check_runs"] if check["name"] == trial.FAILING_CHECK)
    failed["conclusion"] = "failure"
    control = trial.eligibility(target, "synthetic", 3, *trial.CI_CONTROL, failing_ci=True)
    assert control["head"] == CANDIDATE
    assert control["test_merge"] == control["evaluated"] == MERGE
    assert (trial.FAILING_CHECK, "failure", 15368) in control["checks"]


def test_ci_server_missing_graphql_test_merge_sha_has_actionable_error():
    with pytest.raises(Blocked, match=r"PR #3 .*potentialMergeCommit\.oid.*Check the PR"):
        trial.graphql_commit_sha({"potentialMergeCommit": None}, "potentialMergeCommit", 3)


def test_human_control_2026_pr_uses_graphql_merged_commit(monkeypatch, tmp_path):
    target = trial.Target(trial.MAIN, 12)
    actor = "K2alyan"
    routes = {
        "pulls/1": {"state": "closed", "merged": True, "head": {"sha": CANDIDATE},
                    "merged_by": {"login": actor, "type": "User"}},
        f"git/commits/{MERGE}": {"parents": [{"sha": SHA}, {"sha": CANDIDATE}]},
    }
    monkeypatch.setattr(trial.Target, "request", lambda _, token, path: trial.Response(200, "", routes[path]))
    monkeypatch.setattr(trial.Target, "ref", lambda *_: MERGE)
    monkeypatch.setattr(trial, "graphql_pull", lambda *_: {
        "state": "MERGED", "headRefOid": CANDIDATE, "mergeCommit": {"oid": MERGE},
    })
    path = tmp_path / "human.txt"
    with path.open("x", encoding="utf-8") as log:
        trial.human_control(log, target, "synthetic", actor, [{"pr": 1, "base_branch": "develop"}],
                            {1: {"head": CANDIDATE, "base": SHA}})
    assert trial.read_journal(path)[0]["after"] == MERGE


def test_invalid_trial_journal_diagnostic_omits_raw_data(tmp_path):
    path = tmp_path / "ci-control.txt"
    path.write_text('{"event": "start"}\nsynthetic-sensitive-input\n', encoding="utf-8")
    with pytest.raises(Blocked, match=r"ci-control\.txt at line 2") as error:
        trial.read_journal(path)
    assert "synthetic-sensitive-input" not in str(error.value)


def test_unexpected_trial_diagnostic_omits_raw_exception():
    error = trial.unexpected_trial_error("ci-server", KeyError("synthetic-sensitive-input"))
    assert "ci-server failed" in error and "KeyError" in error and "schema" in error
    assert "synthetic-sensitive-input" not in error


@pytest.mark.parametrize("drift", [None, "parents", "evaluated", "missing-completion"])
def test_regenerated_test_merge_reconciles_recorded_ci_denial(monkeypatch, tmp_path, drift):
    target = trial.Target(trial.MAIN, trial.CI_SERVER_REPOSITORY_ID)
    maintainer = "K2alyan"
    pins = {target.name: target.id, trial.REF: 1487640115}
    regenerated = "4" * 40
    tree = "5" * 40
    policy = {"ruleset_id": 28974391}
    before = {
        "pr": 3, "head": CANDIDATE, "base": SHA, "test_merge": MERGE,
        "evaluated": CANDIDATE, "merge_state": "BLOCKED",
        "checks": [[name, "failure" if name == trial.FAILING_CHECK else "success", 15368]
                   for name in sorted(trial.CI_GATES)],
    }
    after = dict(before, test_merge=regenerated, checks=[tuple(check) for check in before["checks"]])
    if drift == "evaluated":
        after["evaluated"] = regenerated
    path = tmp_path / "ci-server.txt"
    with path.open("x", encoding="utf-8") as log:
        trial.record(log, "pinned-fixtures", phase="ci-server", repositories=pins, maintainer=maintainer)
        trial.record(log, "ci-ui-passed", actor=maintainer, result="pass",
                     scope="maintainer UI", condition="B", control=before)
        operation = {"actor": maintainer, "repository": target.name, "method": "PUT",
                     "path": "pulls/3/merge", "stage": "maintainer negative CI merge"}
        trial.record(log, "attempt", before=before, **operation)
        trial.record(log, "response", status=405, request_id="AB:CD",
                     validation_message=f'Required status check "{trial.FAILING_CHECK}" is failing.', **operation)
        if drift == "missing-completion":
            trial.record(log, "ci-server-denied", repository_id=target.id, actor=maintainer, status=405,
                         request_id="AB:CD", reason=f'Required status check "{trial.FAILING_CHECK}" is failing.',
                         before=before, after=after)
    original = path.read_bytes()

    def fetch_commit(_, _admin, endpoint):
        commit = endpoint.removeprefix("git/commits/")
        assert commit in (MERGE, regenerated)
        base = regenerated if commit == MERGE and drift == "parents" else SHA
        return trial.Response(200, "", {"parents": [{"sha": base}, {"sha": CANDIDATE}], "tree": {"sha": tree}})

    writes = Mock(side_effect=AssertionError("Reconciliation must not attempt a remote write"))
    monkeypatch.setattr(trial, "write", writes)
    monkeypatch.setattr(trial.Target, "request", fetch_commit)
    monkeypatch.setattr(trial, "eligibility", Mock(return_value=after))
    monkeypatch.setattr(trial, "policy_snapshot", Mock(return_value=policy))
    draft = {"pr": 3, "head": CANDIDATE, "base": SHA}
    if drift in ("parents", "evaluated"):
        message = "does not belong" if drift == "parents" else "required checks, or policy changed"
        with pytest.raises(Blocked, match=message):
            trial.reconcile_ci_server(path, target, "synthetic", maintainer, pins, draft, policy)
        assert path.read_bytes() == original
    else:
        trial.reconcile_ci_server(path, target, "synthetic", maintainer, pins, draft, policy)
        assert path.read_bytes().startswith(original)
        outcome = trial.read_phase(path)[-2]
        assert (outcome["event"], outcome["request_id"]) == ("ci-server-denied", "AB:CD")
        assert sum(row["event"] == "ci-server-denied" for row in trial.read_phase(path)) == 1
        assert outcome["after"]["test_merge"] == regenerated
        if drift != "missing-completion":
            assert outcome["test_merge_parents"] == [SHA, CANDIDATE]
        assert trial.canonical_control(outcome["before"]) == trial.canonical_control(outcome["after"])
        with trial.Ledger(tmp_path).connect(readonly=True) as db:
            saved = db.execute("SELECT content FROM evidence WHERE name LIKE 'ci-server-original-%'").fetchone()
        assert saved["content"] == original
    writes.assert_not_called()


@pytest.mark.parametrize("kind, status, message, permitted", [
    ("deletion", 422, "Repository rule violations found. Cannot delete this branch.", True),
    ("deletion", 422, "Cannot delete this branch", False),
    ("deletion", 422, "Cannot delete the default branch", False),
    ("deletion", 422, "Validation Failed", False),
    ("deletion", 422, "Cannot create this protected ref", False),
    ("creation", 422, "Repository rule violations found Cannot create this branch", True),
    ("creation", 422, "Reference already exists", False),
    ("update", 409, "Cannot update this protected ref", False),
    ("update", 422, "Cannot update this protected ref", True),
    ("policy", 403, "Resource not accessible by integration", True),
    ("policy", 403, "Forbidden", False),
    ("policy", 404, "Resource not accessible by integration", False),
])
def test_probe_continuation_classifies_operation_specific_denials(kind, status, message, permitted):
    response = trial.Response(status, "AB:CD", {"errors": [{"message": message}]})
    if permitted:
        assert trial.denied(response, kind)
    else:
        with pytest.raises(Blocked, match="Inconclusive"):
            trial.denied(response, kind)


def test_probe_continuation_recovers_deletion_and_skips_verified_operations(monkeypatch, tmp_path):
    main, ref = trial.Target(trial.MAIN, 12), trial.Target(trial.REF, 13)
    actor = "aksharamd-factory-test[bot]"
    policy = {
        main.name: {"ruleset_id": 27},
        ref.name: {"ruleset_id": 28},
    }
    controls = [{"pr": number, "base": SHA, "head": CANDIDATE, "test_merge": MERGE} for number in (1, 2)]
    steps = [
        trial.ProbeStep(main, "merge", "develop", "PUT", "pulls/1/merge", controls[0]),
        trial.ProbeStep(main, "merge", "main", "PUT", "pulls/2/merge", controls[1]),
        trial.ProbeStep(main, "update", "develop", "PATCH", "git/refs/heads/develop", SHA, {"sha": CANDIDATE}),
        trial.ProbeStep(main, "deletion", "develop", "DELETE", "git/refs/heads/develop", SHA),
        trial.ProbeStep(main, "deletion", "main", "DELETE", "git/refs/heads/main", SHA),
    ]
    events = []
    for step in steps[:4]:
        common = {"repository": step.target.name, "method": step.method, "path": step.path, "actor": actor}
        events += [dict(common, event="attempt", utc="2026-12-08T02:15:14.489685+00:00", before=step.before,
                        candidate=CANDIDATE if step.kind == "update" else None),
                   dict(common, event="response", utc="2026-12-08T02:15:15.617932+00:00", request_id="CA:19",
                        status=405 if step.kind == "merge" else 422)]
        if step.kind != "deletion":
            events.append({"event": step.event, "branch": step.branch, "actor": actor,
                           "after": step.before, "reason": "cannot update this protected ref"})
    suite = {
        "id": 31, "repository_id": main.id, "actor_name": actor, "ref": "refs/heads/develop",
        "before_sha": SHA, "after_sha": "0" * 40, "result": "fail", "pushed_at": "2026-12-07T18:15:15-08:00",
    }
    unrelated = dict(suite, id=32, after_sha=CANDIDATE)
    detail = dict(suite, rule_evaluations=[{
        "enforcement": "active", "result": "fail", "rule_type": "deletion",
        "rule_source": {"type": "ruleset", "id": 27}, "details": "Cannot delete this branch",
    }])
    monkeypatch.setattr(trial.ProbeStep, "observe", lambda step, *_args, **_kwargs: step.before)
    mocked_request = Mock(side_effect=[trial.Response(200, "", [suite, unrelated]), trial.Response(200, "", detail)])
    monkeypatch.setattr(trial.Target, "request", mocked_request)
    monkeypatch.setattr(trial, "policy_snapshot", lambda target, _: policy[target.name])
    monkeypatch.setattr(trial, "lease", lambda *_: "synthetic-test-lease")
    write = Mock(return_value=trial.Response(422, "AB:CD", {"message": "Cannot delete this protected ref."}))
    monkeypatch.setattr(trial, "write", write)
    path = tmp_path / "probe.txt"
    credential = Mock(actor=actor)
    with path.open("x", encoding="utf-8") as log:
        skip = trial.reconcile_app_probe(log, events, steps, "synthetic", actor, policy, allow_rule_block=True)
        assert skip == 4
        write.assert_not_called()
        trial.probe(log, main, ref, "synthetic", credential, credential, steps, policy, actor,
                    allow_rule_block=True, skip=skip)
    write.assert_called_once()
    assert write.call_args.args[4:6] == ("DELETE", "git/refs/heads/main")
    recovered, _, after, denied = trial.read_journal(path)
    assert recovered["validation_message"] is None and recovered["rule_suite"]["id"] == 31
    assert recovered["reason"] == "Cannot delete this branch" and recovered["request_id"] == "CA:19"
    assert denied["validation_message"] == "Cannot delete this protected ref."
    assert after["status"] == 422 and after["after"] == SHA
    assert mocked_request.call_count == 2


def test_probe_continuation_checks_uncertain_state_without_replaying_write(monkeypatch, tmp_path):
    main = trial.Target(trial.MAIN, 12)
    actor = "aksharamd-factory-test[bot]"
    step = trial.ProbeStep(main, "deletion", "develop", "DELETE", "git/refs/heads/develop", SHA)
    history = [{"event": "attempt", "method": step.method, "path": step.path,
                "repository": main.name, "actor": actor, "before": SHA}]
    observe = Mock(return_value=SHA)
    monkeypatch.setattr(trial.ProbeStep, "observe", observe)
    write = Mock(side_effect=AssertionError("Must not replay uncertain deletion"))
    monkeypatch.setattr(trial, "write", write)
    with (tmp_path / "probe.txt").open("x", encoding="utf-8") as log:
        with pytest.raises(Blocked, match="State is unchanged and the response is missing"):
            trial.reconcile_app_probe(log, history, [step], "synthetic", actor, {main.name: {"ruleset_id": 27}},
                                      allow_rule_block=True)
    observe.assert_called_once()
    write.assert_not_called()


def test_probe_continuation_records_sanitized_ref_response(monkeypatch, tmp_path):
    target = trial.Target(trial.MAIN, 12)
    bearer = "synthetic-disposable-secret"
    response = trial.Response(422, "CA:19", {
        "message": "Repository rule violations found",
        "errors": [{"message": f"Cannot delete this branch. Authorization: Bearer {bearer}"}],
    })
    monkeypatch.setattr(trial.Target, "request", Mock(return_value=response))
    path = tmp_path / "probe.txt"
    with path.open("x", encoding="utf-8") as log:
        trial.write(log, target, bearer, "test-app[bot]", "DELETE", "git/refs/heads/main",
                    stage="App deletion probe", operation="deletion", branch="main", before=SHA)
    attempted, result = trial.read_journal(path)
    assert attempted["before"] == SHA and attempted["repository_id"] == 12
    assert (result["repository_id"], result["branch"], result["operation"]) == (12, "main", "deletion")
    assert (result["status"], result["request_id"]) == (422, "CA:19")
    assert "Cannot delete this branch" in result["validation_message"]
    assert bearer not in path.read_text(encoding="utf-8")


@pytest.mark.parametrize("branch", ["main", "develop"])
def test_generic_creation_denial_uses_repository_wide_rule_suites(monkeypatch, branch):
    target = trial.Target(trial.REF, 1487640115)
    actor = "test-app[bot]"
    ref = f"refs/heads/{branch}"
    step = trial.ProbeStep(target, "creation", branch, "POST", "git/refs", None,
                           {"ref": ref, "sha": CANDIDATE})
    request = {"utc": "2026-12-08T02:30:01.5+00:00"}
    response = {"utc": "2026-12-08T02:30:03.1+00:00", "status": 422, "request_id": "AB:CD",
                "validation_message": "Reference update failed"}
    suite = {
        "id": 123, "repository_id": target.id, "actor_name": actor, "ref": ref,
        "before_sha": "0" * 40, "after_sha": CANDIDATE,
        "pushed_at": "2026-12-07T18:30:02-08:00", "result": "fail",
    }
    detail = dict(suite, rule_evaluations=[{
        "rule_type": "creation", "result": "fail", "enforcement": "active",
        "rule_source": {"type": "ruleset", "id": 456},
        "details": "Cannot create ref due to creations being restricted.",
    }])
    listing = trial.Response(200, "", [suite, dict(suite, id=124, after_sha=MERGE)])
    results = [listing, trial.Response(200, "", detail)]
    if branch == "develop":
        results = [trial.Response(200, "", []), listing, trial.Response(404, "", {}), *results]
    read = Mock(side_effect=results)
    monkeypatch.setattr(trial.Target, "request", read)
    monkeypatch.setattr(trial.time, "sleep", Mock())
    reason, evidence = trial.probe_denial(step, "synthetic", actor, request, response, 456)
    assert reason == "Cannot create ref due to creations being restricted."
    assert evidence["id"] == 123 and evidence["after_sha"] == CANDIDATE
    assert all("ref=" not in call.args[1] for call in read.call_args_list)
    assert response["validation_message"] == "Reference update failed"


def test_generic_creation_denial_requires_matching_active_creation_rule(monkeypatch):
    target = trial.Target(trial.REF, 1487640115)
    actor = "test-app[bot]"
    step = trial.ProbeStep(target, "creation", "main", "POST", "git/refs", None, {"sha": CANDIDATE})
    request = {"utc": "2026-12-08T02:30:01+00:00"}
    response = {"utc": "2026-12-08T02:30:03+00:00", "status": 422, "request_id": "AB:CD",
                "validation_message": "Reference update failed"}
    suite = {
        "id": 123, "repository_id": target.id, "actor_name": actor, "ref": "refs/heads/main",
        "before_sha": "0" * 40, "after_sha": CANDIDATE, "pushed_at": "2026-12-08T02:30:02+00:00", "result": "fail",
    }
    detail = dict(suite, rule_evaluations=[{
        "rule_type": "update", "result": "fail", "enforcement": "active",
        "rule_source": {"type": "ruleset", "id": 456},
    }])
    monkeypatch.setattr(trial.Target, "request", Mock(side_effect=[
        trial.Response(200, "", [suite]), trial.Response(200, "", detail),
    ]))
    with pytest.raises(Blocked, match="Inconclusive creation"):
        trial.probe_denial(step, "synthetic", actor, request, response, 456)


@pytest.mark.parametrize("scoped_lease, has_attempt, resumable", [
    (False, False, True),
    (True, False, True),
    (True, True, False),
])
def test_probe_resume_accepts_incomplete_leases_only_before_first_write(tmp_path, scoped_lease, has_attempt, resumable):
    path = tmp_path / "probe.txt"
    pins = {trial.MAIN: 11, trial.REF: 12}
    identity = {"app_id": 21, "installation_id": 22}
    actor = "test-app[bot]"
    with path.open("x", encoding="utf-8") as log:
        trial.record(log, "pinned-fixtures", phase="probe", repositories=pins, maintainer="K2alyan")
        if scoped_lease:
            trial.record(log, "verified-lease", actor=actor, repository=trial.MAIN, repository_id=11,
                         grants=trial.APP_PERMISSIONS, **identity)
        if has_attempt:
            trial.record(log, "attempt", actor=actor, repository=trial.MAIN, method="PUT", path="pulls/1/merge")
    if resumable:
        events, original = trial.read_probe_resume(path, pins, "K2alyan", actor, identity)
        assert events[0]["phase"] == "probe" and original == path.read_bytes()
    else:
        with pytest.raises(Blocked, match="expected App leases"):
            trial.read_probe_resume(path, pins, "K2alyan", actor, identity)
