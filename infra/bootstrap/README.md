# 팀 계정 배포 기반

초록 AWS 계정의 Terraform 상태 저장소와 GitHub Actions 배포 역할을 관리하는 절차다. ECR과 Lambda 코드는 [상위 infra 폴더](../)에 있다.

| 상태 파일 | 관리 범위 | 접근 주체 |
| --- | --- | --- |
| `cholog-mcp/bootstrap.tfstate` | S3 버킷, GitHub OIDC 공급자, 배포 역할 | 팀 AWS 관리자 |
| `cholog-mcp/service.tfstate` | ECR, Lambda, Function URL, 알림 | 팀 AWS 관리자와 배포 역할 |

상태 버킷 이름은 `cholog-mcp-tfstate-<팀 계정 ID>`다. 공개 접근을 차단하고 S3 기본 암호화, 객체 버전 관리, Terraform 잠금 파일을 사용한다. 개인 AWS 계정의 상태는 기존 자원 정리에 필요하므로 별도로 보관한다.

## 이미 만든 배포 기반 관리

[`terraform.tfvars.example`](terraform.tfvars.example)을 같은 폴더의 `terraform.tfvars`로 복사해 값을 채운다. 팀 SSO 프로필로 로그인한 후, 저장소 루트에서 실행한다. GitHub 조직과 저장소 ID는 `gh api repos/cho-log/cholog-mcp --jq '{owner_id: .owner.id, repository_id: .id}'`로 확인한다.

```bash
export AWS_PROFILE=cholog-team
aws sts get-caller-identity --query Account --output text
terraform -chdir=infra/bootstrap init \
  -backend-config="bucket=<상태 버킷 이름>" \
  -backend-config="key=cholog-mcp/bootstrap.tfstate" \
  -backend-config="region=ap-northeast-2"
terraform -chdir=infra/bootstrap plan
```

계정에서 처음 만드는 경우에만 `local_backend_override.tf`에 `terraform { backend "local" {} }`를 두고 `init`, `plan`, `apply` 순서로 진행한다. 버킷이 생기면 override 파일을 제거하고 위 `init` 명령에 `-migrate-state`를 추가해 S3로 옮긴다. 이미 S3에 상태가 있으면 S3에 바로 연결한다.

## GitHub Actions 설정

| 저장소 변수 | 용도 |
| --- | --- |
| `CHOLOG_AWS_ACCOUNT_ID` | 배포 작업에서 대상 AWS 계정 확인 |
| `CHOLOG_AWS_REGION` | AWS 리전 |
| `CHOLOG_DEPLOY_ROLE_ARN` | OIDC로 맡을 IAM 역할 |
| `CHOLOG_TF_STATE_BUCKET` | Terraform 상태 버킷 |
| `CHOLOG_TF_STATE_KEY` | 서비스 상태 파일의 S3 키 |

배포 역할은 AWS STS에 발급된 `cho-log/cholog-mcp`의 `main` 토큰만 받는다. 신뢰 정책의 subject에 조직·저장소 고유 ID도 넣는다. 배포 작업에는 `id-token: write`가 필요하다.

이 역할은 서비스 상태·잠금 관리, ECR 이미지 업로드, 기존 서버 Lambda의 코드 갱신을 한다. 최초 자원 생성, 인프라 구성 변경, 배포 역할 관리에는 팀 AWS 관리자 프로필을 사용한다.
