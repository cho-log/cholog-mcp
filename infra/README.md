# infra

서버를 AWS Lambda에 올리는 Terraform 코드. 다른 계정으로 옮길 때도 이 순서를 그대로 따른다.

```mermaid
flowchart LR
    client["AI 앱 (claude.ai 등)"] -->|HTTPS POST /mcp| url[Function URL]
    url --> fn["Lambda cholog-mcp<br/>Web Adapter → uvicorn → 도구 → cholog.db"]
    ecr[ECR cholog-mcp] -->|이미지| fn
    fn --> logs[CloudWatch 로그 14일]
    alarm["알람: 5분간 호출 > 300"] --> sns[SNS]
    sns --> mail[메일]
    sns --> kill["차단용 Lambda"] -->|동시 실행 = 0| fn
```

| 파일 | 내용 |
|---|---|
| `main.tf` | ECR, Lambda(arm64, 512MB, 30초), Function URL(인증 없음), 로그 그룹 |
| `kill_switch.tf` | 차단 스위치. 호출이 급증하면 서버 함수의 동시 실행 수를 0으로 바꿔 모든 요청을 막는다 |
| `variables.tf` | 이미지 태그, 허용 Host, 알림 메일, 차단 기준 |
| `terraform.tfvars.example` | 개인 값 예시. `terraform.tfvars`로 복사해 쓴다 (git에 올리지 않는다) |

팀 계정 서비스의 상태는 S3의 `cholog-mcp/service.tfstate`에 둔다. 버킷과 GitHub Actions 배포 역할은 [팀 계정 배포 기반](bootstrap/README.md)에서 관리한다.
개인 계정의 기존 로컬 state(`terraform.tfstate`)와 변수 파일은 개인 계정 정리에 사용한다.

## 준비

- Terraform 1.16 이상, AWS CLI v2, Docker
- 팀 계정에 로그인할 SSO 프로필과 [팀 계정 배포 기반](bootstrap/README.md)이 필요하다.
- 개인 계정의 로컬 상태와 설정이 있는 폴더에서 팀 계정 초기화를 하지 않도록 새 작업 디렉터리에서 실행한다.

```bash
aws sso login --profile cholog-team
export AWS_PROFILE=cholog-team
aws sts get-caller-identity --query Account --output text
cp terraform.tfvars.example terraform.tfvars   # account_id, image_tag 값을 채운다
terraform init \
  -backend-config="bucket=<팀 상태 버킷>" \
  -backend-config="key=cholog-mcp/service.tfstate" \
  -backend-config="region=ap-northeast-2"
```

## 처음 배포

Lambda는 만들 때 ECR에 이미지가 있어야 하고, 서버가 받을 Host(Function URL 도메인)는 URL을 만든 뒤에야 정해진다. 그래서 처음 한 번은 나눠서 apply한다.

```bash
# 1. ECR만 만든다
terraform apply -target=aws_ecr_repository.server -target=aws_ecr_lifecycle_policy.server

# 2. 이미지를 올린다 (저장소 루트에서, 데이터 data/cholog.db가 있어야 빌드된다)
REPO=$(terraform -chdir=infra output -raw ecr_repository_url)
TAG="$(git rev-parse --short HEAD)-$(date -u +%Y%m%dT%H%M%SZ)"
aws ecr get-login-password | docker login --username AWS --password-stdin ${REPO%%/*}
docker build --platform linux/arm64 -t $REPO:$TAG .
docker push $REPO:$TAG

# 3. 나머지를 만든다 (terraform.tfvars의 image_tag = 위의 TAG)
terraform apply

# 4. Host를 넣는다
terraform output -raw function_url_host     # 이 값을 terraform.tfvars의 allowed_hosts에 넣는다
terraform apply
```

3번 직후에 요청하면 `421 Invalid Host header`가 정상이다. Web Adapter가 원래 Host 헤더를 그대로 넘기기 때문이다.

`alert_email`을 지정했다면 AWS가 SNS 구독 확인 메일을 보낸다. 링크를 눌러야 이메일로 차단 알림을 받는다.

## 자동 배포

`main` 머지나 `main`에서의 수동 실행으로 [배포 워크플로](../.github/workflows/deploy.yml)를 시작한다. 첫 작업이 테스트와 데이터 점검을 끝내면, 배포 작업은 그 DB로 arm64 이미지를 만들고 OIDC로 팀 계정에 접속한다. 기존 Lambda의 이미지 주소만 바꿀 계획인지 확인한 뒤 ECR에 올리고 적용한다. Lambda의 이미지 식별값과 MCP 응답의 집계·수집 시각이 맞아야 성공이다.

분류는 `tag`가 맡는다. 같은 커밋에서 데이터를 다시 수집해 배포할 수 있도록 이미지 태그에 커밋 해시, 워크플로 실행 ID, 재실행 번호를 넣는다. 수동 실행 시 `main`을 선택한다. GitHub 저장소에 둘 값은 [팀 계정 배포 기반](bootstrap/README.md)에 있다.

## 수동 배포와 되돌리기

```bash
docker build --platform linux/arm64 -t $REPO:$TAG . && docker push $REPO:$TAG
terraform apply -var image_tag=$TAG       # 또는 terraform.tfvars의 image_tag를 바꾼다
```

ECR은 태그 덮어쓰기를 막아 두었다. 수동 빌드 태그에는 커밋 해시와 빌드 시각을 쓴다.

배포 이후 확인이 실패하면 워크플로 요약의 **배포 전 이미지 태그**가 ECR에 있는지 확인한다. 진행 중인 배포가 끝난 상태에서 팀 계정의 서비스 상태와 현재 인프라 설정을 사용해, `image_tag`만 이전 태그로 되돌린 계획을 확인하고 적용한다. 새 이미지를 빌드할 필요는 없다. 그 뒤 서버에서 MCP 조회가 되는지 확인한다.

## 확인

```bash
URL=$(terraform output -raw function_url)mcp
curl -s $URL -H 'Accept: application/json, text/event-stream' -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
aws logs tail /aws/lambda/cholog-mcp --since 10m          # 실시간은 --follow
```

## 차단 스위치

막혔는지 확인하고 다시 연다.

```bash
aws lambda get-function-concurrency --function-name cholog-mcp   # 0이면 막힌 상태
aws lambda delete-function-concurrency --function-name cholog-mcp
```

공격 없이 시험하려면 알람 상태를 바꾼다. 몇 초 안에 막히고(요청이 429), 메일이 한 통 온다. 끝나면 위 명령으로 다시 열고 알람을 OK로 돌린다.

```bash
aws cloudwatch set-alarm-state --alarm-name cholog-mcp-invocations-spike --state-value ALARM --state-reason "시험"
aws cloudwatch set-alarm-state --alarm-name cholog-mcp-invocations-spike --state-value OK --state-reason "시험 끝"
```

Terraform은 동시 실행 수를 관리하지 않는다(`ignore_changes`). apply가 차단을 몰래 풀지 않게 하기 위해서다. 차단 중에도 `terraform plan`은 "No changes"다.

## 알아둘 것

- **Function URL 권한은 선언하지 않는다.** 인증 없는 URL에 필요한 권한 두 개(`lambda:InvokeFunctionUrl`, URL로 온 `lambda:InvokeFunction`)는 AWS provider가 URL을 만들 때 자동으로 넣는다. 따로 선언하면 같은 ID로 충돌(409)한다. destroy해도 지워지지 않는다.
- **함수별 동시 실행 제한은 걸지 않았다.** 계정 동시 실행 한도가 10이면 함수에 떼어줄 수 없다(계정에 10은 남겨야 한다). 0으로 막는 것은 공용 몫을 가져가지 않아서 한도 10에서도 된다.
- **로그 그룹은 함수보다 먼저 만든다.** Lambda가 자동으로 만들면 보관 기간이 "영구"가 된다.
- **Function URL은 다시 만들면 바뀐다.** 다른 계정으로 옮기면 URL이 바뀌므로, 사용자에게 준 주소를 다시 안내해야 한다.
- Function URL은 공개 저장소에 적지 않는다. 인증이 없어서 아는 사람은 누구나 부를 수 있다.

## 다른 계정으로 옮기기

1. 새 계정에서 별도 상태를 준비하고 위 "처음 배포"를 진행한다.
2. 새 URL을 AI 앱에 다시 등록한다.
3. 전환 확인 뒤 옛 계정의 배포 당시 설정과 상태를 사용해 삭제 계획을 확인한다. 이 서비스의 ECR은 삭제할 때 남은 이미지도 함께 지운다(`force_delete`).
