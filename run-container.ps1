param(
    [string]$Branch = "main",
    [string]$RepositoryUrl = "",
    [int]$HostPort = 8765,
    [string]$ContainerName = "semantic-diagrams",
    [string]$ImageName = "semantic-diagrams",
    [string]$OpenAIApiKey = $env:OPENAI_API_KEY,
    [string]$OpenAIModel = $env:OPENAI_MODEL,
    [switch]$NoCache
)

$ErrorActionPreference = "Stop"

function Test-Command {
    param([string]$Name)
    $null -ne (Get-Command $Name -ErrorAction SilentlyContinue)
}

function Convert-ToSafeName {
    param([string]$Value)
    $safe = ($Value -replace '[^a-zA-Z0-9_.-]', '-').Trim('-')
    if ([string]::IsNullOrWhiteSpace($safe)) {
        return "default"
    }
    return $safe.ToLowerInvariant()
}

if (-not (Test-Command "docker")) {
    throw "Docker was not found on PATH. Start Docker Desktop or install Docker, then rerun this script."
}

$scriptRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$safeBranch = Convert-ToSafeName $Branch
$safeContainer = Convert-ToSafeName $ContainerName
$safeImage = Convert-ToSafeName $ImageName
$imageTag = "${safeImage}:${safeBranch}"
$workDir = $scriptRoot
$branchMode = "current folder"

if ($RepositoryUrl) {
    if (-not (Test-Command "git")) {
        throw "Git was not found on PATH. Install Git or run this script from an existing checkout without -RepositoryUrl."
    }

    $checkoutRoot = Join-Path $scriptRoot ".run-checkouts"
    $repoName = [IO.Path]::GetFileNameWithoutExtension(([Uri]$RepositoryUrl).AbsolutePath)
    if ([string]::IsNullOrWhiteSpace($repoName)) {
        $repoName = "repo"
    }

    $workDir = Join-Path $checkoutRoot "$(Convert-ToSafeName $repoName)-$safeBranch"
    if (-not (Test-Path $workDir)) {
        New-Item -ItemType Directory -Path $checkoutRoot -Force | Out-Null
        git clone --branch $Branch --single-branch $RepositoryUrl $workDir
    } else {
        git -C $workDir fetch origin $Branch
        git -C $workDir switch $Branch
        git -C $workDir pull --ff-only origin $Branch
    }
    $branchMode = "remote branch"
} elseif (Test-Path (Join-Path $scriptRoot ".git")) {
    if (-not (Test-Command "git")) {
        throw "Git was not found on PATH. Install Git or pass -RepositoryUrl from a machine with Git available."
    }

    git -C $scriptRoot fetch --all --prune
    git -C $scriptRoot switch $Branch
    $workDir = $scriptRoot
    $branchMode = "local branch"
} else {
    Write-Warning "This folder is not a Git checkout and -RepositoryUrl was not supplied. Building the current files; -Branch '$Branch' is used only for the Docker image tag."
}

$dockerfile = Join-Path $workDir "Dockerfile"
if (-not (Test-Path $dockerfile)) {
    throw "No Dockerfile found in $workDir. Make sure the selected branch contains this project's Dockerfile."
}

$existing = docker ps -aq --filter "name=^/$safeContainer$"
if ($existing) {
    docker rm -f $safeContainer | Out-Null
}

$buildArgs = @("build", "-t", $imageTag)
if ($NoCache) {
    $buildArgs += "--no-cache"
}
$buildArgs += $workDir
docker @buildArgs

$runArgs = @(
    "run",
    "-d",
    "--name", $safeContainer,
    "-p", "${HostPort}:8765",
    "-e", "HOST=0.0.0.0",
    "-e", "PORT=8765",
    "-v", "${safeContainer}-data:/app/design_data"
)

if ($OpenAIApiKey) {
    $runArgs += @("-e", "OPENAI_API_KEY=$OpenAIApiKey")
}
if ($OpenAIModel) {
    $runArgs += @("-e", "OPENAI_MODEL=$OpenAIModel")
}

$runArgs += $imageTag
docker @runArgs | Out-Null

Write-Host ""
Write-Host "Running $branchMode '$Branch' in Docker."
Write-Host "Image:     $imageTag"
Write-Host "Container: $safeContainer"
Write-Host "URL:       http://127.0.0.1:$HostPort"
Write-Host ""
Write-Host "Logs:      docker logs -f $safeContainer"
Write-Host "Stop:      docker rm -f $safeContainer"
