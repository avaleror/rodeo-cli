"""lever: infra-only provisioning core (docs/16 phase 1). Unused by `rodeo up`.

Must not import any rodeo.* module outside rodeo.lever (tests/test_lever_import_lint.py).
jsonschema and libvirt are imported lazily so this package imports without them.
"""
