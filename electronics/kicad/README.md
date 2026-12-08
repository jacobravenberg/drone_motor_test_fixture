# Opening the fixture PCB

Extract the complete project folder, then open **Drone Motor Test Fixture.kicad_pro** with KiCad 9 (project authored with 9.0.7). Install the normal KiCad symbol and footprint libraries. Install the KiCad 9 3D model libraries for the standard models used on the board.

Keep both library tables beside the project. They locate the custom symbols and footprints relative to the project folder. The schematic retains its embedded symbols, including the two converter variants. The board keeps the footprint geometry used for fabrication. The local fuse footprint was recovered from the placed F3 geometry. Inspect proposed changes before applying a library update to an existing board.

The production ZIP holds fabrication outputs. For an editable copy, download the whole repository or use the separate KiCad project archive. Some parts have no assigned 3D model. The known 24 V converter pad-spacing error remains in the as-built layout.
