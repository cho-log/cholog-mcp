variable "account_id" {
  description = "초록 AWS 계정 ID"
  type        = string
}

variable "region" {
  type    = string
  default = "ap-northeast-2"
}

variable "github_owner_id" {
  description = "GitHub 조직 cho-log의 고유 ID"
  type        = string
}

variable "github_repository_id" {
  description = "GitHub 저장소 cho-log/cholog-mcp의 고유 ID"
  type        = string
}
