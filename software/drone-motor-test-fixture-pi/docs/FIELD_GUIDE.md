# Motor, propeller and ESC field guide

Select an entry or tap its label to read its explanation in the named Field help box. A mouse hover shows a tooltip. Unknown values can be left blank.

Use the manufacturer's datasheet for internal construction details. Do not dismantle a motor just to fill optional fields.

## Motor

### Motor identifier

Your own name or asset tag for this physical motor, such as Bench motor A. Use the same identifier when testing it with different propellers; use different IDs for separate motors of the same model.

### Brand

The motor manufacturer. Look on the bell, packaging or manufacturer's product page.

### Model

The exact model and variant from the motor label or datasheet. Record the KV variant separately; similarly named motors may have different windings.

### KV (rpm/V)

Motor speed constant in revolutions per minute per volt (rpm/V). Find it on the motor or datasheet. KV times voltage estimates ideal unloaded speed, not the speed with a propeller fitted.

### Outer diameter (mm)

The outside diameter of the motor body or bell in millimetres. Use the manufacturer's dimension drawing or measure the stationary motor body with calipers. This is different from stator diameter.

### Body length (mm)

The axial length of the motor body in millimetres, excluding protruding shafts and mounting screws. Check the dimension drawing and note any different measurement convention in Notes.

### Stator diameter (mm)

The diameter of the fixed iron core that carries the windings inside the motor. Look for a stator dimension in the manufacturer's drawing. The outer bell diameter is a different measurement; leave blank if unknown.

### Stator height (mm)

The axial height of the stator's iron lamination stack, in millimetres. Look for stator height or stack length in the datasheet. Model numbers sometimes encode it, but verify the manufacturer's convention.

### Number of coils

The number of individual wound coils, not the number of wire turns or the three phase leads. Look for winding construction data from the manufacturer. Do not assume this equals the slot count; leave blank if unconfirmed.

### Stator slots

Slots are the spaces between the stator's fixed iron teeth where winding wire sits. Look for slots, stator teeth or stator arms in the datasheet. A common 12N14P outrunner lists 12 stator slots/teeth and 14 rotor poles; verify the maker's notation.

### Magnet poles

The number of magnetic poles on the rotating part, not pole pairs or stator slots. For a confirmed 12N14P motor, this is 14. If a datasheet gives pole pairs, multiply by two. Use the manufacturer's specification.

### Motor mass (g)

The motor's mass in grams. Weigh it or use the datasheet. Use Notes to say whether leads, connectors and mounting hardware are included.

## Propeller

### Propeller identifier

Your own name or asset tag for this propeller, such as Prop A 10x4.5. Reuse it when moving the propeller to another motor; distinguish separate specimens if wear or balance could matter.

### Brand

The propeller manufacturer, usually shown on the blade, hub, packaging or product page.

### Model

The full propeller model or part number, including rotation and material variants where provided. Keep the size in the separate diameter and pitch fields too.

### Diameter (in)

The diameter of the circle swept by the blade tips, in inches. It is twice the hub-centre-to-tip distance. In a typical 10 x 4.5 marking, 10 is the diameter; confirm the maker's size convention.

### Pitch (in)

Nominal advance per revolution without slip, in inches. In a typical 10 x 4.5 marking, 4.5 is the pitch. Read the blade/hub marking or datasheet; pitch is not the blade's length and real advance differs.

### Blades

Count the blades attached to the propeller hub. Enter a whole number, such as 2 or 3.

### Material

Material from the manufacturer's specification, such as nylon, glass-filled nylon or carbon composite. Avoid guessing from colour.

### Propeller mass (g)

Propeller mass in grams. Weigh the propeller and note whether any hub adapters or fasteners are included.

### Rotation (CW/CCW)

Record the manufacturer's CW (clockwise) or CCW (counterclockwise) designation. Viewing direction can differ between makers; record that convention in Notes. This field labels the specimen and does not reverse the motor.

## ESC & conditions

### ESC brand

The electronic speed controller manufacturer. Read the case, board label or supplied documentation.

### ESC model

The exact ESC model and variant. This descriptive field does not configure its PWM protocol, endpoints or arming behaviour.

### ESC firmware

Firmware name and version, if known from the ESC setup tool or documentation. Include relevant timing settings in Notes. Leave unknown versions blank.

### ESC rating (A)

The ESC's stated continuous current rating in amperes. Check the manufacturer's cooling and voltage conditions; do not substitute a short burst rating. This field does not change the test's current limit.

### Battery chemistry

Supply battery chemistry, such as LiPo or Li-ion. For a bench supply, enter Bench supply and record its setup in Notes.

### Series cells

Number of cells in series. For a battery labelled 6S, enter 6, not the total cell count including parallel groups. Leave blank for a bench supply.

### Capacity (mAh)

The pack's stated capacity in milliamp-hours, from its label. This is not its current rating. Leave blank for a bench supply.

### Ambient temperature (C)

Air temperature around the test stand in degrees Celsius, measured before the run. This is separate from the live motor/fixture thermocouple reading. Recheck it when reusing a configuration.

### Ambient pressure (kPa)

Local absolute air pressure at the stand in kilopascals. Use a local pressure measurement, rather than a weather report corrected to sea level. Recheck it for each session.

### Notes

Record setup changes, measurement conventions, supply details, damage, balance, calibration context or anything else needed to interpret this run. Review old notes when reusing ESC and conditions.

## Reference material

The explanations are available offline. These manufacturer references give further examples and definitions:

- Motor construction and separate stator/pole/turn counts: https://www.scorpionsystem.com/catalog/aeroplane/motors_1/s-22_v2/SII-2212-1400KV/
- Motor speed constant: https://support.maxongroup.com/hc/en-us/articles/360013761160-Motor-data-and-simulation
- Propeller markings and pitch: https://www.apcprop.com/faq/
