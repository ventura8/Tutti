"""Read-only inventory sent over the machine's existing transport by tutti detect."""
import csv
import json
import re
import subprocess

from . import energy, remote

# Windows PnP IDs distinguish identical cards. On Linux, match DRM and vendor tools by PCI address.
PROBE = r'''echo "== windows"
if command -v powershell.exe >/dev/null; then
    powershell.exe -NoProfile -NonInteractive -Command '
        $OutputEncoding = [Console]::OutputEncoding = [Text.UTF8Encoding]::new()
        $cards = Get-CimInstance Win32_VideoController
        $npus = Get-PnpDevice -PresentOnly | Where-Object {
            $_.Class -eq "NeuralProcessor" -or
                $_.FriendlyName -match "\bNPU\b|Neural Processing|Ryzen AI.*Processing|AMD IPU Device|Intel.*AI Boost|Hexagon"
        }
        @($(foreach ($c in $cards) { @{kind="gpu"; id=$c.PNPDeviceID; name=$c.Name} })
          $(foreach ($n in $npus) { @{kind="npu"; id=$n.InstanceId; name=$n.FriendlyName} })) | ConvertTo-Json -Compress' 2>/dev/null
fi
echo "== sysfs"
for dev in /sys/class/drm/card[0-9]*/device /sys/class/accel/accel[0-9]*/device; do
    [ -d "$dev" ] || continue
    node=$(basename "$(dirname "$dev")")
    case "$node" in *-*) continue;; esac
    id=$(basename "$(readlink -f "$dev")")
    driver=$(basename "$(readlink -f "$dev/driver")")
    case "$node:$driver" in
        card*:*) kind=gpu;;
        accel*:intel_vpu|accel*:ivpu|accel*:amdxdna|accel*:qaic) kind=npu;;
        *) continue;;
    esac
    case "$driver" in
        intel_vpu|ivpu) driver="Intel NPU";;
        amdxdna) driver="AMD XDNA";;
        qaic) driver="Qualcomm AI accelerator";;
        xe|i915) driver="Intel GPU ($driver)";;
        amdgpu) driver="AMD GPU ($driver)";;
    esac
    model=$(lspci -s "$id" 2>/dev/null | sed 's/^[^ ]* [^:]*: //')
    printf '%s\t%s\t%s\t%s\n' "$kind" "$id" "${model:-$driver}" "$(cat "$dev/mem_info_vram_total" 2>/dev/null)"
done
for dev in /sys/class/remoteproc/remoteproc*; do
    case "$(cat "$dev/name" 2>/dev/null)" in
        *cdsp*) printf 'npu\t%s\tQualcomm Hexagon\t\n' "$(basename "$dev")";;
    esac
done
echo "== rocm"
command -v rocm-smi >/dev/null && rocm-smi --showbus --showproductname --showmeminfo vram --json 2>/dev/null
echo "== nvidia"
for tool in nvidia-smi /usr/lib/wsl/lib/nvidia-smi; do
    command -v "$tool" >/dev/null && "$tool" --query-gpu=pci.bus_id,name,memory.total --format=csv,noheader,nounits 2>/dev/null && break
done
echo "== end"
'''


def _json(text, default):
    try:
        return json.loads(text)
    except ValueError:
        return default


def _device(kind, address, name, mib=None):
    if not all(isinstance(s, str) and s.strip() for s in (name, address)):
        return None
    address = re.sub(r'^0000([0-9a-f]{4}:)', r'\1', address.lower().strip())
    memory = int(mib) if str(mib).isascii() and str(mib).isdigit() else None
    return {'kind': kind, 'id': address, 'name': name.strip(), 'memory_mib': memory}


def _windows(text):
    rows = _json(text, [])
    rows = rows if isinstance(rows, list) else [rows]
    return [_device(r['kind'], r.get('id'), r.get('name')) for r in rows if isinstance(r, dict) and r.get('kind') in ('gpu', 'npu')]


def _mib(value):
    return int(value) // 1048576 if str(value).isascii() and str(value).isdigit() else None


def _sysfs(text):
    for line in text.splitlines():
        row = line.split('\t')
        if len(row) in (3, 4) and row[0] in ('gpu', 'npu'):
            yield _device(*row[:3], _mib(row[3]) if len(row) == 4 else None)


def _amd(text):
    amd = _json(text, {})
    for row in amd.values() if isinstance(amd, dict) else ():
        if isinstance(row, dict):
            yield _device('gpu', row.get('PCI Bus'), row.get('Card series'), _mib(row.get('VRAM Total Memory (B)')))


def _nvidia(text):
    for row in csv.reader(text.splitlines(), skipinitialspace=True):
        if len(row) == 3:
            yield _device('gpu', *row)


def _windows_devices(rows, linux):
    for d in rows:
        capacities = {card['memory_mib'] for card in linux if card and card['name'].casefold() == d['name'].casefold()}
        if len(capacities) == 1:
            d['memory_mib'] = capacities.pop()
        yield (d['kind'], d['id']), d


def inventory(text):
    sections = energy.sections(text)
    linux = [*_sysfs(sections.get('sysfs', '')), *_amd(sections.get('rocm', '')), *_nvidia(sections.get('nvidia', ''))]
    devices = {(d['kind'], d['id']): d for d in linux if d}
    windows = [d for d in _windows(sections.get('windows', '')) if d]
    # WSL also sees the Windows adapters through vendor tools. Use one enumeration per device class.
    for kind in {d['kind'] for d in windows}:
        devices = {k: v for k, v in devices.items() if k[0] != kind}
    devices.update(_windows_devices(windows, linux))
    return sorted(devices.values(), key=lambda d: (d['kind'], -(d['memory_mib'] or 0), d['id']))


def probe(machine):
    try:
        r = remote.sh(machine, PROBE, capture=True, timeout=30, ssh_opts=remote.QUICK)
    except (OSError, subprocess.SubprocessError) as exc:
        return {'error': f'accelerator probe failed ({exc}). Check the machine transport and retry.'}
    if r.returncode or 'end' not in energy.sections(r.stdout):
        return {'error': f'accelerator probe incomplete (exit {r.returncode}). Check the machine transport and retry.'}
    return {'devices': inventory(r.stdout)}
