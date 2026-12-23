"""배포 계획에 Lambda 이미지 교체 외의 변경이 섞이면 막는다."""

import pytest

from scripts.verify_deploy import check_plan


IMAGE = "team-ecr/cholog-mcp:new"


@pytest.fixture
def plan():
    return {"resource_changes": [{
        "address": "aws_lambda_function.server",
        "mode": "managed",
        "change": {
            "actions": ["update"],
            "before": {"image_uri": "team-ecr/cholog-mcp:old", "memory_size": 512},
            "after": {"image_uri": IMAGE, "memory_size": 512},
            "after_unknown": {"last_modified": True},
        },
    }]}


def test_기존_서버의_이미지만_바꾸는_계획은_통과한다(plan):
    check_plan(plan, IMAGE)


def test_다른_자원을_변경하는_계획을_막는다(plan):
    plan["resource_changes"].append({
        "address": "aws_cloudwatch_metric_alarm.invocations",
        "mode": "managed",
        "change": {"actions": ["delete"]},
    })
    with pytest.raises(ValueError, match="하나만"):
        check_plan(plan, IMAGE)


@pytest.mark.parametrize("change", [
    {"actions": ["delete", "create"]},
    {"after": {"image_uri": IMAGE, "memory_size": 1024}},
    {"after": {"image_uri": "team-ecr/cholog-mcp:wrong", "memory_size": 512}},
    {"after_unknown": {"environment": [{"variables": {"CHOLOG_ALLOWED_HOSTS": True}}]}},
])
def test_서버_교체나_설정_변경이나_다른_이미지를_막는다(plan, change):
    plan["resource_changes"][0]["change"].update(change)
    with pytest.raises(ValueError):
        check_plan(plan, IMAGE)
