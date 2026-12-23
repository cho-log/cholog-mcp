terraform {
  required_version = ">= 1.16.0"

  backend "s3" {
    use_lockfile = true
  }

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "6.69.1"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "2.8.1"
    }
  }
}

# 로컬은 AWS_PROFILE, GitHub Actions는 OIDC로 AWS에 연결한다.
provider "aws" {
  region              = var.region
  allowed_account_ids = [var.account_id]

  default_tags {
    tags = {
      project    = var.name
      managed-by = "terraform"
    }
  }
}
