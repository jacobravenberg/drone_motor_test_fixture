# Drone Motor Test Fixture

ECE 4020 senior project. The fixture measures thrust, battery voltage, current and motor temperature on a Raspberry Pi with MCC128 and MCC134 DAQ HATs.

## Start here

- [Documentation](docs/Documentation.pdf) includes the wiring, calibration measurements, board layout and measured motor run.
- [User manual](docs/Fixture-User-Manual.pdf) covers the touchscreen and saved runs.
- [Code walkthrough](docs/Fixture-Code-Walkthrough.pdf) follows the archived Pi application line by line.
- [GUI and data acquisition](software/drone-motor-test-fixture-pi/) contains the extracted Python source and Pi installation instructions.
- [KiCad project](electronics/kicad/) includes the editable schematic, PCB, local converter footprint library and production outputs. DC/DC1 requires a corrected footprint for the MD205S-24 before another board order.
- [Mechanical CAD](mechanical/fusion360/) contains the native Fusion 360 monitor mount and eight STL exports.
- [Calibration](docs/Calibration/), [component references](docs/Components/) and [project presentation and poster](project/) accompany the design.

## Software version

The included software is the archived Pi build. The physical fixture uses a Type J probe and a piecewise temperature correction that becomes linear around 50 °C. The archive uses Type K and an older exponential correction. Preserve the working Pi source and configuration separately when exporting that version.

## Repository

https://github.com/jacobravenberg/drone_motor_test_fixture
