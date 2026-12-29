---
title: Frame analysis
---

# OpenSees frame analysis under CFD story loads

The frame analysis turns the story loads of a solved wind case into structural response. It builds a three-dimensional moment frame in OpenSees, applies the simultaneous story loads, and reports displacement, story drift, vibration modes and member forces. With a live load and a wind load multiplier it also combines the member forces with gravity loads by KDS 41 12 00, and with the strengths of the concrete and the bars it sizes the reinforcement of every beam and, on request, every column by KDS 14 20. Every analysis repeats seven independent checks before its results are shown, an eighth when gravity loads are combined, a ninth when beams are sized and a tenth when columns are.

**Scope.** The frame is linear elastic with rigid floors. The CFD loads are mean loads from one steady field, raised in one ramp and held. For gusting wind or earthquakes, continue to the [time history analysis](time-history.md).

![The tower moment frame under CFD story loads with its drift profile and roof displacement history](images/workspace-frame-analysis.jpg)

## Open the solved example

Start the workspace and choose **Frame analysis** in the sidebar. The bundled 40 m tower carries the 45° OpenFOAM story loads on a 2 × 2 bay, ten-story concrete frame with 90 columns and 120 beams.

| Result | Bundled tower |
| --- | --- |
| Base shear | 262.08 kN |
| Overturning moment about the base | 5.675 MN·m |
| First mode | 1.365 s |
| Peak roof displacement | 5.60 mm along X, 5.48 mm along Y |
| Roof peak ÷ static | 1.096 |

Use **Show** to switch between the time history, the static deflection and each vibration mode. **Scale** exaggerates the motion; the factor is always printed beside the slider. Click the roof displacement chart to move the 3D view to that instant.

**Print report** lays the page out for A4 paper or a PDF: a report sheet with the software versions and the SHA-256 of `frame-response.json`, a still of the 3D view, and charts and tables at the width of the paper. [What the printed report contains](time-history.md#print-the-calculation-report)

A vibration mode has no physical sign: the building swings both ways. So that two runs of the same model write the same record, each mode shape is scaled to a largest corner movement of 1 and written with the roof moving in the positive sense of the mode's main axis (X, Y or rotation).

## Analyze your own case

1. Solve an STL case and open its results. Choose **Story loads**, upload a floor schedule and choose **Calculate story loads**.
2. In **OpenSees frame analysis**, enter the column lines in case coordinates, the material and section sizes, the damping and the mass of each floor.
3. Optionally enter a story drift limit in percent, the live loads and wind load multiplier of the [load combinations](#member-forces-with-gravity-loads), and the material strengths of the [beam reinforcement](#beam-reinforcement) and the [column reinforcement](#column-reinforcement), then choose **Run frame analysis**.

Each floor node in the schedule becomes a rigid floor. Columns stand at every crossing of the column lines and beams join neighbouring columns at each floor. The workspace runs up to 1,500 members and 4,000 time steps; the command line accepts up to 6,000 members.

Results and their inputs are saved in the case folder under `frame-analyses/`, named by the SHA-256 of the analysis record. A saved analysis reopens from **Saved frame analyses** on the case page and warns when the pressure case has changed since.

## Checks in every analysis

| Check | Passes when |
| --- | --- |
| Support reactions | Reactions balance the applied story loads |
| Story shear | Column shears in every story equal the load above |
| Rigid floors | Every column top follows its floor |
| Reciprocity | The floor flexibility matrix is symmetric |
| Vibration modes | OpenSees frequencies match the condensed floor model |
| Displacement history | The OpenSees Newmark history matches an independent solution of the condensed model |
| Drift history | Edge drifts match the same independent solution |

An analysis with load combinations adds an eighth check, **Gravity loads**: under the dead, live and roof live load, the columns of every story carry the floor loads above them, and both ends of every beam carry the load on that beam.

An analysis that sizes the beams adds a ninth, **Beam design strength**: for every steel area it reports, Windforma works the design strength out again from the steel, by balancing the forces in the section, and that strength must equal the design moment to within 10⁻⁹.

An analysis that also sizes the columns adds a tenth, **Column design strength**: for the governing load of every column, an independent integration over the outline of the compressed concrete, and over the bars one by one, must give the axial force and both moments of the design to within 10⁻⁶ of the strength of the plain section. In the bundled tower it is 4 × 10⁻¹⁶.

The page also repeats the four pressure-transfer checks that tie the story loads to the OpenFOAM pressure field. [Pressure load transfer](structural-import.md)

## Member forces with gravity loads

A column or a beam is designed for the wind together with the weight it carries. Under **Load combinations with gravity (optional)**, enter the live load of the floors, the roof live load and the wind load multiplier, **Design wind load ÷ CFD load**, and tick **Parking or public assembly** where that is the use. Windforma then follows the strength design combinations of KDS 41 12 00, 1.7.1.

| Load | What Windforma puts on the frame |
| --- | --- |
| Dead load D | The floor weight of the model, mass × g, spread evenly over the plan. That weight already holds the beams, the columns and the finishes, so nothing is added to it |
| Live load L | The live load you enter, in kN/m², on every floor below the roof |
| Roof live load L<sub>r</sub> | The load you enter for the roof, for maintenance and workers on a roof that nobody uses: 1 kN/m² by Table 3.2-1. On a [roof that people use](time-history.md#a-roof-that-people-use) it counts as live load L there |
| Wind load W | The member forces of the frame under the CFD story loads, held at full strength, times the multiplier you enter |

The gravity loads reach the beams and are solved as for an earthquake: [how the floor loads are placed and verified](time-history.md#member-forces-with-gravity-loads).

### The wind load multiplier

The CFD story loads are **mean** loads of one steady field, at the reference wind speed of the case. A design wind load is larger for two reasons: the gusts, and a design wind speed that may differ from the speed of the case. Windforma does not work either out for you. The multiplier you enter is

> gust effect factor of your wind load calculation × (design wind speed ÷ reference speed of the case)²

with the second factor only when the two speeds differ. There is no default: the combinations appear only when you enter both the live load and the multiplier. The factors 1.0 and 0.5 on W in 1.7.1 belong to a wind load at strength level: use the design wind speed that your edition of the code pairs with those factors.

### The combinations

The combinations of 1.7.1 (1) that contain no earthquake, rain or earth pressure. The [snow on the roof](#snow-on-the-roof) adds more when you enter it:

| Equation | Combination |
| --- | --- |
| (1.7-1) | 1.4D |
| (1.7-2) | 1.2D + 1.6L + 0.5L<sub>r</sub> |
| (1.7-3) | 1.2D + 1.6L<sub>r</sub> + 1.0L |
| (1.7-3) | 1.2D + 1.6L<sub>r</sub> + 0.5W |
| (1.7-4) | 1.2D + 1.0W + 1.0L + 0.5L<sub>r</sub> |
| (1.7-6) | 0.9D + 1.0W |

Equation (1.7-3) takes either the live load or half the wind as its third load, so it appears twice; the record and the CSV name the second form `1.7-3W`. 1.7.1 (2) lets the factor of L in (1.7-3) and (1.7-4) drop to 0.5 for uses with a live load of no more than 5.0 kN/m², other than parking and public assembly. Windforma applies it when the live load is at most 5.0 kN/m² and the box is not ticked. 1.7 (2) asks for every load other than the dead load to be left off where that is worse, so each combination is worked out with each live load and the wind on or off, and with each live load on [part of the floor](#live-load-on-part-of-the-floor).

The wind keeps its sign. An earthquake shakes both ways, so its force is added in whichever sense is worse; the wind of one CFD case blows from one direction, so its member force acts with the sign the frame gives it, or not at all. The table on the page lists, for every story, the largest column compression, the column tension where a column pulls up, and the largest column moment, column shear, beam end moment, beam midspan moment and beam shear, each with the combination that gives it.

### Live load on part of the floor

People, furniture and goods do not fill every bay at once. A loaded bay with empty neighbours sags more at midspan than the same bay on a full floor, because nothing holds its ends down, and a column between a loaded and an empty bay is bent to one side. KDS 14 20 10 sets out both:

| Rule | What Windforma places | Clause |
| --- | --- | --- |
| Beams: every second bay loaded | Bays 1, 3, 5 … and then bays 2, 4, 6 …, along X and along Y | 4.3.9 (2) ② |
| Beams: two bays side by side loaded | Every pair of neighbours, along X and along Y, where there are more than two bays | 4.3.9 (2) ① |
| Columns: axial force of all floors with the moment of one loaded side | The moments and shears of every second bay with the axial force of the full live load | 4.3.8 (1) |
| Columns: the largest moment for its axial force | Every second bay as it is, with its own smaller axial force | 4.3.8 (1) |

A loaded bay is loaded across the whole width of the building. Columns and beams need two different pictures. With the same bays loaded on every floor at once, a column is bent the same way from above and from below, which gives it its largest moment; but it then holds the ends of the beams more firmly, and the beams sag less. With only one floor loaded (4.3.9 (1)) it is the other way round. Windforma therefore works out every arrangement twice: with the bays loaded on every floor, for the columns and the beams, and with only the floor of the beam loaded, for the beams. The full live load goes on one floor alone as well: with one or two bays in a direction that is what bends the beams most. The roof live load is placed the same way; it lies on one floor in any case. For the snow see [below](#snow-on-the-roof). The dead load always covers everything. Each combination takes the worst of the full floor, the arrangements and no live load, for every force of every member. With one bay in a direction there are no bays to choose from, only floors.

How much it matters depends on the live load against the dead load, and on how stiff the columns are. The bundled frames carry 2.5 kN/m² beside 13.8 kN/m² of dead load on 700 mm columns: their largest midspan moments grow by 1 %. It matters in a storage building: with 12 kN/m² on spans of 8 and 6 m and 500 mm columns, the load of one floor alone raises the hogging moments of the shorter beams by another 17 %, and the midspan moments by 5 to 7 %, above the arrangements on every floor.

**Verification.** Every arrangement is a load case of its own that has to balance on every story; for a floor loaded alone, both ends of every beam have to carry its load. The tests solve each floor alone once more, as a load case of the whole frame, add the two halves of a floor, bays 1, 3, 5 and bays 2, 4, 6, and get the forces of the full floor in every member; work the loaded areas out by hand; and find the worst moment, shear and column load of the bundled records again by trying every arrangement one by one.

### Snow on the roof

Snow is optional, in this analysis and in the [earthquake analyses](time-history.md#member-forces-with-gravity-loads). Enter the ground snow load of your town from the map in KDS 41 12 00, Figure 4.2-1. The map is not part of Windforma. The code takes at least 0.5 kN/m², and 1.5 times the map value in mountains and highlands where the map gives 3.0 kN/m² or less (4.2.1). Windforma then works out the load on the flat roof:

| Step | Rule | KDS 41 12 00 |
| --- | --- | --- |
| Snow on a flat roof | S<sub>f</sub> = 0.7 × C<sub>e</sub> × C<sub>t</sub> × I<sub>s</sub> × S<sub>g</sub> | (4.3-1) |
| Wind on the roof, C<sub>e</sub> | A 0.8, B 0.9, C 1.0, D 1.1, E 1.2. C is preselected | Table 4.3-1 |
| Heating, C<sub>t</sub> | Heated 1.0, not heated 1.2 | Table 4.3-2 |
| Importance, I<sub>s</sub> | Special 1.2, (1) 1.1, (2) 1.0, (3) 0.8 | Table 4.3-3 |
| Rain on the snow | + 0.25 kN/m² where the ground snow is at most 1.0 kN/m² | 4.7.1 |
| Never less than | I<sub>s</sub> × S<sub>g</sub> and 1.0 kN/m² where the ground snow is at most 1.0 kN/m², otherwise 1.0 × I<sub>s</sub> | 4.3.5 |

With 3 kN/m² on the ground, a heated building of importance (1) and exposure C, the roof carries 0.7 × 1.0 × 1.0 × 1.1 × 3 = 2.31 kN/m².

The code writes "L<sub>r</sub> or S or R", so snow never acts together with the roof live load. Every combination with L<sub>r</sub> is worked out a second time with S in its place, and the earthquake combination takes 0.2 S:

| Name in the files | Equation | Combination |
| --- | --- | --- |
| `1.7-2S` | (1.7-2) | 1.2D + 1.6L + 0.5S |
| `1.7-3S` | (1.7-3) | 1.2D + 1.6S + 1.0L |
| `1.7-3WS` | (1.7-3) | 1.2D + 1.6S + 0.5W |
| `1.7-4S` | (1.7-4) | 1.2D + 1.0W + 1.0L + 0.5S |
| `1.7-5` | (1.7-5) | 1.2D + 1.0E + 1.0L + 0.2S |

The beams, columns, joints, bars and drawings are then designed for these combinations as well. In the ten-story example under an earthquake, 2.31 kN/m² of snow raises the largest midspan moment of the roof beams from 155 to 169 kN·m and hardly changes the floors below.

**Snow on part of the roof.** 4.5.4 asks for the effect of half the snow missing from any part of the roof, as wind or a shovel leaves it. Every combination with snow is therefore also worked out with half of the snow removed from every second bay, and with half removed outside two bays side by side, along X and along Y. On a hall with bays of 10, 6 and 10 m under 4.2 kN/m² of snow this raises the hogging moment at the middle of the short bay by a third.

**Snow as mass in an earthquake.** Where the flat roof snow is above 1.5 kN/m², KDS 41 17 00, 7.2.1 counts 20 % of it as weight of the building. The form adds it to the roof mass and keeps it out of the dead load. A model file for the command line has to hold it: see [mass and permanent mass](time-history.md#mass-and-permanent-mass). The page says so when it is missing.

**Not included.** Snow that drifts against a parapet, a stair tower or a higher building (4.6), overhanging eaves (4.6.4), sloped roofs (4.4 and the shape factors of 4.5), water that ponds on the roof (4.7.2), and rain as a load of its own. The clauses were read from the same third-party copy as those of the combinations.

**Verification.** The snow is solved as a load case of its own and has to balance on every story like the other loads. The tests work out seven roofs by hand and rebuild every combination with snow from the values of the CSV file.

### The dead load, placed twice

A frame analysis can put the dead load on a building in two ways, and the two do not give the same member forces.

**In one step, on the finished frame.** A column that carries more load for its size shortens more than its neighbours. The beams that join it to them are bent by the difference, and every story adds to that difference up the building. Load moves from the heavily loaded column to its neighbours, and the hogging moment of the beams moves the same way.

**Floor by floor, on the frame built so far.** A real building is levelled as each floor is cast, so the shortening that the floors below have already caused never reaches the new floor. Windforma follows that by placing the dead load of each floor on a frame that ends at that floor, and adding the results of all floors.

Neither is the whole truth. The weight of the structure arrives floor by floor, but finishes, partitions and cladding arrive when the frame already stands. The model holds one dead load per floor, the floor weight, and cannot tell the two shares apart. Both analyses are linear, so whatever the shares are, the elastic force lies between the two results. Windforma therefore takes **the worse of the two for every force in every combination**: the larger dead load force where it adds to the result, the smaller where it relieves it. The live loads and the wind act on the finished frame only.

In the frame along x = −3 m of the bundled tower, the dead load gives these hogging moments at the two ends of the beam between the edge column and the inner column:

| Story | At the edge column, in one step | floor by floor | At the inner column, in one step | floor by floor |
| --- | --- | --- | --- | --- |
| L01 | 193 kN·m | 183 kN·m | 185 kN·m | 187 kN·m |
| L05 | 258 kN·m | 225 kN·m | 119 kN·m | 139 kN·m |
| L09 | 289 kN·m | 189 kN·m | 90 kN·m | 177 kN·m |

The inner column of the first story carries 4,421 kN in one step and 4,944 kN floor by floor; a corner column 1,584 kN and 1,423 kN. In the ninth story the one-step analysis leaves the inner end of the beam with half the moment of the other analysis, and gives the edge end half as much again. The combinations use 289 kN·m at the edge column, 177 kN·m at the inner column, 4,944 kN for the inner column and 1,584 kN for the corner column, and the smaller value of each pair where the dead load helps, as it does against uplift.

Both analyses are in the record and in `load-combinations.csv`, as `dead` and `dead_staged`. The tests build the floor-by-floor result a second way, from separate building models that each end one floor higher, added member by member, and both analyses have to balance the weight above every story.

Creep and shrinkage of concrete columns go on for years and move force between the members again; so do the shores that hold a fresh floor on the floors below. Neither analysis holds them. For a tall concrete building where they matter, a construction stage analysis with time-dependent material properties stays with you.

![Member forces with gravity loads of the bundled tower: the reading, the loads, the combinations and the largest combined forces of every story](images/workspace-wind-combinations.jpg)

### The bundled example

The bundled tower uses a live load of 2.5 kN/m², a roof live load of 1.0 kN/m² and a multiplier of 2.0. All three are example values that show the calculation; the multiplier is not a recommendation. The floors weigh 13.83 kN/m² (11.32 kN/m² on the roof) and the live load factor drops to 0.5. The wind blows from 45°, and the axial forces of three first-story columns are, compression negative:

| Column | D in one step | D floor by floor | L | L<sub>r</sub> | W | Governing compression |
| --- | --- | --- | --- | --- | --- | --- |
| Corner pushed down, x = −9 m, y = −6.5 m | −1,584 kN | −1,423 kN | −261 kN | −12 kN | −379 kN | (1.7-4): 1.2 × 1,584 + 379 + 0.5 × 261 + 0.5 × 12 = 2,416 kN |
| Corner lifted, x = 3 m, y = 6.5 m | −1,584 kN | −1,423 kN | −261 kN | −12 kN | +371 kN | (1.7-2): 1.2 × 1,584 + 1.6 × 261 + 0.5 × 12 = 2,324 kN |
| Centre, x = −3 m, y = 0 | −4,421 kN | −4,944 kN | −737 kN | −30 kN | +9 kN | (1.7-2): 1.2 × 4,944 + 1.6 × 737 + 0.5 × 30 = 7,127 kN |

The wind pushes one corner column down, and there (1.7-4) passes the gravity combination by 4 %. Under 0.9D + 1.0W the lifted corner keeps 0.9 × 1,423 − 371 = 910 kN of compression, with the lighter of its two dead loads, so no column of the example goes into tension. The frame feels the wind mostly in bending. In the first seven stories (1.7-4) gives the largest column moment, and in the first six the largest column shear and beam end moment; the gravity combinations set every largest value above that, and the column compression and the beam midspan moment and shear in every story. One beam end shows why the light combination matters. At the inner end of the edge beam along x = 3 m in the first story, the dead load gives −90.9 kN·m in one step and −92.8 kN·m floor by floor, and the wind +113.4 kN·m: (1.7-2) takes the larger dead load moment and gives −138 kN·m, and (1.7-6) takes the smaller and gives 0.9 × −90.9 + 113.4 = +32 kN·m. The moment at that end changes sign, so the beam needs reinforcement for both.

### Files and limits

`load-combinations.csv` on the result page, and `--format combinations-csv` from the command line, list every force of every column and beam: the dead, live, roof live and snow values with their sign, the largest and smallest value of each live load over all its arrangements (`live_largest`, `live_smallest`), the design wind value, the largest and smallest result of each combination, and the overall largest and smallest with the combination that gives them.

What the combinations do not include:

- **Gusts and resonance.** They enter only through your multiplier. Windforma does not compute a gust effect factor.
- **Other wind directions.** One analysis combines the wind of one CFD case. Run the other directions and give each member the worst of them.
- **Across-wind and torsional wind loads** from vortex shedding, which a mean field does not hold, and the minimum design wind loads of the wind load code.
- Earthquake, rain, drifting snow, earth pressure, temperature and construction loads, and the allowable stress combinations of 1.7.2. The earthquake combinations are part of the [seismic design values](time-history.md#member-forces-with-gravity-loads).
- Live loads on single panels, or on some floors and not on others for the columns; member P-δ and the P-Δ effect of the gravity loads, which are solved first-order.
- **Creep, shrinkage and shoring.** The dead load is the worse of [two elastic analyses](#the-dead-load-placed-twice), in one step and floor by floor. The slow shortening of concrete columns over the years and the shores that load the floors below a fresh one are not modelled.
- Member design, apart from the [reinforcement of concrete beams](#beam-reinforcement) and [concrete columns](#column-reinforcement). Steel members, connections and foundations stay with you.

The edition of KDS 41 12 00 was read from a copy of clause 1.7 that names no date: check the combinations against the edition you design to.

## Beam reinforcement

For a reinforced concrete frame, Windforma can go one step past the forces and size the steel of every beam for the load combinations above. Under **Beam and column reinforcement (optional)**, enter four values from your drawings or your specification:

| Entry | Meaning | Allowed |
| --- | --- | --- |
| Concrete strength f<sub>ck</sub> | Design compressive strength of the concrete | 18 to 90 MPa |
| Yield strength of the main bars f<sub>y</sub> | The bars along the beam that resist bending | up to 600 MPa |
| Yield strength of the stirrups f<sub>yt</sub> | The closed bars around the main bars that resist shear | up to 500 MPa |
| Concrete face to centre of the main bars | Cover + stirrup diameter + half a main bar. With 40 mm of cover, 10 mm stirrups and 25 mm bars it is about 63 mm | above 0, below half the beam depth |

All four go together, and they need the load combinations: without a live load and a wind load multiplier there is nothing to design for. The beam width and depth are those of the frame model.

The page then shows three values for every story, each the largest of that story with the combination that gives it:

- **Top steel**: the area of main bars that resists the moment stretching the top of the beam. It is largest at the columns.
- **Bottom steel**: the same for the moment stretching the bottom, largest near midspan.
- **Stirrups**: the area of all stirrup legs that cross the beam, per metre of beam.

A value is a required **area**. Turning it into bars is one more step, which stays with you: 2,057 mm² is five 25 mm bars (5 × 507 = 2,535 mm²), and 395 mm²/m is a two-legged 10 mm stirrup (2 × 71 = 142 mm²) every 300 mm, which gives 473 mm²/m.

![Beam reinforcement of the bundled tower: the reading, the largest top steel, bottom steel and stirrups of every story, and the values behind them](images/workspace-beam-design.jpg)

### What is checked

Every beam is checked at six places for bending, the top and the bottom at both column centre lines and at midspan, and at both ends for shear. The section is the rectangle of the model with one layer of tension steel at the effective depth d = depth − distance to the bar centre.

| Step | Rule | Clause |
| --- | --- | --- |
| Design forces | Largest sagging and hogging moment and largest shear of every load combination of the section above | KDS 41 12 00, 1.7.1 |
| Concrete in compression | Rectangular stress block: stress η · 0.85 f<sub>ck</sub> over a depth β<sub>1</sub> c, crushing strain ε<sub>cu</sub>. Up to 40 MPa: η = 1.0, β<sub>1</sub> = 0.80, ε<sub>cu</sub> = 0.0033 | KDS 14 20 20, 4.1.1 (8), Table 4.1-2 |
| Strength in bending | φM<sub>n</sub> = φ A<sub>s</sub> f<sub>y</sub> (d − β<sub>1</sub> c / 2) ≥ M<sub>u</sub>, with φ = 0.85 while the net tensile strain ε<sub>t</sub> of the steel is at least 0.005 (2.5 ε<sub>y</sub> for f<sub>y</sub> above 400 MPa) | KDS 14 20 10, 4.2.3; KDS 14 20 20, 4.1.2 (4) |
| Most steel | ε<sub>t</sub> may not fall below 0.004 (2 ε<sub>y</sub> for f<sub>y</sub> above 400 MPa). Between that and the limit above, φ falls towards 0.65 | KDS 14 20 20, 4.1.2 (5) |
| Least steel | Wherever a section needs tension steel, φM<sub>n</sub> ≥ 1.2 M<sub>cr</sub>, with M<sub>cr</sub> = 0.63 √f<sub>ck</sub> · b h² / 6. Waived where the steel is a third more than the analysis asks for | KDS 14 20 20, 4.2.2; KDS 14 20 30, Eq. (4.2-2), (4.2-3) |
| Shear carried by concrete | V<sub>c</sub> = (1/6) √f<sub>ck</sub> b d, with √f<sub>ck</sub> no more than 8.4 MPa | KDS 14 20 22, 4.1.1 (4), Eq. (4.2-1) |
| Stirrups | V<sub>s</sub> = V<sub>u</sub> / φ − V<sub>c</sub> with φ = 0.75, and A<sub>v</sub> / s = V<sub>s</sub> / (f<sub>yt</sub> d) | KDS 14 20 10, 4.2.3; KDS 14 20 22, Eq. (4.3-3) |
| Least stirrups | Where V<sub>u</sub> > ½ φV<sub>c</sub>: A<sub>v</sub> / s ≥ 0.0625 √f<sub>ck</sub> b / f<sub>yt</sub>, and at least 0.35 b / f<sub>yt</sub> | KDS 14 20 22, 4.3.3, Eq. (4.3-1) |
| Most stirrups | V<sub>s</sub> ≤ 0.2 (1 − f<sub>ck</sub> / 250) f<sub>ck</sub> b d | KDS 14 20 22, 4.3.4 (9) |
| Stirrup spacing | No more than d / 2 and 600 mm; half of that where V<sub>s</sub> > (√f<sub>ck</sub> / 3) b d | KDS 14 20 22, 4.3.2 |

A beam is reported as **too small** when tension steel alone cannot reach its moment without ε<sub>t</sub> falling below the limit, or when the stirrups would have to carry more than the code allows. Windforma does not add compression steel to rescue such a beam: make it deeper or wider, or raise the concrete strength, and run again. A beam with a clear span of no more than four times its depth is a **deep beam** by KDS 14 20 20, 4.2.4. It is flagged, because the code designs it another way and its values here are not a design.

Three choices in this table are Windforma's, not the code's:

- **Between the rows of Table 4.1-2.** The table gives η, β<sub>1</sub> and ε<sub>cu</sub> at 40, 50, 60, 70, 80 and 90 MPa. For a strength between two rows Windforma interpolates on a straight line.
- **Between the two strain limits.** The code says that φ rises from 0.65 to 0.85 between the compression-controlled and the tension-controlled limit. Windforma takes that rise as a straight line in ε<sub>t</sub>.
- **The waiver of the least steel.** Windforma uses the "third more" rule for a beam only where that needs less steel than 1.2 M<sub>cr</sub> at every one of its six checked places. Elsewhere every place that needs steel gets at least 1.2 M<sub>cr</sub>.

### The beams of the bundled example

The bundled tower uses f<sub>ck</sub> = 40 MPa, f<sub>y</sub> = f<sub>yt</sub> = 400 MPa and 65 mm to the bar centre: example values, chosen so that the modulus of elasticity of that concrete by KDS 14 20 10 Eq. (4.3-2), 8,500 × (40 + 4)<sup>1/3</sup> = 30.0 GPa, is the 30 GPa of the frame model. The beams are 400 × 700 mm, so d = 635 mm.

With a concrete strength the frame model is checked as in the [earthquake analyses](time-history.md#conditions-that-are-checked): a floor lighter than its own beams and columns and a modulus more than 1.5 times that of the concrete are refused, and a modulus more than 10 % away from Eq. (4.3-2) or a floor of doubtful weight is named above the results.

The most top steel of the building is in the ninth story, on the frame along x = −3 m at the edge column, under (1.7-2):

| Step | Value |
| --- | --- |
| Design moment | M<sub>u</sub> = 423.0 kN·m |
| M<sub>u</sub> / (φ b d²) | 423.0 × 10⁶ / (0.85 × 400 × 635²) = 3.086 MPa |
| Steel ratio | ρ = (34 / 400) × (1 − √(1 − 2 × 3.086 / 34)) = 0.00810, with 0.85 f<sub>ck</sub> = 34 MPa |
| Top steel | A<sub>s</sub> = 0.00810 × 400 × 635 = **2,057 mm²** |
| Depth of the stress block | a = 2,057 × 400 / (34 × 400) = 60.5 mm, so c = a / 0.8 = 75.6 mm |
| Net tensile strain | ε<sub>t</sub> = 0.0033 × (635 − 75.6) / 75.6 = 0.0244, above 0.005, so φ = 0.85 holds |
| Check | φM<sub>n</sub> = 0.85 × 2,057 × 400 × (635 − 60.5 / 2) = 423.0 kN·m |

At the same end the shear is V<sub>u</sub> = 259.9 kN. The concrete carries V<sub>c</sub> = (√40 / 6) × 400 × 635 = 267.7 kN, so φV<sub>c</sub> = 200.8 kN and the stirrups must carry V<sub>s</sub> = 259.9 / 0.75 − 267.7 = 78.8 kN. That needs 78,800 / (400 × 635) = 0.310 mm²/mm, or 310 mm²/m. The least stirrups are 0.0625 × √40 × 400 / 400 = 0.395 mm²/mm, or **395 mm²/m**, so the minimum governs, here and at every other beam end of the example.

Of the 720 places checked for bending, 318 need no steel from the analysis, 180 are sized by their moment and 222 by the least steel: M<sub>cr</sub> = 0.63 × √40 × 400 × 700² / 6 = 130.2 kN·m, so 1.2 M<sub>cr</sub> = 156.2 kN·m and 736 mm². Forty-two beam ends get bottom steel at a column, where the moment is usually hogging, because the wind reverses it under 0.9D + 1.0W. The largest such moment is 85.8 kN·m, so the least steel covers all forty-two. Of the 240 beam ends, 62 need no stirrups and 178 the minimum. No beam is too small and none is deep.

### Beams at columns that sway

When the wind or an earthquake pushes a story sideways, the weight above it stands on leaning columns and bends them further. The [column reinforcement](#column-reinforcement) raises the end moments of those columns. The columns and the beams of a joint hold each other in balance, so what the columns gain the beams have to carry: KDS 14 20 20, 4.4.7 (5) asks for beams designed for the raised end moments. Windforma does this for every beam design, whether or not you also size the columns.

| Step | Rule | Clause |
| --- | --- | --- |
| Which stories | The stability index Q of the story, with the largest weight of each load combination that contains wind or an earthquake, passes 0.05 and the column is slender | KDS 14 20 20, 4.4.5 (3) and 4.4.1 |
| How much | The wind or earthquake moment at the end of each column × (δ<sub>s</sub> − 1), with δ<sub>s</sub> = 1 / (1 − Q) | Eq. (4.4-13) |
| At the joint | Added up over the column below and the column above, along the direction of the beam | 4.4.7 (5) |
| Which beam | The beams that meet at the joint in that direction share it by their stiffness. All beams have the same section, so by 1 / span. An edge column has one beam, which takes all of it | Windforma's choice: the code does not say |
| Shear and midspan | The added end moments bend the beam into an S. The shear that belongs to them, their sum over the span, is added, and at midspan half their difference | Statics |

In the bundled tower the second to the fifth story sway, with Q up to 0.069 and δ<sub>s</sub> up to 1.07. The beams of the first five stories gain up to 10.0 kN·m, and the top steel of the second story grows from 1,835 to 1,872 mm². From the sixth story up nothing changes.

The other raise of a slender column, δ<sub>ns</sub>, acts between its ends and is not given to the beams. The moments and shears of the beam design can therefore be larger than those of `load-combinations.csv`, which holds the forces before any raise. `beam-design.csv` gives the part that was added in its column `sway_raise`.

If δ<sub>s</sub> would pass 1.4, or Q reaches 1, the page names the story. The beams are then sized with 1.4 and the result is no design: make the columns stiffer first.

**How good is it?** The tests load the cracked frame of the bundled response spectrum analysis in OpenSees with its weight and a sideways push, once with and once without the P-Δ effect. In the first five stories the second-order analysis raises the sideways beam moments by 5 to 7 %. With every story raised, the moments and shears of Windforma lie within 1.5 % of it there, so the formula holds. The design follows the code and leaves out stories with Q up to 0.05. That costs accuracy just below the limit: the sideways moments are up to 2 % smaller than those of the second-order analysis in the fifth story and up to 5 % smaller in the sixth. Where that matters to you, include P-Δ in the [seismic analysis](time-history.md#gravity-and-the-p-δ-effect); the wind analysis has no such option.

### The dead load in the beams

The combinations take the dead load as the worse of [two analyses](#the-dead-load-placed-twice), in one step on the finished frame and floor by floor as the building goes up. That matters most for the top steel at the columns of the upper stories. In the ninth story of the frame along x = −3 m, the dead load moment at the edge column is 289 kN·m in one step and 189 kN·m floor by floor, and at the inner column 90 kN·m and 177 kN·m. The steel at the edge column is sized for the first analysis and the steel at the inner column for the second, so the two ends together hold more steel than either analysis alone would ask for.

### Beam file and limits

`beam-design.csv` on the result page, and `--format beams-csv` from the command line, list eight rows for every beam: the top and the bottom at the start, the end and midspan, and the shear at both ends. Each row gives the demand with its combination, the part of it that [sway adds](#beams-at-columns-that-sway), the design value and the rule that set it (`strength`, `cracking_moment`, `one_third_more`, `minimum` or `none`; a seismic analysis of an intermediate moment frame adds [two more](time-history.md#beam-reinforcement)), the required steel in mm² or mm²/m, the steel ratio, the net tensile strain, the strength reduction factor, the largest stirrup spacing, and whether the section is adequate and the beam is deep.

What the beam design does not include:

- **The slab.** The section is the bare rectangle. That is the safe side for the bottom steel, where a slab would help in compression. It is not for the least steel at the columns: a slab cast with the beam raises M<sub>cr</sub> where the slab is stretched, so check the minimum there against the real section.
- **The column face.** Moments are taken at the column centre lines and shears at the ends of the span. The code allows the moment at the face (KDS 14 20 10, 4.3.7) and the shear a distance d from it (KDS 14 20 22, 4.1.1 (5)); both are smaller.
- **Compression steel**, more than one layer of bars, and sections that are not rectangles.
- **Bars.** Their number, size and spacing follow in the [bar arrangement](#bar-arrangement). The skin steel of beams deeper than 900 mm is not worked out.
- **Serviceability.** Deflection and crack width.
- **Torsion.** The largest sagging moment where it lies to one side of midspan is not in this table; the [bar arrangement](#bar-arrangement) covers it.
- **Seismic detailing.** This analysis has wind and gravity only. A response spectrum analysis or a suite of records sizes the beams for the earthquake, with the [beam rules of KDS 14 20 80 for an intermediate moment frame](time-history.md#beam-reinforcement).
- **Slabs and foundations.** Columns have a [design of their own](#column-reinforcement), and the joints a [check](#beam-column-joints).
- Everything the [load combinations](#files-and-limits) leave out: other wind directions, and the creep and shrinkage of the columns.

The clauses were read from an online copy of the design standards kept by a third party, not from the official publisher: KDS 14 20 01 (2022), KDS 14 20 10 (2021), KDS 14 20 20 (2022), KDS 14 20 22 (2022) and KDS 14 20 30 (2021), by the years that copy gives. Check the rules against the edition you design to. The result is a check of required steel areas for one wind direction. It is not a set of drawings, and a licensed engineer has to review it before anything is built from it.

## Column reinforcement

With one more entry Windforma also sizes the columns. Under **Beam and column reinforcement (optional)**, below the four values of the beams, enter **how many main bars stand along each face** of a column, corners included: 4 gives twelve bars in all, 2 gives one in each corner. The strengths and the distance to the bar centre are those of the beams, so a column design always comes with a beam design. The column sizes are those of the frame model.

A column is harder to judge than a beam. It is pressed by the weight above it and bent by the beams in two plan directions at once, and how much bending it can take depends on how hard it is pressed. A little compression helps, a lot of it hurts. For every story the page gives:

- **Main bars**: the least total area of the upright bars with which every column carries its axial force and both bending moments together. No column gets less than 1 % of its section, and where that is enough the page shows how much of the strength is used.
- **Ties**: the area of the legs of the closed bars that cross the column in one direction, per metre of height. They carry shear.
- **Stability index Q**: how much the weight of the building pushes a leaning story further over. Above 0.05 the story counts as one that sways.
- **Slenderness**: k·l<sub>u</sub>/r, the free height of the column measured by its thickness. Above 22 the column bends enough under its own load for the moments to be raised.
- **Moments**: the largest factor by which the moments of a slender column were raised.

![Column reinforcement of the bundled response spectrum analysis: the reading, the main bars, ties, stability index, slenderness and raised moments of every story, and the values behind them](images/workspace-column-design.jpg)

### How the columns are sized

Every column is checked at its top and its bottom, at the beam centre lines. For each load combination Windforma goes through the dead load of both analyses, each live load present and absent, and the wind present and absent, and takes the axial force and the two moments **of the same loading**. The largest axial force and the largest moment of a column rarely come together, and the smallest compression is often the worse case, so the largest values of the combination table are not mixed.

| Step | Rule | Clause |
| --- | --- | --- |
| Bending and axial force | Equilibrium and strain compatibility of the whole section with a neutral axis at any angle, ε<sub>cu</sub> and the rectangular stress block of the beams, every bar at its own strain | KDS 14 20 20, 4.1.1 and 4.5 (3) |
| Strength reduction | φ = 0.65 for a tied column in compression, rising to 0.85 once the outermost bar is tension-controlled | KDS 14 20 10, 4.2.3 |
| Largest axial force | φP<sub>n,max</sub> = 0.80 φ [0.85 f<sub>ck</sub> (A<sub>g</sub> − A<sub>st</sub>) + f<sub>y</sub> A<sub>st</sub>] | KDS 14 20 20, Eq. (4.1-17) |
| Least and most steel | 1 % and 8 % of the section. Columns above 4 % are counted, because lap splices are not allowed there | KDS 14 20 20, 4.3.2 (1) |
| Does the story sway | Q = ΣP<sub>u</sub> Δ<sub>o</sub> / (V<sub>u</sub> l<sub>c</sub>). OpenSees solves the frame once more along X and along Y with 0.7 I<sub>g</sub> for the columns, 0.35 I<sub>g</sub> for the beams and E<sub>c</sub> of the concrete, under story forces in proportion to mass times height. Q ≤ 0.05 does not sway | KDS 14 20 20, Eq. (4.4-3) and 4.4.4 (2) |
| Slenderness | l<sub>u</sub> is the story height less the beam depth and r = 0.3 h. k = 1.0 where the story does not sway; where it does, k comes from the usual alignment equation with the cracked stiffnesses and a restraint ratio of 1.0 at the fixed base. Up to 22 nothing is raised | KDS 14 20 20, 4.4.1 |
| Raised for sway | The moments of the wind or the earthquake × δ<sub>s</sub> = 1 / (1 − Q) | KDS 14 20 20, Eq. (4.4-13) |
| Raised for the column itself | The larger end moment × δ<sub>ns</sub> = 1 / (1 − P<sub>u</sub> / 0.75 P<sub>c</sub>), with P<sub>c</sub> = π² EI / l<sub>u</sub>² and EI = 0.4 E<sub>c</sub> I<sub>g</sub> / (1 + β<sub>dns</sub>). The moment is at least P<sub>u</sub> (15 + 0.03 h) mm, about one axis at a time | KDS 14 20 20, Eq. (4.4-5) to (4.4-11) |
| Limit | A column whose moments would be raised by more than 1.4 is reported as too small | KDS 14 20 20, 4.4.2 (2) |
| Shear in the concrete | V<sub>c</sub> = (1 + N<sub>u</sub> / 14 A<sub>g</sub>) √f<sub>ck</sub> b<sub>w</sub> d / 6 in compression, (1 + N<sub>u</sub> / 3.5 A<sub>g</sub>) with N<sub>u</sub> negative in tension. d reaches the centre of the bars in the far half of the section | KDS 14 20 22, Eq. (4.2-2) and (4.2-6) |
| Ties for shear | The stirrup rules of the beams | KDS 14 20 22, 4.3 |
| Tie spacing | Stated on the page: at most 16 main bar diameters, 48 tie diameters and half the smaller column width, which need not go below 200 mm | KDS 41 20 00, 4.3.1 |

Where the code leaves room, Windforma takes the safe reading:

- The two end moments are taken as bending the column into a single curve, the worst shape. The slenderness limit is then 22 and C<sub>m</sub> = 1.0 for every column.
- For an earthquake analysis with P-Δ, the second-order effect is in the forces already and is counted again by δ<sub>s</sub>.
- The concrete that the bars replace is taken off the force of every bar in compression, also of a bar outside the stress block.

### The columns of the bundled example

The columns are 700 × 700 mm with 4 bars along each face, twelve in all, 65 mm to the bar centre. None of the 90 needs more than the least steel, 4,900 mm². The hardest-worked is the inner column of the first story under 1.2D + 1.6L + 0.5L<sub>r</sub>, which carries 7,127 kN and no moment: φP<sub>n,max</sub> = 0.80 × 0.65 × [0.85 × 40 × (490,000 − 4,900) + 400 × 4,900] = 9,596 kN, so it uses 74 %.

In the second story the factored weight gives Q = 0.076 along Y with the cracked stiffnesses, so the story sways. The inner column has beams on both sides, so k = 2.35 and k·l<sub>u</sub>/r = 2.35 × 3,300 / 210 = 36.9; an edge column with a beam on one side only has k = 3.19 and 50.2. Both are above 22. The sway moments are raised by 1 / (1 − 0.076) = 1.08 and all moments of the inner column by another 1.08, 1.17 together. In the first story Q = 0.042 and nothing is raised. In the wind analysis no column needs ties for shear.

The beams of a story that sways carry the raised end moments of its columns: [Beams at columns that sway](#beams-at-columns-that-sway).

### Column file and limits

`column-design.csv` on the result page, and `--format columns-csv` from the command line, list three rows for every column: axial force with bending, and the shear along X and along Y. Each row gives the load combination, the axial force, the moments before and after they are raised, the rule that set the value (`minimum`, `strength`, `axial_limit` or `none`), the required steel in mm² or mm²/m, the share of the strength used, the net tensile strain, the strength reduction factor, the effective length factors, slenderness and magnification factors, and whether the column is adequate and stable. A moment **along X** bends the column in the direction of X.

What the column design does not include:

- **Bars.** Their size, whether they fit and their lap lengths follow in the [bar arrangement](#bar-arrangement). All bars are equal and evenly spaced.
- **Torsion.** The [joints](#beam-column-joints) between beams and columns have a check of their own.
- **Shear in both directions at once.** X and Y are checked one at a time.
- **Round, hollow and spirally tied columns**, and columns with openings beside them.
- Everything the load combinations and the [beam design](#beam-file-and-limits) leave out.

The clauses come from the same third-party copy as those of the beams, with KDS 41 20 00 (2024) for the spacing of the ties. A licensed engineer has to review the result before anything is built from it.

## Beam-column joints

A joint is the block of concrete where a column and its beams cross. When the building sways, the bars of the beams pull the top of that block one way and its bottom the other way, and the concrete between them can crack from corner to corner. A joint that fails takes the column with it, and it is the hardest part of a frame to repair.

Every beam design therefore comes with a check of all its joints; there is nothing more to enter. The page draws the hardest-worked joint with the forces on it and gives for every story:

- **Joint shear used**: the force across the joint as a share of what the joint can carry. Above 100 % the column has to grow.
- **Room for more beam steel**: how many mm² may still be added to the beams at the joint before it is full. This check knows only the required steel, and every bar beyond it pulls harder; the [bar arrangement](#bar-arrangement) checks the joints again with real bars. It is one amount for the top and the bottom bars together. Compare it with all the steel you add, slab bars beside the beam included.
- **Columns ÷ beams**, for an earthquake analysis of an intermediate moment frame with a column design: the bending strengths of the columns at a joint against those of its beams. See [Columns stronger than beams](time-history.md#beam-column-joints).

![Joint check of the bundled response spectrum analysis: a drawing of the hardest-worked joint with the pull of the beam bars and the shear of the column, the joint shear used, the room for more beam steel and the column to beam strength ratio of every story, and the rules for ties and hooks](images/workspace-joint-design.jpg)

### How the joints are checked

There is one joint on top of every column, and the X and the Y direction are checked one at a time.

| Step | Rule | Source |
| --- | --- | --- |
| Steel at the joint | Top: the largest required top steel of the beam ends that meet there. Bottom: the largest of their required bottom steel and a quarter of the bottom steel at midspan, which has to run into the support | KDS 14 20 52, 4.4.2 (1) for the quarter |
| Pull of the bars | Steel × f<sub>y</sub> for wind and for an ordinary moment frame, steel × 1.25 f<sub>y</sub> for an intermediate one | Windforma's choice; see below |
| Joint shear | V<sub>j</sub> = ΣT − ΣM / H. With beams on both sides ΣT is the top steel of one and the bottom steel of the other; with a beam on one side it is the larger of its two faces. M = T (d − a/2). H reaches from the middle of the story below to the middle of the story above | Equilibrium, not a formula of the code |
| Near the roof | Nothing is taken off V<sub>j</sub> at the roof. At the floor below it, half of ΣM / H at inner joints and nothing at edge joints, because the columns there do not bend to zero moment at mid-height | Windforma's choice, on the safe side |
| Strength | φV<sub>n</sub> = 0.75 × 1.7, 1.25 or 1.0 × √f<sub>ck</sub> A<sub>j</sub>. The first is for beams on all four faces, the second for three or for two opposite faces, the third for the rest. A face counts when the beam covers three quarters of its width. √f<sub>ck</sub> is held to 8.4 MPa | KDS 14 20 80, 4.6.3; φ from KDS 14 20 10, 4.2.3 (2) |
| Joint area | The column depth along the beam × the column width, but no more than the beam width plus that depth | KDS 14 20 80, 1.5 |
| Ties in the joint | At least the least stirrup area of a section as wide as the column | KDS 14 20 22, 4.10 (2) |
| Spacing of those ties | That of the column: 16 main bar diameters, 48 tie diameters and half the smaller column width, which need not go below 200 mm | KDS 41 20 00, 4.3.2 (1) |
| Hooked beam bars | The largest bar whose 90° hook fits into an edge column with the bar centre at its far side: l<sub>dh</sub> = 0.24 f<sub>y</sub> d<sub>b</sub> / √f<sub>ck</sub>, at least 8 d<sub>b</sub> and 150 mm | KDS 14 20 52, 4.1.5 |

**What the check does not prove.** The code gives no joint strength for a frame under wind, nor for an ordinary or an intermediate moment frame. The strength above is written for special moment frames, whose joints also carry far more hoops, often 5 to 10 times the least area that Windforma states. For wind, KDS 14 20 22, 4.10 (1) asks for column ties designed for the shear from the moments passed on at a joint and gives neither a formula nor a strength. Windforma does not size the ties for it; it checks the concrete of the joint and states the least ties. Read the result as a first check: a joint that fails it needs a larger column, a joint that passes it still needs an engineer's eye.

A joint is **not checked**, and never counts as passed, when

- a beam that meets there is too small, so its steel is not known,
- a story next to it sways beyond the limit of the [column design](#how-the-columns-are-sized), so the beam steel is too low, or
- the beams are as deep as a story is high.

### The joints of the bundled example

All 90 joints of the tower carry their shear. The hardest-worked is an edge joint in the ninth story, along Y, with a beam on one side: 2,057 mm² of top steel × 400 MPa = 823 kN. The story is the one below the roof story, so nothing is taken off. The beams are 400 mm wide on a 700 mm column, 57 %, so no face counts and φV<sub>n</sub> = 0.75 × 1.0 × √40 × 700 × 700 = 2,324 kN. The joint uses 35 %, and there is room for (2,324 − 823) / 400 MPa = 3,753 mm² more steel. The ties need 692 mm²/m in each direction, no further apart than 350 mm, and hooked beam bars up to D35 fit into the edge columns: 530 of 615 mm.

**Verification.** The check **Joint design strength** works the shear of every joint out a second time from the free body of its upper half, with the depth of the compressed concrete found by bisection. The two agree within 2 × 10<sup>−16</sup> of the bar force. The tests rebuild every joint of the three bundled records from the beam designs alone, and add steel within the stated room at random to confirm that it never overloads a joint. In elastic frames the mid-height assumption changes the shear by up to about 5 %.

### Joint file and limits

`joint-design.csv` on the result page, and `--format joints-csv` from the command line, list two rows for every joint, along X and along Y: the beams that meet there, the steel at the top and the bottom, the force and moment of the bars, the part of the column shear that is taken off, the joint shear, the faces that count, the joint area, the design strength, the share used, the steel that may be added, the least ties, whether the joint is adequate, and the reason when it was not checked.

What the joint check does not include:

- **Slab bars** beside the beam. Compare them with the room for more beam steel. The joints are checked again with the bars of the [bar arrangement](#bar-arrangement).
- **Ties sized for the joint shear.** The ties are the least amount only. Their size and the inner ties that hold the column bars follow in the bar arrangement.
- **Joints at the foundation.** Column bases are fixed in the model. If the foundation can turn, the shear at the first floor can be 10 to 15 % higher.
- **Shear along X and Y at once**, and beams set off the column centre.
- **Beams wider than the column.** The page says so where it happens; bars outside the column core are not covered.
- Everything the [beam design](#beam-file-and-limits) and the [column design](#column-file-and-limits) leave out.

The clauses come from the same third-party copy as those above, with KDS 14 20 52 (2024), KDS 14 20 50 (2022) and KDS 14 20 80 (2021). A licensed engineer has to review the result before anything is built from it.

## Bar arrangement

The sections above end in square millimetres. A building site needs bars: how many, how thick, in how many layers, and how far apart the stirrups and ties stand. Every beam design now ends with that step, and there is nothing more to enter. **4-D25** means four bars of size D25, about 25 mm thick; **D10 @ 150** means D10 stirrups every 150 mm.

![Bar arrangement of the bundled response spectrum analysis: beam and column cross-sections to scale with their bars, stirrups and ties, a side view of where the beam bars end, the bars and lengths of every story, and the anchorage and lap lengths](images/workspace-bar-layout.jpg)

The page draws the beam with the most bars and its column to scale, says in one paragraph what was chosen, or what to change if nothing works, and lists the bars of every story. The strength of every section is then worked out again from the bars as placed, in their real layers, and the [joints](#beam-column-joints) are checked again, because real bars are always a little more than the required area and pull harder.

You can choose the size of the beam bars, the column bars and the stirrups and ties yourself. Left alone, Windforma takes the thinnest beam bar that keeps every beam in one layer, or the one that needs a second layer in the fewest places, and only sizes with enough cover whose hook fits into the edge columns; for the columns of a story the thinnest bar that covers their largest required steel; and for stirrups and ties the thinnest that need not stand closer than 100 mm.

### How the bars are placed

| Step | Rule | Source |
| --- | --- | --- |
| Cover | 40 mm to the stirrup or tie, 30 mm from f<sub>ck</sub> 40 MPa, for members indoors. What is left of your distance to the bar centre has to reach it | KDS 14 20 50, 4.3.1 |
| Gap between beam bars | At least 25 mm, one bar diameter and 4/3 of the largest stone, taken as 25 mm. Corner bars stand clear of the bend of the stirrup | KDS 14 20 50, 4.2.2 and 4.1.2; KDS 14 20 01, 3.1.1 |
| Layers | At most two, 25 mm apart | KDS 14 20 50, 4.2.2 (2) |
| Fine cracks | Bars in tension no further apart than the smaller of 375 × 280 / f<sub>s</sub> − 2.5 c<sub>c</sub> and 300 × 280 / f<sub>s</sub>, with f<sub>s</sub> = ⅔ f<sub>y</sub> in a dry room | KDS 14 20 20, 4.2.3 (4) |
| Bars that run on | A bar in every corner of the stirrups; a sixth of the top steel through midspan; a quarter of the bottom steel into the columns. The code asks this of edge beams; Windforma does it in all | KDS 14 20 50, 4.7.1; KDS 14 20 52, 4.4.2 (1) |
| Bars between the columns | Enough for the largest bending anywhere along the span, which an earthquake moves to one side of midspan | KDS 14 20 20, 4.1 |
| Beams in line | Equal bars on both sides of a column, so that they run through the joint | Windforma's choice |
| Strength | φM<sub>n</sub> of the bars in their layers has to reach the design moment. A second layer lies deeper in the section and works on a shorter lever, so sometimes one more bar is needed. The outer layer has to stretch to the least strain | KDS 14 20 20, 4.1 |
| Stirrups | Two legs, sized for the shear with the effective depth of the placed bars, rounded down to 25 mm. No further apart than half that depth, 16 main bar and 48 stirrup diameters | KDS 14 20 22, 4.3; KDS 14 20 50, 4.4.1 |
| Gap between column bars | At least 40 mm, 1.5 bar diameters and 4/3 of the largest stone | KDS 14 20 50, 4.2.2 (3) |
| Column ties | D10, or D13 around D35 bars. Every corner bar and every other bar is held by a tie, and every bar where the gap is 150 mm or more. No further apart than 16 main bar and 48 tie diameters and half the smaller column width | KDS 14 20 50, 4.4.2 (3); KDS 41 20 00, 4.3.1 |
| Straight anchorage | The shorter of the two methods, at least 300 mm; 1.3 times as long for top bars with more than 300 mm of concrete below them | KDS 14 20 52, 4.1.2 |
| Laps | 1.3 times that length in tension (class B). The shorter lap in compression is only for column bars that no loading pulls | KDS 14 20 52, 4.5 and 4.7 |

The sentence on the 150 mm gap between column bars can be read in two ways. Windforma follows the reading of the American code it comes from.

### Where the beam bars may end

Bending is largest at the columns and fades towards the middle, so the bars added at a column need not run through the whole beam. Windforma works the moments out along every beam, from the forces at its ends and the floor loads on it, for every load combination. It then finds how far each added bar has to reach, measured from the face of the column and rounded up to 50 mm. The page draws the beam with the most bars from the side and lists the longest lengths of every story.

| Rule | What Windforma does | Source |
| --- | --- | --- |
| No longer needed | The bars that go on have to carry the moment from here on, with the least steel of KDS 14 20 20, 4.2.2 | KDS 14 20 52, 4.4.1 |
| Run on | Past that point by the effective depth or 12 bar diameters, whichever is larger | 4.4.1 (2) |
| Held at the column | At least the straight anchorage length from the column face | 4.1.1 |
| Held beyond a cut | The bars that go on reach at least their anchorage length beyond the point where the first ones were no longer needed | 4.4.1 (3) |
| Half at a time | No more than half of the bars end at one place. The next ones end at least an effective depth further on, which is Windforma's choice: the code gives no distance | 4.4.1 (6) |
| Shear at the end of a bar | At most two thirds of the design shear strength, or three quarters where the bars that go on are twice what the moment needs. Otherwise the bar runs on until that holds or the bending changes sides | 4.4.1 (6) |
| Past the point of inflection | At least a third of the top bars reach beyond it by the effective depth, 12 bar diameters or a sixteenth of the clear span | 4.4.3 (3) |
| Bottom bars where the bending changes sides | Their anchorage length is at most M<sub>n</sub> / V<sub>u</sub> there; otherwise thinner bars are needed | 4.4.2 (3) |

Where added bars from both columns would leave a gap shorter than a lap, one more bar runs through instead. The second way of 4.4.1 (6), extra stirrups at the end of a bar, is not used. The shear is that of the load combinations, without the doubled earthquake load that sizes the stirrups.

The page also states the weight of the main bars of all beams with these lengths, and what it would be if every bar ran from column to column. Hooks, laps and waste come on top.

### Reinforcement drawings

The bars are then drawn, the way a reinforcement drawing shows them. The page starts with a plan that gives every beam and column a mark, such as B3 or C1. Select a mark to open its drawing:

- **A beam** from the side, with its columns, stirrups and bars. Above and below it every group of bars is drawn once more by itself, with how far it reaches from the face of the column. Bars run on into the next beam, or end in a hook at an edge column. Three sections show the bars at both ends and at midspan.
- **A column** from floor to floor, with the spacing of the ties, the ties in the joint and the lap, and a section.

![Reinforcement drawing of a beam of the bundled response spectrum analysis: the beam from the side with its stirrups, each group of main bars with its length, and three cross-sections](images/workspace-drawings.jpg)

Beams with the same bars in the same places, the same clear span and the same ends share one mark, also when one is the mirror image of the other; the plan then adds an R. The 120 beams of the tower come down to 14 marks. All beams of a mark get the longest bars and the closest stirrups that any of them needs. The new places where bars end are checked again against KDS 14 20 52, 4.4 for every beam of the mark, and moved further out where the shear asks for it. This makes the bars of the bundled examples at most 0.2 % heavier. `beam-cutoffs.csv` keeps the shorter lengths of every single beam.

The first stirrup and the first tie stand 50 mm from the face of the column, the floor or the beam. Laps of the column bars are drawn just above the floor, and in the middle of the height for an intermediate or special moment frame. Where no lap fits, the drawing asks for couplers. Tails of 90° hooks are 12 bar diameters long.

`reinforcement.dxf` on the result page, or `--format drawings-dxf` from the command line, holds all drawings for a CAD program: DXF release 12, in millimetres at full size, with layers for concrete, main bars, ties, dimensions and text. To print them with the report, tick **Include every drawing when printing this page**.

The drawings leave out laps of the beam bars, spacers, slab bars, foundation bars and clashes in the joints. The hooks of the column bars at the roof are drawn but not checked. A structural engineer has to check the drawings before anyone builds from them.

### The bars of the bundled example

The tower gets D25 bars in one layer everywhere: two to five at the top over the columns and two in all other places, with D10 stirrups every 300 mm. Its columns get 12-D25, 1.24 % of the section, with ties of four legs every 350 mm. With these bars the hardest-worked joint uses 44 % of its strength instead of 35 %. The added top bars reach 1,300 mm into the span, and 1,950 mm where two groups end one after the other. The main bars of the beams weigh 12.9 t, 12 % less than without ending any.

**Verification.** The check **Strength of the bars as placed** finds the strength of every beam section a second time with another solver and moments about the concrete block, integrates the columns again over the outline of the compressed concrete, and checks the joints from their free body. The largest relative difference in the bundled analyses is 3 × 10<sup>−13</sup>. The tests work every beam of the three bundled records out by hand formula, and the browser check rebuilds the arrangement rules, the stirrups and the page from the downloaded tables.

A second check, **Moments along the beams**, carries the moments from one end of every beam to midspan and to the other end in every load case, where they have to meet the solved values. The largest relative difference is 2 × 10<sup>−15</sup>. The tests compare the bars listed for every beam with the moments at 997 points along it.

### Bar files and limits

`beam-bars.csv` and `column-bars.csv` on the result page, and `--format beam-bars-csv` and `--format column-bars-csv` from the command line, list the bars of every member: size, number, layers, steel placed and required, effective depth, strength and share used, and the stirrups or ties with what set their spacing. `beam-cutoffs.csv`, or `--format beam-cutoffs-csv`, lists every group of beam bars with where it begins and ends. `reinforcement.dxf` holds the [drawings](#reinforcement-drawings).

What the arrangement does not include:

- **The position of each lap in the beams.** The page gives the lengths and says where laps belong.
- **Clashes** between beam bars, column bars and hooks in the joint.
- **Cover outdoors, in the ground, near the sea or for fire**, which has to be larger.
- **Skin bars** of beams deeper than 900 mm. The page says when they are needed.
- **Slab bars, torsion bars, column starter bars and foundations.**
- **The extra anchorage conditions for steel above 550 MPa** (KDS 14 20 52, 4.1.2 (5)). The page says so where they apply.
- **Column bars at every loading.** A column is judged at the loading that set its required steel.
- Everything the designs above leave out.

Bar diameters and areas are the nominal values of KS D 3504. The clauses come from the same third-party copy as those above. This is a first arrangement for a structural engineer to check, not a construction drawing.

## Command line

```sh
windforma analyze-frame \
  --case runs/my-tower --loads story-loads.csv \
  --schedule node-schedule.csv --model frame-model.json \
  --drift-limit-pct 0.25 > frame-response.json
```

Run `windforma analyze-frame --live-load 2.5 --roof-live-load 1 --wind-load-multiplier 2 --concrete-strength 40 --rebar-yield 400 --bar-centre 65 --column-bars 4` to reproduce the bundled tower; without the last option it leaves the columns out, without the last four it runs the same frame without any member design, and without all seven without load combinations. `--live-load` and `--wind-load-multiplier` go together, `--roof-live-load` defaults to zero and `--parking-or-assembly` keeps the factor of L at 1.0. `--ground-snow 3 --importance 1` adds the [snow](#snow-on-the-roof), with `--snow-exposure` and `--unheated` where they apply. `--concrete-strength`, `--rebar-yield` and `--bar-centre` go together and need the load combinations; `--stirrup-yield` defaults to the yield strength of the main bars, and has to be given when that is above 500 MPa. `--format history-csv` writes floor histories, `--format member-csv` writes the end forces of every column and beam, `--format drawings-dxf` writes the reinforcement drawings, `--format combinations-csv` writes their load combinations, `--format beams-csv` the required reinforcement of every beam, `--format columns-csv` that of every column `--format joints-csv` the check of every beam-column joint, `--format beam-bars-csv` and `--format column-bars-csv` the bars placed in them, and `--format beam-cutoffs-csv` where the beam bars end. `--beam-bar`, `--column-bar` (D16 to D35) and `--tie-bar` (D10 to D16) set the bar sizes that Windforma otherwise chooses. `--column-bars`, from 2 to 12, needs the options of the beam design. `--require-within-limit` exits with status 2 when a story exceeds the drift limit. The workspace stores the command output unchanged, so both routes give byte-identical records for the same inputs on the same computer. Between computers the last digits can differ, and each analysis repeats its checks wherever it runs.

## Assumptions and limits

- Linear elastic prismatic members, rigid floor diaphragms and fixed column bases.
- Gravity load enters only the [load combinations](#member-forces-with-gravity-loads); the wind response itself is solved without it. No second-order (P-Δ) effects, cracking or foundation flexibility. The [earthquake time history](time-history.md#gravity-and-the-p-δ-effect) can include P-Δ.
- One steady CFD field supplies the loads. The ramp-and-hold history shows how the frame responds to that load pattern; it is not a gust or resonant wind-load assessment.
- Rectangular solid sections on a regular grid. Walls, braces, setbacks and irregular framing are not modelled.
