variable "aws_region" {
  description = "AWS region for the EKS cluster and RDS instance"
  type        = string
  default     = "us-east-1"
}

variable "environment" {
  description = "Environment name used for tagging and resource naming"
  type        = string
  default     = "dev"
}

variable "vpc_cidr" {
  description = "CIDR block for the VPC"
  type        = string
  default     = "10.0.0.0/16"
}

variable "private_subnet_cidrs" {
  description = "CIDR blocks for private subnets"
  type        = list(string)
  default     = [
    "10.0.1.0/24",
    "10.0.2.0/24",
  ]
}

variable "public_subnet_cidrs" {
  description = "CIDR blocks for public subnets (NAT gateway attachment)"
  type        = list(string)
  default     = [
    "10.0.101.0/24",
    "10.0.102.0/24",
  ]
}

variable "eks_cluster_name" {
  description = "Name of the EKS cluster"
  type        = string
  default     = "ai-sre-control-plane"
}

variable "eks_cluster_version" {
  description = "Kubernetes version for the EKS cluster"
  type        = string
  default     = "1.29"
}

variable "eks_node_instance_type" {
  description = "EC2 instance type for EKS managed node group"
  type        = string
  default     = "t3.medium"
}

variable "eks_node_capacity_min" {
  description = "Minimum number of EKS nodes"
  type        = number
  default     = 1
}

variable "eks_node_capacity_max" {
  description = "Maximum number of EKS nodes"
  type        = number
  default     = 3
}

variable "eks_node_capacity_desired" {
  description = "Desired number of EKS nodes"
  type        = number
  default     = 1
}

variable "rds_instance_class" {
  description = "RDS instance class"
  type        = string
  default     = "db.t3.micro"
}

variable "rds_allocated_storage" {
  description = "RDS allocated storage in GB"
  type        = number
  default     = 20
}

variable "rds_db_name" {
  description = "Name of the PostgreSQL database"
  type        = string
  default     = "sre_control_plane"
}

variable "rds_username" {
  description = "Master username for RDS"
  type        = string
  default     = "sre_app"
}

variable "rds_password" {
  description = "Master password for RDS (set via tfvars or secrets manager)"
  type        = string
  sensitive   = true
}

variable "enable_nat_gateway" {
  description = "Whether to provision a NAT gateway for private subnet egress"
  type        = bool
  default     = true
}
