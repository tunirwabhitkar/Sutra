locals {
  common_tags = {
    project     = "ai-sre-control-plane"
    environment = var.environment
  }

  vpc_id = aws_vpc.this.id

  private_subnet_ids = aws_subnet.private[*].id
  public_subnet_ids  = aws_subnet.public[*].id

  eks_oidc_issuer = replace(aws_eks_cluster.this.identity[0].oidc[0].issuer, "https://", "")
}
