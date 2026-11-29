
from forge.analysis import _normalise, heuristic_analysis


def test_internal_coordination_cannot_become_opportunity():
    result = _normalise(
        {
            "classification": "internal_project_coordination",
            "is_product_opportunity_candidate": True,
            "problem_statement": "Teams need a better coordination hub.",
            "opportunity_title": "Coordination hub",
        },
        "Team coordination hub",
    )

    assert result["classification"] == "internal_project_coordination"
    assert result["is_product_opportunity_candidate"] is False
    assert result["is_actionable"] is False
    assert result["problem_statement"] == ""
    assert result["rejection_reason"] is not None


def test_general_news_cannot_become_opportunity():
    result = _normalise(
        {
            "classification": "general_technology_news",
            "is_product_opportunity_candidate": True,
            "problem_statement": "A general article about AI.",
        },
        "The future of AI",
    )

    assert result["is_product_opportunity_candidate"] is False


def test_concrete_complaint_can_be_qualified():
    result = _normalise(
        {
            "classification": "actionable_complaint",
            "is_product_opportunity_candidate": True,
            "problem_statement": (
                "Developers cannot reliably inspect large JSON files."
            ),
            "opportunity_title": "Large JSON inspection tool",
            "affected_user": "Developers",
            "target_user": "Software developers",
            "category": "Developer Tools",
            "severity": 4,
            "pain_level": "high",
            "evidence_strength": "medium",
        },
        "Large JSON files are difficult to inspect",
    )

    assert result["is_product_opportunity_candidate"] is True
    assert result["is_actionable"] is True
    assert result["severity"] == 4
    assert result["qualification_version"] == 1


def test_empty_problem_statement_is_not_qualified():
    result = _normalise(
        {
            "classification": "feature_request",
            "is_product_opportunity_candidate": True,
            "problem_statement": "",
        },
        "Feature request",
    )

    assert result["is_product_opportunity_candidate"] is False


def test_heuristic_rejects_coordination_threads():
    result = heuristic_analysis(
        "FRIDAY Universe coordination hub — continued from #1483",
        "This is a coordination thread for ongoing agent work.",
    )

    assert result["classification"] == "internal_project_coordination"
    assert result["is_product_opportunity_candidate"] is False
