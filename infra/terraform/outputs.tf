output "vpc_id" {
  value       = aws_vpc.this.id
  description = "ID of the VPC"
}

output "private_subnet_ids" {
  value       = aws_subnet.private[*].id
  description = "IDs of private subnets"
}

output "public_subnet_ids" {
  value       = aws_subnet.public[*].id
  description = "IDs of public subnets"
}

output "eks_cluster_name" {
  value       = aws_eks_cluster.this.name
  description = "Name of the EKS cluster"
}

output "eks_cluster_endpoint" {
  value       = aws_eks_cluster.this.endpoint
  description = "Endpoint of the EKS cluster"
}

output "eks_cluster_ca_certificate" {
  value       = aws_eks_cluster.this.certificate_authority[0].data
  description = "Base64-encoded CA certificate of the EKS cluster"
  sensitive   = true
}

output "eks_oidc_issuer_url" {
  value       = local.eks_oidc_issuer
  description = "OIDC issuer URL for IRSA"
}

output "irsa_sre_agent_role_arn" {
  value       = aws_iam_role.irsa_sre_agent.arn
  description = "ARN of the IRSA role for the SRE agent service account"
}

output "rds_endpoint" {
  value       = aws_db_instance.this.endpoint
  description = "Endpoint of the RDS PostgreSQL instance"
}

output "rds_port" {
  value       = aws_db_instance.this.port
  description = "Port of the RDS PostgreSQL instance"
}
