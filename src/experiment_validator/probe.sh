# Print one key=value line per fact about the host.
# Set $python, $dns_host and $timeout_s first. Then call a check_ function per rubric check.
cd "$HOME" || exit 1

echo "cpu_arch=$(uname -m)"
echo "cpu_count=$(nproc)"
# Online memory in GiB, and the largest disk in GB.
mem=$(lsmem -b --summary=only 2>/dev/null | awk '/^Total online memory/ {printf "%.0f", $4}')
[ -n "$mem" ] || mem=$(awk '/^MemTotal/ {printf "%.0f", $2 * 1024}' /proc/meminfo)
echo "mem_gb=${mem:+$((mem / 1073741824))}"
disk=$(lsblk -b -d -n -o SIZE,TYPE 2>/dev/null | awk '$2 == "disk" && $1 > max {max = $1} END {if (max) printf "%.0f", max}')
echo "disk_gb=${disk:+$((disk / 1000000000))}"
echo "kernel=$(uname -r)"
echo "os_release=$(. /etc/os-release 2>/dev/null; echo "${NAME:-unknown} ${VERSION_ID:-}")"
echo "dns_resolves=$(getent hosts "$dns_host" >/dev/null 2>&1 && echo true || echo false)"
# VGA, 3D and display controllers from NVIDIA (10de) and AMD (1002).
slots=$(lspci -n 2>/dev/null | awk '$2 ~ /^03(00|02|80):$/ && $3 ~ /^(10de|1002):/ {print $1}')
gpu=$([ -n "$slots" ] && lspci -s "${slots%%$'\n'*}" 2>/dev/null)
echo "gpu_model=$(printf '%s' "$gpu" | sed -e 's/.*controller: //' -e 's/ (rev [^)]*)$//')"
echo "gpu_count=$(printf '%s' "$slots" | grep -c .)"

# Print the first line of $2 as fact $1.
fact() { printf '%s=%s\n' "$1" "$(printf '%s' "$2" | head -n 1)"; }

check_package_installed() {
  if command -v dpkg-query >/dev/null 2>&1; then
    dpkg-query -W -f='${Status}' "$2" 2>/dev/null | grep -q 'ok installed' && v=true || v=false
  else
    rpm -q "$2" >/dev/null 2>&1 && v=true || v=false
  fi
  fact "$1" "$v"
}
check_python_version() {
  fact "$1" "$("$python" -c 'import platform; print(platform.python_version())' 2>/dev/null)"
}
check_pip_package() {
  fact "$1" "$("$python" -c 'import importlib.metadata as m, sys; print(m.version(sys.argv[1]))' "$2" 2>/dev/null)"
}
check_node_version() { v=$(node --version 2>/dev/null); fact "$1" "${v#v}"; }
check_npm_package() {
  fact "$1" "$(node -e 'const p = require("path"); console.log(require(p.join(process.argv[1], process.argv[2], "package.json")).version)' "$(npm root -g 2>/dev/null)" "$2" 2>/dev/null)"
}
check_docker_running() {
  systemctl is-active --quiet docker && v=true || v=false
  fact "$1" "$v"
}
check_docker_gpu() {
  sudo -n docker info --format '{{json .Runtimes}}' 2>/dev/null | grep -q nvidia && v=true || v=false
  fact "$1" "$v"
}
check_container_running() {
  [ -n "$(sudo -n docker ps -q --filter "ancestor=$2" --filter status=running 2>/dev/null)" ] && v=true || v=false
  fact "$1" "$v"
}
check_port_listening() {
  [ -n "$(ss -Hltn "sport = :$2" 2>/dev/null)" ] && v=true || v=false
  fact "$1" "$v"
}
check_git_head() { fact "$1" "$(git -C "$2" rev-parse HEAD 2>/dev/null)"; }
check_path() {
  if [ -f "$2" ]; then fact "$1" file
  elif [ -d "$2" ]; then fact "$1" dir
  elif [ -e "$2" ]; then fact "$1" other
  else fact "$1" missing
  fi
}
check_env_var() { if [ -n "${!2+set}" ]; then fact "$1" "${!2}"; fi; }
# Count the GPUs in nvidia-smi -L.
check_nvidia_smi() {
  out=$(nvidia-smi -L 2>/dev/null) || return
  fact "$1" "$(printf '%s\n' "$out" | grep -c '^GPU ')"
}
# Count the GPUs in rocm-smi --showid.
check_rocm_smi() {
  out=$(rocm-smi --showid 2>/dev/null) || return
  fact "$1" "$(printf '%s\n' "$out" | grep -c '^GPU\[[0-9]*\].*: Device ID:')"
}
# Print the exit code, and the output in base64.
check_command() {
  out=$(timeout "$timeout_s" bash -c "$2" 2>&1)
  fact "$1" "$?"
  printf '%s.output=%s\n' "$1" "$(printf '%s' "$out" | base64 | tr -d '\n')"
}
