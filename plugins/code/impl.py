"""The code kit's implementation entry -- deliberately empty of doors.

This plugin occupies no timing: it is the kit's declaration alone (the `code` / `test_tier` /
`doc_sync` knobs, and the `enable_knob` every plugin that `requires: ["code"]` hangs off). The
engine's loader still wants this file beside the declaration -- one plugin folder is a declaration
and an implementation entry -- so the file is here and does nothing: the kit's behaviour lives in
the child plugins (`file-split`, `test-audit`, `issue`) and in the skills that read these knobs.

The core loads this file **by path**, so it is a module of its own: it and the `plugin.json`
beside it (this plugin's declaration) are the two things in one folder, and beyond that it imports
nothing from this repository.
"""
