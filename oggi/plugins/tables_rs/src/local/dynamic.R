if (!requireNamespace("dynamicTreeCut",quietly=TRUE)) stop("Install dynamicTreeCut in the selected Rscript library")
args <- as.integer(commandArgs(TRUE))
h <- read.delim("merges.tsv")
n <- nrow(h)+1L
m <- as.matrix(h[c("left","right")])
# Rust leaves are 1..n, internal nodes are n+1..2n-1.
m <- ifelse(m<=n,-m,m-n)
storage.mode(m) <- "integer"
leaves <- vector("list",2L*n-1L)
for(i in seq_len(n)) leaves[[i]] <- i
for(i in seq_len(n-1L)) leaves[[n+i]] <- c(leaves[[h$left[i]]],leaves[[h$right[i]]])
tree <- structure(list(merge=m,height=h$height,order=leaves[[2L*n-1L]],
    labels=as.character(seq_len(n)),method="average",call=quote(hclust(d,method="average")),dist.method="1-TOM"),class="hclust")
distance <- matrix(readBin("dist.bin","double",n*n,endian="little"),n,n)
stopifnot(all(is.finite(distance)),all(sort(tree$order)==seq_len(n)))
membership <- dynamicTreeCut::cutreeDynamic(tree,method="hybrid",distM=distance,
    minClusterSize=args[1],deepSplit=args[2],verbose=0)
stopifnot(length(membership)==n,all(is.finite(membership)),all(membership>=0))
writeLines(as.character(membership),"labels.txt")
writeLines(c(as.character(getRversion()),as.character(packageVersion("dynamicTreeCut"))),"versions.txt")
