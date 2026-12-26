# Only internally generated names enter the statistical model.
args <- commandArgs(TRUE)
engines <- if (args[1] == "both") c("DESeq2", "edgeR") else args[1]
for (pkg in engines) if (!requireNamespace(pkg, quietly=TRUE)) stop("Missing R package: ", pkg)
tab <- function(x,file) write.table(x,file,sep="\t",row.names=FALSE,quote=FALSE)
dat <- read.delim("matrix.tsv",row.names=1,check.names=FALSE)
x <- as.matrix(dat)
storage.mode(x) <- "integer"
d <- read.delim("groups.tsv",row.names=1)
stopifnot(identical(colnames(x),rownames(d)))
d$condition <- factor(d$condition,levels=seq_len(max(d$condition)))
groups <- levels(d$condition)[-1]
if ("DESeq2" %in% engines) {
  fit <- DESeq2::DESeq(DESeq2::DESeqDataSetFromMatrix(x,d,~condition),quiet=TRUE)
  tab(data.frame(sample=colnames(x),size_factor=DESeq2::sizeFactors(fit)),"DESeq2-factors.tsv")
  for (g in groups) {
    res <- as.data.frame(DESeq2::results(fit,contrast=c("condition",g,"1")))
    tab(data.frame(key=rownames(res),res),paste0("DESeq2-",g,".tsv"))
  }
}
if ("edgeR" %in% engines) {
  design <- model.matrix(~condition,d)
  y <- edgeR::calcNormFactors(edgeR::DGEList(counts=x))
  y <- edgeR::estimateDisp(y,design)
  fit <- edgeR::glmQLFit(y,design)
  tab(data.frame(sample=colnames(x),library_size=y$samples$lib.size,norm_factor=y$samples$norm.factors),"edgeR-factors.tsv")
  for (g in groups) {
    test <- edgeR::glmQLFTest(fit,coef=as.integer(g))
    res <- edgeR::topTags(test,n=Inf,sort.by="none")$table
    tab(data.frame(key=rownames(res),res),paste0("edgeR-",g,".tsv"))
  }
}
tab(data.frame(component=c("R",engines),version=c(as.character(getRversion()),vapply(engines,function(k)as.character(packageVersion(k)),character(1)))),"versions.tsv")
