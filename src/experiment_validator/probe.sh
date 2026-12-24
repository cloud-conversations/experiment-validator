# Print one key=value line per fact about the host.
# Set $timeout_s first. Then call run or a check_ function per rubric check, and finish last.
cd "$HOME" || exit 1
# End any line that a login script left open.
echo
echo "probe.started=true"
# Bash writes a warning into the output of every command if the caller's locale is not installed.
case $(bash -c : 2>&1) in *setlocale*) export LC_ALL=C ;; esac
probe_dir=$(mktemp -d /dev/shm/probe.XXXXXX 2>/dev/null || mktemp -d) || exit 1
trap 'rm -rf "$probe_dir"' EXIT
probe_n=0

# Print the first line of $2 as fact $1.
fact() { printf '%s=%s\n' "$1" "$(printf '%s' "$2" | head -n 1)"; }

# Run bash with a time limit, and its output in a file. A process it leaves behind can then
# hold neither the connection nor the output of the next check.
limited() {
  probe_out=$probe_dir/$((probe_n += 1))
  timeout -k 5 "$timeout_s" bash -c "$@" </dev/null >"$probe_out" 2>&1
}
# Print the facts of function $1 for check $2. Pass it the rest of the arguments too.
run() {
  limited "$(declare -f fact gpu_slots "$1"); \"\$@\" 2>/dev/null; exit 0" _ "$@"
  case $? in
    124 | 137) echo "$2.timed_out=true" ;;
    *) cat "$probe_out" ;;
  esac
  rm -f "$probe_out"
}
# Print the exit code, and the output in base64.
check_command() {
  start=$SECONDS
  limited "$2"
  code=$?
  case $code in 124 | 137) [ $((SECONDS - start)) -lt "$timeout_s" ] || echo "$1.timed_out=true" ;; esac
  fact "$1" "$code"
  printf '%s.output=%s\n' "$1" "$(base64 <"$probe_out" | tr -d '\n')"
  rm -f "$probe_out"
}
finish() { echo "probe.finished=true"; exit 0; }

default_cpu_arch() { fact "$1" "$(uname -m)"; }
default_cpu_count() { fact "$1" "$(nproc)"; }
# Online memory in GiB.
default_mem_gb() {
  mem=$(lsmem -b --summary=only | awk '/^Total online memory/ {printf "%.0f", $4}')
  [ -n "$mem" ] || mem=$(awk '/^MemTotal/ {printf "%.0f", $2 * 1024}' /proc/meminfo)
  fact "$1" "${mem:+$((mem / 1073741824))}"
}
# The largest disk in GB.
default_disk_gb() {
  disk=$(lsblk -b -d -n -o SIZE,TYPE | awk '$2 == "disk" && $1 > max {max = $1} END {if (max) printf "%.0f", max}')
  fact "$1" "${disk:+$((disk / 1000000000))}"
}
default_kernel() { fact "$1" "$(uname -r)"; }
default_os_release() { fact "$1" "$(. /etc/os-release; echo "${NAME:-unknown} ${VERSION_ID:-}")"; }
default_dns_resolves() { fact "$1" "$(getent hosts "$2" >/dev/null && echo true || echo false)"; }
# VGA, 3D and display controllers from NVIDIA (10de) and AMD (1002).
gpu_slots() { lspci -n | awk '$2 ~ /^03(00|02|80):$/ && $3 ~ /^(10de|1002):/ {print $1}'; }
default_gpu_model() {
  slots=$(gpu_slots)
  gpu=$([ -n "$slots" ] && lspci -s "${slots%%$'\n'*}")
  gpu=$(printf '%s' "$gpu" | sed -e 's/.*controller: //' -e 's/ (rev [^)]*)$//')
  # An old PCI list has no name for a new card. Ask the driver.
  if [[ $gpu =~ ^NVIDIA\ Corporation(\ Device\ [0-9a-f]{4})?$ ]]; then
    name=$(nvidia-smi --query-gpu=name --format=csv,noheader) && [ -n "$name" ] && gpu=$name
  fi
  fact "$1" "$gpu"
}
default_gpu_count() { fact "$1" "$(gpu_slots | grep -c .)"; }

check_package_installed() {
  if command -v dpkg-query >/dev/null 2>&1; then
    dpkg-query -W -f='${Status}' "$2" 2>/dev/null | grep -q 'ok installed' && v=true || v=false
  else
    rpm -q "$2" >/dev/null 2>&1 && v=true || v=false
  fi
  fact "$1" "$v"
}
check_python_version() {
  fact "$1" "$("$2" -c 'import platform; print(platform.python_version())')"
}
check_pip_package() {
  fact "$1" "$("$2" -c 'import importlib.metadata as m, sys; print(m.version(sys.argv[1]))' "$3")"
}
check_node_version() { v=$(node --version); fact "$1" "${v#v}"; }
check_npm_package() {
  fact "$1" "$(node -e 'const p = require("path"); console.log(require(p.join(process.argv[1], process.argv[2], "package.json")).version)' "$(npm root -g)" "$2")"
}
check_docker_running() {
  systemctl is-active --quiet docker && v=true || v=false
  fact "$1" "$v"
}
check_docker_gpu() {
  sudo -n docker info --format '{{json .Runtimes}}' | grep -q nvidia && v=true || v=false
  fact "$1" "$v"
}
check_container_running() {
  [ -n "$(sudo -n docker ps -q --filter "ancestor=$2" --filter status=running)" ] && v=true || v=false
  fact "$1" "$v"
}
check_port_listening() {
  [ -n "$(ss -Hltn "sport = :$2")" ] && v=true || v=false
  fact "$1" "$v"
}
check_git_head() { fact "$1" "$(git -C "$2" rev-parse HEAD)"; }
check_path() {
  if [ -f "$2" ]; then fact "$1" file
  elif [ -d "$2" ]; then fact "$1" dir
  elif [ -e "$2" ]; then fact "$1" other
  else fact "$1" missing
  fi
}
# Read variables in this shell, which also knows the ones that are not exported.
check_env_var() { if [ -n "${!2+set}" ]; then fact "$1" "${!2}"; fi; }
# Print whether the variable has a value, and never the value.
check_env_set() { [ -n "${!2}" ] && fact "$1" true || fact "$1" false; }
# Count the GPUs in nvidia-smi -L.
check_nvidia_smi() {
  out=$(nvidia-smi -L) || return
  fact "$1" "$(printf '%s\n' "$out" | grep -c '^GPU ')"
}
# Count the GPUs in rocm-smi --showid.
check_rocm_smi() {
  out=$(rocm-smi --showid) || return
  fact "$1" "$(printf '%s\n' "$out" | grep -c '^GPU\[[0-9]*\].*: Device ID:')"
}
