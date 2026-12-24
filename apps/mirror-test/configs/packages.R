#!/usr/bin/env Rscript
# 1. Use the mirror's CRAN repository and a fresh package library.
# 2. For Bioconductor, resolve the mirrored release and bootstrap BiocManager.
# 3. Install the selected package and its dependencies from the mirror.
# 4. Load the installed package and check its version against the index.

mirror <- match.arg(commandArgs(trailingOnly = TRUE), c("cran", "bioconductor"))
host <- Sys.getenv("MIRROR_HOST", "mirrors.zju.edu.cn")
base <- paste0("http://", host)
cran <- paste0(base, "/cran")
lib <- file.path(tempdir(), "library")

message("[1] Configure CRAN at ", cran)
dir.create(lib)
.libPaths(c(lib, .libPaths()))
options(repos = c(CRAN = cran), timeout = 120)

if (mirror == "bioconductor") {
    message("[2] Resolve the Bioconductor release and install BiocManager from CRAN")
    bioc <- paste0(base, "/bioconductor")
    release <- available.packages(repos = paste0(bioc, "/packages/release/bioc"))
    version <- package_version(release["BiocVersion", "Version"])
    Sys.setenv(R_BIOC_VERSION = paste(version$major, version$minor, sep = "."))
    options(BioC_mirror = bioc)
    install.packages("BiocManager", lib = lib)
    stopifnot(requireNamespace("BiocManager", lib.loc = lib, quietly = TRUE))
    repos <- BiocManager::repositories()
    stopifnot(all(startsWith(repos, paste0(base, "/"))))
    repo <- repos[["BioCsoft"]]
    package <- "BiocGenerics"
} else {
    message("[2] Select the CRAN package")
    repo <- cran
    package <- "attempt"
}

message("[3] Install ", package, " from ", repo)
expected <- available.packages(repos = repo)[package, "Version"]
if (mirror == "bioconductor") {
    BiocManager::install(package, lib = lib, ask = FALSE, update = FALSE)
} else {
    install.packages(package, lib = lib)
}

message("[4] Load ", package, " and verify version ", expected)
suppressPackageStartupMessages(library(package, lib.loc = lib, character.only = TRUE))
stopifnot(as.character(packageVersion(package, lib.loc = lib)) == expected)
message("==== E2E PASS (", mirror, ", ", package, " ", expected, ", ", host, ") ====")
