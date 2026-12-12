"""The one check for a full 40-hex git commit SHA."""
import re

SHA_RE = re.compile(r"^[0-9a-f]{40}$")
