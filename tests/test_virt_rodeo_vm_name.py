"""The virt-rodeo profile must create the production VM under the name the
suse-virt-rodeo track uses. The track's chapters 4, 5 and 6 and its
track_scripts all look for `webserver-prod`; a VM under any other name
leaves chapter 4 pointing the student at a VM that does not exist."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "rodeo/data/examples/virt-rodeo/custom/scripts/70-payment-gateway-prod.sh"


def test_production_vm_is_named_webserver_prod():
    text = SCRIPT.read_text()
    names = re.findall(r'^VM_NAME="([^"]+)"', text, re.M)
    assert names == ["webserver-prod"]


def test_production_vm_keeps_the_fixed_address_chapter_4_uses():
    text = SCRIPT.read_text()
    assert 'GATEWAY_IP="192.168.122.147"' in text
    assert 'GATEWAY_MAC="52:54:00:12:01:47"' in text
