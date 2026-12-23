data "aws_partition" "current" {}

locals {
  arn              = "arn:${data.aws_partition.current.partition}"
  regional_account = "${var.region}:${var.account_id}"
  server_arn       = "${local.arn}:lambda:${local.regional_account}:function:cholog-mcp"
  repository_arn   = "${local.arn}:ecr:${local.regional_account}:repository/cholog-mcp"
  app_state_arn    = "${aws_s3_bucket.state.arn}/${local.app_state_key}"
  github_issuer    = "token.actions.githubusercontent.com"
  github_subject   = "repo:cho-log@${var.github_owner_id}/cholog-mcp@${var.github_repository_id}:ref:refs/heads/main"
}

resource "aws_iam_openid_connect_provider" "github" {
  url            = "https://${local.github_issuer}"
  client_id_list = ["sts.amazonaws.com"]
}

resource "aws_iam_role" "deploy" {
  name = "cholog-mcp-github-deploy"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Federated = aws_iam_openid_connect_provider.github.arn }
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = {
        StringEquals = {
          "${local.github_issuer}:aud" = "sts.amazonaws.com"
          "${local.github_issuer}:sub" = local.github_subject
        }
      }
    }]
  })
}

resource "aws_iam_role_policy" "deploy" {
  name = "cholog-mcp-deploy"
  role = aws_iam_role.deploy.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "ListApplicationState"
        Effect   = "Allow"
        Action   = "s3:ListBucket"
        Resource = aws_s3_bucket.state.arn
        Condition = {
          StringLike = { "s3:prefix" = [local.app_state_key, "${local.app_state_key}.tflock", "env:/*"] }
        }
      },
      {
        Sid      = "ReadWriteApplicationState"
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject"]
        Resource = local.app_state_arn
      },
      {
        Sid      = "LockApplicationState"
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
        Resource = "${local.app_state_arn}.tflock"
      },
      {
        Sid      = "SignInToEcr"
        Effect   = "Allow"
        Action   = "ecr:GetAuthorizationToken"
        Resource = "*"
      },
      {
        Sid    = "PublishApplicationImage"
        Effect = "Allow"
        Action = [
          "ecr:BatchCheckLayerAvailability", "ecr:BatchGetImage", "ecr:CompleteLayerUpload",
          "ecr:DescribeImages", "ecr:DescribeRepositories", "ecr:GetDownloadUrlForLayer",
          "ecr:GetLifecyclePolicy", "ecr:InitiateLayerUpload", "ecr:ListTagsForResource",
          "ecr:PutImage", "ecr:UploadLayerPart",
        ]
        Resource = local.repository_arn
      },
      {
        Sid      = "DeployApplicationCode"
        Effect   = "Allow"
        Action   = "lambda:UpdateFunctionCode"
        Resource = local.server_arn
      },
      {
        Sid    = "ReadApplicationFunctions"
        Effect = "Allow"
        Action = [
          "lambda:GetFunction", "lambda:GetFunctionCodeSigningConfig", "lambda:GetFunctionConcurrency",
          "lambda:GetFunctionConfiguration", "lambda:GetFunctionUrlConfig", "lambda:GetPolicy",
          "lambda:ListTags", "lambda:ListVersionsByFunction",
        ]
        Resource = [local.server_arn, "${local.server_arn}-kill-switch"]
      },
      {
        Sid    = "ReadExecutionRoles"
        Effect = "Allow"
        Action = [
          "iam:GetRole", "iam:GetRolePolicy", "iam:ListAttachedRolePolicies",
          "iam:ListInstanceProfilesForRole", "iam:ListRolePolicies",
        ]
        Resource = [
          "${local.arn}:iam::${var.account_id}:role/cholog-mcp",
          "${local.arn}:iam::${var.account_id}:role/cholog-mcp-kill-switch",
        ]
      },
      {
        Sid      = "ReadApplicationLogGroups"
        Effect   = "Allow"
        Action   = "logs:DescribeLogGroups"
        Resource = "*"
        Condition = {
          StringEquals = { "aws:RequestedRegion" = var.region }
        }
      },
      {
        Sid    = "ReadApplicationLogGroupTags"
        Effect = "Allow"
        Action = "logs:ListTagsForResource"
        Resource = [
          "${local.arn}:logs:${local.regional_account}:log-group:/aws/lambda/cholog-mcp",
          "${local.arn}:logs:${local.regional_account}:log-group:/aws/lambda/cholog-mcp-kill-switch",
        ]
      },
      {
        Sid      = "ReadApplicationAlarm"
        Effect   = "Allow"
        Action   = ["cloudwatch:DescribeAlarms", "cloudwatch:ListTagsForResource"]
        Resource = "${local.arn}:cloudwatch:${local.regional_account}:alarm:cholog-mcp-invocations-spike"
      },
      {
        Sid      = "ReadApplicationTopic"
        Effect   = "Allow"
        Action   = ["sns:GetSubscriptionAttributes", "sns:GetTopicAttributes", "sns:ListSubscriptionsByTopic", "sns:ListTagsForResource"]
        Resource = "${local.arn}:sns:${local.regional_account}:cholog-mcp-alerts"
      },
    ]
  })
}
