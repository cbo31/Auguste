# Test fixtures

`help/` mimics `$HFS/houdini/help`: each top-level folder stands for one zip archive of the
installed help (`nodes.zip`, `vex.zip`...), except `examples/`, which is a plain folder there too.
The pages are short excerpts in SideFX wiki markup, trimmed to the constructs the converter
must handle. `tests/unit/test_docs.py` zips them into a temporary help folder.
