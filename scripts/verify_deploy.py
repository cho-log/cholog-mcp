"""배포 전 Terraform 계획과 배포 후 MCP 응답을 점검한다."""

import argparse
import json
import os
import sqlite3
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


def has_unknown(value: object) -> bool:
    if isinstance(value, dict):
        return any(has_unknown(item) for item in value.values())
    if isinstance(value, list):
        return any(has_unknown(item) for item in value)
    return value is True


def check_plan(plan: dict, image: str) -> None:
    changes = [
        item for item in plan.get("resource_changes", [])
        if item["mode"] == "managed" and item["change"]["actions"] != ["no-op"]
    ]
    if len(changes) != 1 or changes[0]["address"] != "aws_lambda_function.server":
        raise ValueError("서버 Lambda 하나만 바꾸는 계획이어야 한다")
    change = changes[0]["change"]
    if change["actions"] != ["update"]:
        raise ValueError("서버 Lambda를 제자리에서 갱신하는 계획이어야 한다")
    before, after = change["before"], change["after"]
    if after["image_uri"] != image or before["image_uri"] == image:
        raise ValueError("서버를 유지한 채 이번 이미지 주소로 바꾸는 계획이어야 한다")

    # Lambda가 이미지를 갱신한 시각은 AWS가 채운다.
    unknown = change.get("after_unknown", {})
    fields = (before.keys() | after.keys() | unknown.keys()) - {"image_uri", "last_modified"}
    if any(before.get(key) != after.get(key) or has_unknown(unknown.get(key)) for key in fields):
        raise ValueError("이미지 외에 Lambda 설정을 바꾸는 계획은 적용할 수 없다")


def call(endpoint: str, method: str, params: dict | None = None) -> dict:
    body = {"jsonrpc": "2.0", "id": 1, "method": method}
    if params is not None:
        body["params"] = params
    request = Request(
        endpoint, data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream"},
    )
    for attempt in range(4):
        try:
            with urlopen(request, timeout=35) as response:
                reply = json.load(response)
            if "error" in reply:
                raise ValueError(f"{method} 요청이 MCP 오류 {reply['error']['code']}를 돌려줬다")
            return reply["result"]
        except HTTPError as error:
            if error.code not in {429, 500, 502, 503, 504} or attempt == 3:
                raise ValueError(f"{method} 요청이 HTTP {error.code}로 실패했다") from None
        except (URLError, TimeoutError, ConnectionError):
            if attempt == 3:
                raise ValueError(f"{method} 요청에서 서버 응답을 받지 못했다") from None
        time.sleep(2)


def check_http(endpoint: str, db: Path) -> None:
    tools = {tool["name"] for tool in call(endpoint, "tools/list")["tools"]}
    if "get_repeated_feedback" not in tools:
        raise ValueError("도구 목록에 get_repeated_feedback이 없다")
    print("도구 목록 확인 완료")

    with sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True) as connection:
        missions = connection.execute("""
            SELECT m.id, m.synced_at,
                   (SELECT COUNT(*) FROM pull_requests p WHERE p.mission_id = m.id),
                   (SELECT COUNT(*) FROM comments c WHERE c.mission_id = m.id AND c.is_pr_author = 0)
            FROM missions m ORDER BY m.id
        """).fetchall()
    if not missions:
        raise ValueError("배포한 DB에 미션이 없다")
    for mission, synced_at, pr_count, comment_count in missions:
        result = call(endpoint, "tools/call", {
            "name": "get_repeated_feedback",
            "arguments": {"mission": mission, "max_topics": 1, "examples_per_topic": 1},
        })
        if result.get("isError"):
            raise ValueError(f"{mission}: 도구가 오류를 돌려줬다")
        payload = result.get("structuredContent") or json.loads(result["content"][0]["text"])
        scope = payload["scope"]
        expected = (mission, synced_at, pr_count, comment_count)
        actual = tuple(scope[key] for key in ("mission", "data_as_of", "pr_count", "reviewer_comment_count"))
        if actual != expected:
            raise ValueError(f"{mission}: 응답의 집계나 수집 시각이 배포한 DB와 다르다")
        if any(urlsplit(example["url"]).hostname != "github.com"
               for topic in payload["topics"] for example in topic["examples"]):
            raise ValueError(f"{mission}: 대표 리뷰에 GitHub 링크가 없다")
        print(f"{mission}: PR {pr_count}개, 리뷰어 코멘트 {comment_count}개, 기준 {synced_at}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest="command", required=True)
    subcommands.add_parser("plan").add_argument("image")
    subcommands.add_parser("http").add_argument("db", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "plan":
            check_plan(json.load(sys.stdin), args.image)
            print("기존 Lambda의 이미지 주소만 바꾸는 계획이다")
        else:
            check_http(os.environ["CHOLOG_MCP_URL"], args.db)
    except (ValueError, KeyError, IndexError, sqlite3.Error) as error:
        print(f"배포 점검 실패: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
