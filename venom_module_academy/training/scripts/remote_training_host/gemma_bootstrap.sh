#!/bin/bash
set -euo pipefail
umask 077
cd /workspace/stage
echo source-start
export PYTHONDONTWRITEBYTECODE=1 ENV_FILE=/dev/null PYTHONPATH=/workspace/academy:/workspace/core
for pkg in academy core; do
  git init -q /workspace/$pkg
  git -C /workspace/$pkg index-pack --stdin < "$pkg.pack"
  git -C /workspace/$pkg checkout --quiet --detach "$(cat "$pkg.commit")"
done
echo source-ready
chmod 700 uv
./uv python install 3.14.8
python=$(./uv python find --managed-python 3.14.8)
prepare=("$python" -m venom_module_academy.training.scripts.remote_training_host.prepare --uv /workspace/stage/uv --code-root /workspace/academy --commit "$(cat academy.commit)" --core-root /workspace/core --core-commit "$(cat core.commit)" --model-profile /workspace/academy/venom_module_academy/training/profiles/gemma4_operator_profile.json)
"${prepare[@]}" > plan.json
echo plan-ready
(
  if ! command -v docker; then
    export DEBIAN_FRONTEND=noninteractive
    apt-get update -qq
    apt-get install -y --no-install-recommends docker.io
  fi
  systemctl start docker
  mkdir -p build
  cp Dockerfile build/
  docker build -q -t academy-check build > image.id
  docker inspect --format '{{.Id}}' academy-check > sandbox.id
  echo sandbox-ready
) > sandbox.log 2>&1 &
sandbox=$!
(
  if ! test -f /workspace/training-venv/pyvenv.cfg; then
    "$python" -m venv /workspace/training-venv
  fi
  # uv resolves the locked set against this same environment and its VM-local cache.
  install_locked() { ./uv pip install --python /workspace/training-venv/bin/python --require-hashes --only-binary=:all: -r /workspace/academy/venom_module_academy/training/locks/granite-operator-training-linux-py314.txt -r /workspace/academy/venom_module_academy/training/locks/requirements-remote-training-control.txt; }
  if ! install_locked 2>install.log; then
    grep -Eiq 'timeout|timed out|connection reset|unexpected eof|temporary failure|failed to download' install.log || { tail -8 install.log; exit 1; }
    echo retry-dependency-download >&3
    UV_HTTP_TIMEOUT=120 UV_CONCURRENT_DOWNLOADS=2 install_locked
  fi
  /workspace/training-venv/bin/python -m pip check
) 3>&1 > deps.log 2>&1 &
deps=$!
wait "$sandbox" || { echo sandbox-build-failed; exit 1; }
echo sandbox-ready
"$python" - <<'PY'
import json,hashlib
from pathlib import Path
Path("fixture").mkdir(exist_ok=True)
p=Path("sandbox.jsonl")
p.write_text('{"id":"qualification","fixture":"fixture"}\n')
Path("cases.json").write_text(json.dumps(dict(cases=p.name,case_count=1,files={p.name:hashlib.sha256(p.read_bytes()).hexdigest()},sandbox_image=Path("sandbox.id").read_text().strip())))
PY
check_sandbox() {
  "$python" -m venom_module_academy.training.scripts.remote_training_host.check_sandbox --cases "$PWD/cases.json"
}
if ! check_sandbox; then
  if ! docker info >/dev/null 2>&1; then
    echo repair-docker-service
    systemctl start docker
  elif ! docker image inspect "$(cat sandbox.id)" >/dev/null 2>&1; then
    echo repair-docker-image
    docker build -q -t academy-check build > image.id
    test "$(docker inspect --format '{{.Id}}' academy-check)" = "$(cat sandbox.id)"
  else
    echo retry-fresh-sandbox
  fi
  check_sandbox
fi
echo sandbox-qualified
# Do not spend the model transfer until both CPU-only checks pass.
wait "$deps" || { echo packages-failed; exit 1; }
echo packages-ready
"$python" - <<'PY'
import json,hashlib,subprocess
from pathlib import Path
from venom_module_academy.services.gemma4_operator.profile import GemmaProfile
w=json.loads(Path("weights.json").read_text())
s=Path(json.loads(Path("plan.json").read_text())["result"]["snapshot"])
s.mkdir(parents=True,exist_ok=True)
files={}
total=sum(info["bytes"] for info in w["files"].values())
print("weights-start",total,flush=True)
for name,info in w["files"].items():
 assert Path(name).name==name
 url="https://huggingface.co/"+w["model"]+"/resolve/"+w["revision"]+"/"+name
 path=s/name
 partial=path.with_name(name+".part")
 import threading
 size=info["bytes"]
 if path.is_symlink() or partial.is_symlink():
  raise ValueError("unsafe_weight_path")
 transferred=0
 def verified(candidate):
  if not candidate.is_file() or candidate.stat().st_size!=size:
   return False
  with candidate.open("rb") as f:
   return hashlib.file_digest(f,"sha256").hexdigest()==info["sha256"]
 if not verified(path):
  for attempt in range(3):
   if verified(partial):
    break
   if partial.exists() and partial.stat().st_size>=size:
    if size>=1024**3:
     print("weights-budget",flush=True)
     raise RuntimeError("full_weight_redownload_blocked")
    partial.unlink()
   resume=partial.exists() and partial.stat().st_size>0
   print("weights",name,attempt+1,"resume" if resume else "fetch",flush=True)
   cmd=["curl","-fsSL","--connect-timeout","15","--speed-limit","1024","--speed-time","45","--max-filesize",str(max(65536,size))]
   offset=partial.stat().st_size if resume else 0
   if size>=1024**3 and transferred+size-offset>size:
    print("weights-budget",flush=True)
    raise RuntimeError("full_weight_redownload_blocked")
   # Count payload bytes added to disk, including discarded corrupt downloads.
   def received():
    return max(0,partial.stat().st_size-offset) if partial.exists() else 0
   def monitor():
    while not done.wait(10):
     print("weights-progress",received(),flush=True)
   done=threading.Event()
   thread=threading.Thread(target=monitor,daemon=True)
   thread.start()
   try:
    code=subprocess.run(cmd+(["-C","-"] if resume else [])+["-o",str(partial),url]).returncode
   finally:
    done.set()
    thread.join()
   added=received()
   transferred+=added
   print("weights-chunk",added,code,flush=True)
   if code==33 and resume:
    partial.unlink(missing_ok=True)
   elif code not in (0,18,28,52,55,56,92) or (code and not added):
    raise RuntimeError(f"weight_transfer_{code}")
  else:
   if not verified(partial):
    raise RuntimeError("weight_verification_failed:"+name)
  partial.replace(path)
 print("weights-verified",size,max(0,size-transferred),flush=True)
 files[name]=info["sha256"]
 print("verified",name,flush=True)
profile=GemmaProfile.load(Path("/workspace/academy/venom_module_academy/training/profiles/gemma4_operator_profile.json"))
(s/"model-source.json").write_text(json.dumps(dict(schema_version=1,model=w["model"],revision=w["revision"],files=files,native_snapshot_metadata=profile.validate_snapshot(s))))
PY
echo host-start
"${prepare[@]}" --apply > prepared.json || { echo host-apply-failed; exit 1; }
echo host-ready
