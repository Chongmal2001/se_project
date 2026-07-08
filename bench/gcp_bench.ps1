# Benchmark the currently-deployed cluster from the loadgen VM.
#   .\bench\gcp_bench.ps1 -N 3 -Machine e2-small            # smart (partition-aware) client
#   .\bench\gcp_bench.ps1 -N 3 -Machine e2-small -Client random
param([int]$N, [string]$Machine, [int]$Users = 800, [string]$Dur = "40s",
      [ValidateSet("smart","random")][string]$Client = "smart")

$env:Path = [System.Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path","User")
$root  = Split-Path $PSScriptRoot -Parent
$infra = Join-Path $root "infra"
$zone  = "europe-west1-b"

$peers = (terraform -chdir="$infra" output -raw node_internal_peers).Trim()
Write-Host "[N=$N] client=$Client peers=$peers"

$keyspace = 5000
if ($Client -eq "smart") {
    $lf = "bench/locustfile_smart.py"
    $envprefix = "SCALEKV_RING=$peers KEYSPACE=$keyspace READ_RATIO=0.9"
} else {
    $lf = "bench/locustfile.py"
    $envprefix = "SCALEKV_NODES=$peers KEYSPACE=$keyspace READ_RATIO=0.9"
}
# Pre-populate the keyspace (so reads hit), then run the measured load.
$remote = "cd `$HOME/repo && git pull -q; SCALEKV_RING=$peers KEYSPACE=$keyspace `$HOME/venv/bin/python bench/populate.py; $envprefix `$HOME/venv/bin/python -m locust -f $lf --headless -u $Users -r 200 -t $Dur --processes 8 --csv /tmp/n$N --only-summary --exit-code-on-error 0 2>/dev/null; echo REMOTEDONE"
gcloud compute ssh scalekv-loadgen --zone=$zone --quiet --command="$remote" | Out-Null

$local = Join-Path $PSScriptRoot "results\gcp_n${N}_stats.csv"
gcloud compute scp "scalekv-loadgen:/tmp/n${N}_stats.csv" "$local" --zone=$zone --quiet | Out-Null

& (Join-Path $root ".venv\Scripts\python.exe") (Join-Path $PSScriptRoot "aggregate.py") --stats "$local" --nodes $N --machine $Machine
