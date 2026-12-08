# Drone Motor Test Fixture for Raspberry Pi



## Fresh install on a Pi 3B+



Use Raspberry Pi OS Legacy (32-bit) with the Bookworm desktop. In Raspberry Pi Imager, choose a username and password you will remember. Flash a spare card if the original contains runs or settings you still need. Set up Wi-Fi or Ethernet. Attach both HATs while the Pi is powered down.



Extract the ZIP under Documents on the Pi. Open the extracted folder containing setup-pi.py in File Manager, choose Open in Terminal, and run as your usual desktop user:



    python3 setup-pi.py



Setup uses sudo for OS packages, MCC's native driver and the pigpiod service. It installs the matching MCC Python binding in the app's own environment. It enables pigpiod at boot and installs both shortcuts. At the end it reports the configured HAT identities and the local daemon version. Reboot once after first install so boot configuration takes effect. To repeat just the checks after reboot, open a terminal in the same folder and run:



    .venv/bin/python check-fixture.py



If either board is missing, run daqhats_list_boards and compare the addresses with config.json. If the list is empty after reboot, run sudo daqhats_read_eeproms and repeat the check. The desktop launchers use the Python environment in this folder, so leave the folder in place. To restore older runs and saved component presets, copy the backed-up runs folder while both apps are closed. Use your bench-verified config.json if you have a newer one. Keep your old console script separately.



Open **Drone Motor Test Fixture** for calibrated readings and tare. Open **Raw Sensor Data** for ADC volts and CSV export. Both shortcuts open windows directly. Close one before opening the other because they share the HATs. If the Pi file manager asks, approve launching the desktop shortcut. The installer replaces managed shortcuts and removes superseded managed launchers in the current desktop and application menu directories. Unmanaged shortcuts can be removed separately through the file manager.



The included configuration uses MCC128 address 1 in DIFF mode, with current CH0, voltage CH1 and load CH2, as in the last config pasted for review. It includes the measured current and voltage fits and the load magnitude conversion. MCC134 is address 0, CH0, set to Type K per that same config. Confirm the actual probe type and wiring against the fixture.



## Motor operation



The main icon starts in HARDWARE with the motor stopped. ARM MANUAL starts the arming sequence. Raw Sensor Data opens input monitoring. The app checks sensor freshness, configured operating limits and ESC settings. Launch failures appear in runs/launcher.log. The measured electrical calibration ranges are 0–5 A and 0–25 V.



For the previously reported flat signal, first check the daemon with check-fixture.py. If needed, close both fixture windows, switch off ESC power and physically disconnect the ESC signal lead. Run .venv/bin/python check_gpio18.py for the separate ten-second scope test on BCM18 (header pin 12 relative to ground pin 14). A daemon response alone cannot verify the waveform. The app never restarts the daemon during a run.

