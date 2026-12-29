---
title: Time history analysis
---

# Earthquake and gust time histories

A time history follows a building through an event, step by step. Windforma shakes a rigid-floor OpenSees moment frame with a recorded ground acceleration, or lets verified CFD story loads rise and fall with a wind speed record. Every run is solved three ways and reports how closely they agree.

**Scope.** The frame is linear elastic. An earthquake run can carry the weight of the building on its columns, the P-Δ effect, and can take several records in one go and report the mean or the largest response that design codes ask for. Without any record, a [response spectrum analysis](#response-spectrum-analysis) gives the peak response to a design spectrum. Use the result to understand elastic dynamic response and to compare design options. It is not a nonlinear seismic assessment or a code wind-load procedure. [Assumptions and limits](#assumptions-and-limits)

![A ten-story frame in a synthetic earthquake with its drift profile and verification status](images/workspace-time-history.jpg)

## Run your first earthquake in the workspace

1. Start the workspace with `windforma app` or `windforma workspace --root runs`, then choose **Time history** in the sidebar.
2. Choose **Open the solved example** to see a finished ten-story analysis, or stay on the form.
3. Leave the defaults and choose **Run analysis**. A 24 s record of a ten-story frame takes a few seconds. A sheet names the step OpenSees is working on and counts the time steps of the analysis as they are solved.
4. Read **What the result says**, then press play in the 3D view. Click any history chart to move the building to that instant.

![The five-step earthquake form: building, frame, weight of the floors, ground motion, then damping, gravity and check](images/workspace-time-history-setup.jpg)

The form has five steps.

| Step | What you enter | Plain meaning |
| --- | --- | --- |
| 1 · Building | Stories and story height | |
| 2 · Frame | Bays and bay widths in X and Y, column and beam sizes, Young's modulus | Columns stand at every grid crossing. Leave Young's modulus empty for the value of KDS 14 20 10, Eq. (4.3-2) for the concrete strength you enter, 30 GPa without one, or 205 GPa for a steel system |
| 3 · Weight of the floors | Slab thickness, finishes, partition walls, outer walls; or the mass of a floor if you know it | Windforma adds the beams and columns and shows the weight of a floor while you type. [What a floor weighs](#what-a-floor-weighs) |
| 4 · Ground motion | The built-in sample, the built-in suite of seven records, your own records or no record at all, a scale factor per direction and, for several records, whether each also runs with X and Y exchanged. Optional: a design spectrum, and the structural system and seismic class for KDS design values | A scale factor multiplies the record. Clear it to leave that direction out. Several records run as a [suite](#run-a-suite-of-records). **No record: design spectrum only** runs a [response spectrum analysis](#response-spectrum-analysis). A suite and a response spectrum analysis can state [design values](#design-values-to-kds-41-17-002022) |
| 5 · Damping, gravity and check | Damping in percent of critical, whether the weight of the building acts on the columns, optionally a limit of your own on the elastic story drift | 5 % is the usual assumption for concrete frames in earthquakes and 2 % for steel. [Gravity and the P-Δ effect](#gravity-and-the-p-δ-effect) is included unless you leave it out |

### What a floor weighs

The weight of the floors decides nearly everything: the earthquake force, the load on the columns and the steel in the beams. A mass that stays the same while the plan grows makes a large building look safe, so Windforma works the mass out from what the floors are made of:

| Part | How it is counted |
| --- | --- |
| Slab | Thickness × 24 kN/m³ over the plan to the outer faces of the columns |
| Beams | Width × depth below the slab × clear length, at 24 kN/m³ for concrete and 77 kN/m³ for steel |
| Columns | Half of the story above the floor and half of the story below it, without the slab |
| Finishes | Screed, tiles, ceiling, ducts and pipes, in kN/m². The roof has a value of its own for insulation, waterproofing and equipment |
| Partition walls | kN per m² of floor. KDS 41 17 00, 7.2.1 counts at least 0.5 kN/m² where a floor carries them, so a smaller value is refused |
| Outer walls | kN per m² of wall, windows included, for half of the story above and half of the story below. With a live load, the member forces under dead load place the walls on the beams at the edge of the plan and spread everything else over the floor |

24 and 77 kN/m³ are the usual unit weights of reinforced concrete and steel. They are Windforma's choice, not read from a clause. The result page lists every part under **What the floors weigh**. A mass you type in replaces all of this. On the command line, `windforma floor-weight --model building.json --slab-mm 150 --finishes 1.5 --partitions 1 --facade 1` prints the model with the masses worked out.

**Entries that cannot be meant** are refused with the unit named: a column 700 m wide, a bay of 6,000 m, a modulus of 30,000 GPa, a floor of 0.01 kN/m², a live load of 2,500 kN/m². With a concrete system, a floor lighter than its own beams and columns at 2,300 kg/m³ is refused as well, and so is a modulus more than 1.5 times that of the concrete, or above 45 GPa where no strength is given. A floor lighter than that plus a 90 mm slab, the thinnest KDS 14 20 30, 4.2.2 allows on beams, and a modulus more than 10 % away from Eq. (4.3-2) stay as open [conditions](#conditions-that-are-checked) of the design values. A steel system needs a modulus between 180 and 230 GPa.

### Ground motion files

| Format | Requirements |
| --- | --- |
| PEER NGA `.AT2` | A header that states acceleration `IN UNITS OF G`, then `NPTS= n, DT= dt` (or the older `n dt NPTS, DT` line) and the values |
| CSV | A `time_s` column and exactly one of `acceleration_g` or `acceleration_m_s2`, at equal time steps |

Both directions must share one time step and length. A file can hold up to 60,000 samples and 8 MiB.

The built-in sample is synthetic: filtered noise with a Clough–Penzien spectrum and a rise, strong phase and decay, scaled to 0.25 g along X and 0.18 g along Y. It demonstrates the workflow and is not a design motion. Rebuild it with `python scripts/build-time-history-examples.py`.

## Scale a record to a design spectrum

A design spectrum states how strongly the ground at a site can shake buildings of each natural period. Design codes ask for records that are at least as strong as that spectrum around the period of the building. Open **Scale to a design spectrum** in step 4, enter the three values of the spectrum from your code or site hazard report, and Windforma finds the factor for you. For a building in Korea, choose the seismic zone and the site class instead, and Windforma works S<sub>DS</sub> and S<sub>D1</sub> out: [Design spectrum of a site in Korea](#design-spectrum-of-a-site-in-korea)

| Input | Meaning |
| --- | --- |
| S<sub>DS</sub> (g) | Design spectral acceleration at short periods |
| S<sub>D1</sub> (g) | Design spectral acceleration at a period of 1 s |
| T<sub>L</sub> (s) | Period beyond which the spectrum falls with 1/T². ASCE 7 maps it by region; KDS 41 17 00:2022 fixes it at 5 s |
| Range start and end | The period range that is checked, as multiples of the building period. Defaults: 0.2 and 1.5 |
| Required level (%) | How much of the design spectrum the record must reach in that range. Leave it empty for 100, or, with design values to KDS 41 17 00, for what KDS asks: 117 with two directions, 90 with one |

The design spectrum is the two-parameter spectrum of ASCE 7-10 §11.4.5, ASCE 7-16 §11.4.6 and KDS 41 17 00:2022 §4.2.1 at 5 % damping, with T₀ = 0.2 S<sub>D1</sub>/S<sub>DS</sub> and T<sub>S</sub> = S<sub>D1</sub>/S<sub>DS</sub>:

| Period | Spectral acceleration |
| --- | --- |
| T < T₀ | S<sub>DS</sub> (0.4 + 0.6 T / T₀) |
| T₀ ≤ T ≤ T<sub>S</sub> | S<sub>DS</sub> |
| T<sub>S</sub> < T ≤ T<sub>L</sub> | S<sub>D1</sub> / T |
| T > T<sub>L</sub> | S<sub>D1</sub> T<sub>L</sub> / T² |

**How the factor is found.** Windforma computes the 5 %-damped pseudo-acceleration spectrum of the record on at least 100 periods per decade (at least 25 in all) across the range. The spectrum is evaluated between the samples of the record as described under [What the result contains](#what-the-result-contains). With two directions it combines the two spectra as the square root of the sum of their squares (SRSS). The scale factor is the largest ratio of the required level to that spectrum, so the scaled record touches the required level at one period, the controlling period, and lies above it everywhere else in the range. One factor multiplies both directions, on top of the scale factors you entered.

**Which period.** The building period of a direction is the period of the vibration mode that moves the most mass in that direction. The range runs from the range start times the shorter of the two building periods to the range end times the longer one. For the design values of a concrete frame the longer end uses the period with [cracked sections](#cracked-sections).

**How it is checked.** An independent Newmark oscillator is run at the controlling period with the scaled record. The run is marked verified only if its peak lies within 1 % of the required level. The frame is linear, so every response of the scaled analysis is the unscaled response times the factor.

![The scaled record spectrum against the design spectrum with the scaling range marked](images/workspace-time-history-scaling.jpg)

### Values in design codes

Every code below applies its rule to the average spectrum of a suite of records, not to one record. With one record Windforma scales that record on its own, which is stricter. With several records it applies the rule to their average, as the codes do. [Scale a suite](#scale-a-suite-to-a-design-spectrum)

| Code | Period range | Level for amplitude-scaled records | Records |
| --- | --- | --- | --- |
| ASCE 7-10 §16.1.3 | 0.2 T to 1.5 T | 100 % of the design spectrum. One direction: the 5 % spectrum. Two directions: the SRSS spectrum | At least 3. Design for the largest response with fewer than 7 records; the average may be used with 7 or more |
| KDS 41 17 00:2022 §7.3.4.1 | 0.2 T to 1.5 T | One direction: 90 %. Two directions: 117 % (1.3 × 90 %) on the SRSS spectrum | At least 3. Design for the largest response with 3 records; the average may be used with 7 or more |
| ASCE 7-16 §16.2 | From at most 0.2 times the shortest first-mode period to at least 2.0 times the longest | 90 % of the MCE<sub>R</sub> target on the maximum-direction spectrum | At least 11 |

These values were read from ASCE 7-10, an unofficial scan of ASCE 7-16 and the October 2022 edition of KDS 41 17 00. The rule for the largest and the average response in ASCE/SEI 7 was confirmed in the summary of that procedure in USGS Open-File Report 2011-1083. ASCE 7-22 was not checked. Confirm the range, level and number of records in the edition you design to.

Limits of the scaling:

- It does not select records or modify the frequency content of a record (spectral matching). The linear procedure of ASCE 7-16 §12.9.2 requires spectrally matched records, which amplitude scaling does not provide.
- Two directions are combined by SRSS. The maximum-direction spectrum of ASCE 7-16 is not computed, and its requirement that the range covers the modes with 90 % of the mass is not checked.
- KDS 41 17 00 asks for each pair of records to be analysed twice with the two components exchanged. A suite does this for you: [Exchange the two directions](#exchange-the-two-directions). For a single record, run a second analysis with the files swapped and design for the larger result.
- The range must lie between 0.02 s and 10 s and the factor between 0.05 and 20. A factor outside those limits usually points to a unit error or an unsuitable record.

### Design spectrum of a site in Korea

KDS 41 17 00:2022 builds the design spectrum from two things about the site: how strongly the region can shake (the seismic zone) and how the ground under the building passes that shaking on (the site class). Choose both under the design spectrum fields of step 3. Windforma fills in S<sub>DS</sub>, S<sub>D1</sub> and T<sub>L</sub>, locks the three fields, and shows the values under the choices. The result page then lists every step with the clause it comes from, and the analysis record keeps the same worksheet.

![The design spectrum fields with seismic zone I and site class S4 chosen: S, Fa, Fv, SDS and SD1 appear under the choices and fill the three locked fields](images/workspace-site-spectrum-form.jpg)

![The result page: the vibration modes on the design spectrum of the site and, under it, every step from the zone factor to SDS and SD1 with the clause it comes from](images/workspace-site-spectrum.jpg)

| Step | Value | Source |
| --- | --- | --- |
| 1 | Zone factor Z: 0.11 g in seismic zone I, 0.07 g in zone II. Zone II is northern Gangwon (Hongcheon, Cheorwon, Hwacheon, Hoengseong, Pyeongchang, Yanggu, Inje, Goseong, Yangyang, Chuncheon and Sokcho) and Jeju; the rest of the country is zone I | KDS 17 10 00:2024 Tables 4.2-1 and 4.2-2 |
| 2 | Effective ground acceleration S = Z × 2.0. The factor 2.0 is the risk factor of a 2,400-year return period. If you enter S from the national seismic hazard map instead, it is used down to 80 % of Z × 2.0 and that floor below it | KDS 41 17 00:2022 §3.2, KDS 17 10 00:2024 Table 4.2-3 |
| 3 | Site coefficients F<sub>a</sub> and F<sub>v</sub> from the two tables below, at S, on a straight line between the columns | KDS 41 17 00:2022 Tables 4.2-1 and 4.2-2 |
| 4 | S<sub>DS</sub> = S × 2.5 × F<sub>a</sub> × 2/3 | KDS 41 17 00:2022 Eq. (4.2-4) |
| 5 | S<sub>D1</sub> = S × F<sub>v</sub> × 2/3 | KDS 41 17 00:2022 Eq. (4.2-5) |
| 6 | T<sub>L</sub> = 5 s | KDS 41 17 00:2022 §4.2.1 |

The site class comes from the ground investigation. Bedrock is the layer in which shear waves travel at 760 m/s or more, and V<sub>s,soil</sub> is the mean shear wave velocity of the soil above it.

| Site class | Ground | Depth to bedrock | V<sub>s,soil</sub> |
| --- | --- | --- | --- |
| S1 | Rock | Less than 1 m. For buildings, KDS 41 17 00 also allows S1 below 3 m | |
| S2 | Shallow, stiff soil | 1 to 20 m | 260 m/s or more |
| S3 | Shallow, soft soil | 1 to 20 m | Below 260 m/s |
| S4 | Deep, stiff soil | More than 20 m | 180 m/s or more |
| S5 | Deep, soft soil | More than 20 m. Any depth when V<sub>s,soil</sub> is 120 m/s or less | Below 180 m/s |
| S6 | Ground that needs a site-specific evaluation and a ground response analysis, such as liquefiable soil | | |

Where the ground data are not sufficient and S5 can be ruled out, KDS 41 17 00:2022 §4.1.1 allows S4. Site class S6 is refused: enter S<sub>DS</sub> and S<sub>D1</sub> from the site-specific study.

| F<sub>a</sub> | S ≤ 0.1 g | S = 0.2 g | S = 0.3 g | | F<sub>v</sub> | S ≤ 0.1 g | S = 0.2 g | S = 0.3 g |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| S1 | 1.12 | 1.12 | 1.12 | | S1 | 0.84 | 0.84 | 0.84 |
| S2 | 1.4 | 1.4 | 1.3 | | S2 | 1.5 | 1.4 | 1.3 |
| S3 | 1.7 | 1.5 | 1.3 | | S3 | 1.7 | 1.6 | 1.5 |
| S4 | 1.6 | 1.4 | 1.2 | | S4 | 2.2 | 2.0 | 1.8 |
| S5 | 1.8 | 1.3 | 1.3 | | S5 | 3.0 | 2.7 | 2.4 |

Two entries of the site class list carry an adjustment of §4.2.2: with bedrock deeper than 20 m under soil of 360 m/s or more, F<sub>v</sub> is taken at 80 %; for site class S5 with an unclear depth to bedrock, F<sub>a</sub> and F<sub>v</sub> are taken at 110 %.

**Worked example.** Seismic zone I on site class S4: S = 0.11 × 2.0 = 0.22 g. Between the columns at 0.2 g and 0.3 g, F<sub>a</sub> = 1.4 − 0.2 × 0.2 = 1.36 and F<sub>v</sub> = 2.0 − 0.2 × 0.2 = 1.96. S<sub>DS</sub> = 0.22 × 2.5 × 1.36 × 2/3 = 0.4987 g and S<sub>D1</sub> = 0.22 × 1.96 × 2/3 = 0.2875 g, so the plateau of the spectrum runs from T<sub>0</sub> = 0.115 s to T<sub>s</sub> = 0.576 s.

What stays with the designer:

- **The site class.** Windforma does not read a ground investigation. It applies the class you choose.
- **One class for the building.** Where borings give different coefficients, KDS 41 17 00:2022 §4.2.3 asks for one representative value: their mean or the least favourable one.
- **The hazard map.** The map is not built in. Read S from it and enter it, or leave the field empty to use Z × 2.0.
- **Beyond the tables.** The tables end at S = 0.3 g and the standard gives no rule beyond them, so a larger value is refused.
- **Not applied:** the correction for basements of §4.2.4 and a site-specific response analysis of §4.2.3. With such a study, enter its S<sub>DS</sub> and S<sub>D1</sub> directly.

The tables, equations and adjustments above were read from the October 2022 edition of KDS 41 17 00 and from KDS 17 10 00 as revised on 17 May 2024. Seismic zones follow administrative districts, which change: confirm the zone and the tables in the edition you design to. KDS 41 17 00 uses the 2,400-year return period; the other return periods of KDS 17 10 00 Table 4.2-3 are not offered.

## Run a suite of records

Every earthquake shakes a building differently, so one record says little about the next earthquake. Design codes therefore ask for several records and take one design value from all of them. Windforma runs the same building through 2 to 14 records in one go and reports that value for every story.

![Seven records of one frame: the design values, what the result says and the drift profile of every record with the mean and the largest value](images/workspace-record-suite.jpg)

1. In step 3 choose **Built-in suite of seven records** to learn the workflow, or **My own records** and select several files in each box.
2. Choose **Run analysis**. The progress sheet names the record that is running and counts its time steps.
3. Read **What the result says**, compare the drift profiles of all records, then open any record from the **Records** table for its own histories, 3D motion and checks.

Choose **Time history → Open the solved suite of seven records** to see a finished result first.

**Your own files.** Files along X and Y are paired in alphabetical order of their names, so name the two directions of a record alike, for example `kobe-x.at2` and `kobe-y.at2`. A record takes its name from its X file, or from its Y file when only Y is shaken. Each record may have its own time step and length; the two directions of one record must match. A suite holds up to 14 records of up to 8 MiB each and 32 MiB in all.

**The design value.** For each record Windforma takes the largest magnitude of every response: displacement, story drift, floor acceleration and story shear of each story and direction, base shear and overturning moment. The design value of a response is then

| Records in the suite | Design value | Why |
| --- | --- | --- |
| 7 or more | The mean of the peaks | With enough records the average is a stable estimate |
| 3 to 6 | The largest peak | Too few records for an average, so the worst one governs |
| 2 | The largest peak, with a warning | Fewer than the three records design codes ask for |

This is the rule of ASCE 7-10 Chapter 16 and KDS 41 17 00:2022 §7.3.4.1. The result always lists the mean, the largest value and the record that causes it, whichever one is the design value. Peaks of different records, stories and directions do not occur at the same instant, so the design values are an envelope and not one deformed shape.

In the bundled example the seven scaled records move the roof between 78.8 mm and 148.8 mm along X. The design value is their mean, 114.1 mm, and the design story drift is 0.409 % in the third story. The single worst record would give 0.571 %.

### Exchange the two directions

An earthquake does not know which way a building faces. A record whose stronger component happens to lie along the stiff direction of the frame can look harmless, and the same record with its two components exchanged can govern. KDS 41 17 00:2022 §7.3.4.1 therefore asks, for a three-dimensional analysis, that the two components of every ground motion are applied to the plan of the structure alternately, in two analyses. Its commentary counts 14 analyses for seven ground motions.

Choose **Also with X and Y exchanged** under **Directions of each record** in step 3. Windforma then runs every record twice: once as supplied, and once with the X file along Y and the Y file along X.

| Step | What Windforma does |
| --- | --- |
| Each record | Takes, for every response, the larger peak of its two runs |
| The suite | Applies the mean or largest rule to those values, one per record |
| Scaling | Uses one factor for both runs of a record. The SRSS spectrum of a pair does not change when its components are exchanged, so the scaling and its check stay the same |

The clause and its commentary do not say how the two runs of a record enter the design value. Taking the larger of the two is Windforma's choice: it is never below the average of all the analyses, and with fewer than seven records it gives the same value as the largest of all analyses. Both runs are kept, so you can form another statistic from the records.

In the bundled suite the exchange raises the design roof displacement along Y from 96.9 mm to 125.2 mm and the design story drift from 0.409 % to 0.443 %, because the stronger component of each record then also acts along Y.

The exchange needs records along both directions and the same scale factor along X and Y, since KDS applies one factor to both components. It doubles the run time. In the **Records** table the name of a record opens the run as supplied and **exchanged** beside it opens the second run. The suite record lists the second run of each record under `exchanged`.

![The records table of a suite whose directions were exchanged: each record with a link to its second run and the larger peaks of both runs](images/workspace-record-suite-exchanged.jpg)

### Scale a suite to a design spectrum

Enter a design spectrum in step 3 as for one record. **With several records, scale** then offers two ways.

**The average of the suite** is the default and what design codes describe. It works in two steps.

1. *Fit.* Each record k gets the factor a<sub>k</sub> that brings its spectrum S<sub>k</sub> closest to the design spectrum S<sub>d</sub> over the period range, in the least-squares sense on a logarithmic scale: ln a<sub>k</sub> is the mean of ln (S<sub>d</sub> / S<sub>k</sub>) over the checked periods. This evens out records of different strength, so no single record dominates the average.
2. *Lift.* One more factor b, shared by all records, is the largest ratio of the required level to the average of the fitted spectra. The average of the scaled spectra then touches the required level at one period, the controlling period, and lies above it everywhere else in the range.

Record k is multiplied by b · a<sub>k</sub>, on top of the scale factors of the form. The periods, the damping and the combination of two directions are the same as for one record. In the bundled example the fit factors run from 0.525 to 0.944, the suite factor is 1.114, and the average only just reaches the design spectrum at 0.95 s.

**How it is checked.** An independent Newmark oscillator is run at the controlling period for every scaled record. The suite is marked verified only if the average of their peaks lies within 1 % of the required level. In the bundled example the ratio is 0.9998.

![The scaled spectrum of every record, their average and the design spectrum with the scaling range marked](images/workspace-record-suite-scaling.jpg)

**Each record on its own** applies the single-record rule to every record. Every record then covers the required level by itself, so the average lies above it everywhere. This asks more of the records than the codes do and usually gives larger responses.

### Suite results and files

| Result | Meaning |
| --- | --- |
| Story drift of every record | One thin line per record against height, with the mean and the largest value. The design value is marked |
| Design spectrum scaling | The scaled spectrum of every record, their average and the required level, with the scaling range marked. Without a design spectrum: the spectra of the records as supplied |
| Records | One row per record: checks, scale factor, peak ground acceleration, roof displacement, largest drift and base shear. In a saved suite each row opens the full time history of that record, and of its second run when the directions were exchanged |
| Design story response | The design value of displacement, drift, acceleration and story shear for every story and direction, and each story against the drift limit you entered |
| Design values to KDS 41 17 00:2022 | Only when a structural system and a seismic class were chosen: the design base shear step by step, the design shear, displacement and drift of every story against the allowable drift, and the conditions of the code. [Design values](#design-values-to-kds-41-17-002022) |
| Seismic member forces | Only with KDS design values: the largest design force of the columns and beams of every story. [Member forces from ground motion records](#member-forces-from-ground-motion-records) |
| Member forces with gravity loads | Only with KDS design values and a live load: the strength design load combinations of every story. [Member forces with gravity loads](#member-forces-with-gravity-loads) |
| Gravity and sway stability | As for one record. It depends on the frame and its weight, not on the records |
| `suite.json` | The suite record: every peak of every record, the mean, the largest value, the design value, the scaling and the checks |
| `story-response.csv` | One row per story, response and direction with the design value, the mean, the largest value, its record, and one column per record |
| `design-values.csv` | Only with KDS design values: one row per story and direction with the design story shear, displacement, drift, the allowable drift and the share of it that is used |
| `member-forces.csv` | Only with KDS design values: one row per force of every column and beam with the peak of every record, the value of the suite and the design value |
| `load-combinations.csv` | Only with KDS design values and a live load: the same rows with the gravity values and every load combination |

A suite is verified only when every record passes all of its own checks, the member forces of the vibration shapes and of the accidental torsion balance the floors, the gravity loads balance when a live load was entered and, when the suite is scaled by its average, the suite scaling check passes.

Limits of a suite run:

- Windforma does not select records. Choose records that suit the magnitude, distance and soil of your site.
- KDS 41 17 00 does not state how the two runs of an exchanged record are combined. Windforma takes the larger of the two for each record; confirm that this suits your project.
- The mean is the arithmetic mean of the peak magnitudes. Other statistics, such as a median or a mean plus one standard deviation, are not offered.
- All records share one building model, one damping ratio and the scale factors of the form.

## Response spectrum analysis

A response spectrum analysis needs no earthquake record. It answers one question: how large can the response to an earthquake of the design level become? It gives peak values only, and a ten-story frame takes about a second.

The idea in three steps:

1. A building likes to sway in a few fixed patterns, its **vibration modes**. Each mode has its own period, the time one sway takes.
2. The **design spectrum** of the site states how hard an earthquake pushes a mode of each period. Windforma reads it once for every mode.
3. The modes do not reach their peaks at the same instant, so their peaks cannot simply be added. A **combination rule** estimates the largest total.

![A ten-story frame under a design spectrum: the peak values, the drift and KDS checks, what the result says and the vibration modes placed on the design spectrum](images/workspace-response-spectrum.jpg)

### Run one in the workspace

1. Choose **Time history** in the sidebar. **Open the solved response spectrum analysis** shows a finished ten-story example.
2. On the form, fill in steps 1 and 2 as for a time history, then choose **No record: design spectrum only** as the record source in step 3. The fields that belong to records disappear.
3. Give the design spectrum. For a building in Korea, choose the seismic zone and the site class, and S<sub>DS</sub>, S<sub>D1</sub> and T<sub>L</sub> are worked out: [Design spectrum of a site in Korea](#design-spectrum-of-a-site-in-korea). Otherwise enter the three values from your design code or site hazard report.
4. Optional: open **Design values to KDS 41 17 00 (optional)** and choose the structural system and the seismic class.
5. Choose **Run analysis**.

The scale factors of step 3 then multiply the spectrum. Leave them at 1, or clear one to leave that direction out. The damping field disappears as well, because a design spectrum already contains 5 % damping.

### What the result shows

| Part of the page | What it tells you |
| --- | --- |
| Tiles | Roof displacement, the largest story drift, the base shear, the number of modes combined, how many modes would reach 90 % of the mass, and the first period |
| What the result says | The result in sentences, with the mode that matters most in each direction |
| Design spectrum and the modes | The spectrum as a line and every mode as a dot at its period. A larger dot moves more of the mass. Point at a dot to read the mode |
| 3D view | The frame swaying in one mode. **Animate** in the modes table switches the mode |
| Story drift and story shear | The combined peak of every story in each direction |
| Modes that are combined | Period, spectral acceleration, mass share and the base shear each mode would cause alone |
| Combined story response | Displacement, drift and shear of every story, and the share of the drift limit |
| Accidental torsion | A plan with the positions the seismic force is moved to, and for every story the torsional moment, the displacement ratio of the torsional irregularity check and A<sub>x</sub> |
| Design values to KDS 41 17 00:2022 | Only when a system and a class were chosen: design base shear and design story drift |
| Verification | Every check with its measured error |

![The first vibration mode of the frame in 3D beside the combined story drift and the combined story shear of each direction](images/workspace-response-spectrum-modes.jpg)

Every combined value is an estimate of the largest magnitude. It has no sign, and two combined values do not occur at the same instant: the peak drift of the third story and the peak drift of the roof belong to different moments of the earthquake.

### How it is computed

| Step | What Windforma does | KDS 41 17 00:2022 |
| --- | --- | --- |
| 1 | Finds every vibration mode of the fixed-base floor model: three for each floor, two sways and a twist. With P-Δ the modes belong to the frame under its weight | §7.3.3.1(1) |
| 2 | Reads the design spectrum at the period T of each mode: S<sub>a</sub> = S<sub>DS</sub> (0.4 + 0.6 T / T<sub>0</sub>) up to T<sub>0</sub> = 0.2 S<sub>D1</sub> / S<sub>DS</sub>, S<sub>DS</sub> up to T<sub>s</sub> = S<sub>D1</sub> / S<sub>DS</sub>, S<sub>D1</sub> / T up to T<sub>L</sub> and S<sub>D1</sub> T<sub>L</sub> / T² beyond it | §4.2.1, Eq. (4.2-1) to (4.2-3) |
| 3 | Computes the response of each mode to a shaking along X, and separately along Y: floor displacements Γ φ S<sub>a</sub> / ω², the forces the frame resists them with, story shears, the overturning moment and the drift at every plan edge. Γ is the participation factor of the mode, φ its shape and ω its circular frequency | The inertia base shear of a mode is that of Eq. (7.3-1) and (7.3-2), before the reduction by R / I<sub>E</sub> |
| 4 | Combines the modal values of each response by the complete quadratic combination, CQC. SRSS, the square root of the sum of squares, is available on the command line | §7.3.3.5(1) |
| 5 | Moves the combined story shears by 5 % of the plan dimension and adds the twist to the drift at the plan edges | [Accidental torsion](#accidental-torsion) |
| 6 | Optional: converts the combined values to design values | [Design values](#design-values-to-kds-41-17-002022) |

**All modes are combined.** KDS asks for enough modes to move at least 90 % of the mass in each direction. Windforma combines all of them, so 100 % of the mass takes part, and the page states how many modes would have been enough.

**Why CQC is the default.** SRSS treats the modes as unrelated. That is close to the truth when their periods lie far apart, and wrong when two modes have nearly the same period, as the sway and the twist of an irregular plan often do. KDS asks for CQC when the periods of neighbouring modes lie within 25 % of each other. CQC is valid for any spacing: it weights every pair of modes i and j with the correlation coefficient

ρ<sub>ij</sub> = 8 ζ² (1 + β) β<sup>1.5</sup> / ((1 − β²)² + 4 ζ² β (1 + β)²), with β = ω<sub>j</sub> / ω<sub>i</sub> and ζ = 0.05,

which is 1 for equal periods, 0.47 when the periods differ by 10 % and close to 0 for well separated modes. This is the formula of Der Kiureghian for equal modal damping; KDS names the method and not the formula. A three-story test frame whose plan is symmetric about its diagonal shows the difference: its two first modes sway along the two diagonals with periods 6 % apart, and SRSS reports a base shear 25 % below CQC. The page of an SRSS result warns when two modes that matter in one direction lie within 25 %.

**Drift is combined from modal drifts.** The drift of a story is computed for every mode and then combined. Subtracting the combined displacements of two floors would give a different, wrong number. The same holds for the overturning moment.

### The bundled example

The solved example is the ten-story frame of the other examples under the design spectrum S<sub>DS</sub> = 0.5 g, S<sub>D1</sub> = 0.3 g, T<sub>L</sub> = 5 s, with P-Δ.

| Quantity | Along X | Along Y |
| --- | --- | --- |
| Mode with the largest mass share | 1.351 s, 79.7 % of the mass | 1.380 s, 79.8 % of the mass |
| Spectral acceleration of that mode, S<sub>D1</sub> / T | 0.222 g | 0.217 g |
| Base shear of that mode alone | 3,809 kN | 3,737 kN |
| Modes that reach 90 % of the mass | 2 | 2 |
| Combined base shear, CQC of all 30 modes | 4,024 kN | 3,949 kN |
| Combined roof displacement | 132.3 mm | 134.7 mm |
| Largest combined story drift of the modes | 0.473 % in the third story | 0.487 % in the third story |
| The same with [accidental torsion](#accidental-torsion), as the page states it | 0.507 % | 0.515 % |

The first mode carries most of the base shear, and the higher modes add 6 %. The same frame in the bundled suite of seven records, scaled the way KDS asks for two directions, has an elastic base shear of 4,438 kN along X and 4,388 kN along Y: a suite is scaled to 117 % of the design spectrum on the square root of the sum of the squares of its two directions, while a response spectrum analysis applies the design spectrum itself along each direction.

### Accidental torsion

Nobody knows exactly where the weight of a real floor sits, or how stiff each frame really is. KDS 41 17 00:2022 therefore moves the seismic force by 5 % of the plan dimension across it, to either side of the centre of mass (§7.2.6.4). Off centre, the force also twists the floors, and the frames at the plan edges move more. Every response spectrum analysis and every suite of records includes this; nothing has to be chosen.

| Step | What Windforma does | KDS 41 17 00:2022 |
| --- | --- | --- |
| 1 | Gives every story a torsional moment: its combined story shear × 0.05 × the plan dimension across the force, acting in either sense | §7.2.6.4(1) |
| 2 | Applies these moments as torques on the floors of the same frame, with its P-Δ stiffness when the weight is included, and adds the edge drift of the twist to the combined drift of the modes at each plan edge | §7.2.6.4, §7.2.8.1 |
| 3 | Pushes the floors with the forces that give the combined story shears, moved to either side, and divides the larger end displacement of every floor by the mean of its two ends: δ<sub>max</sub> / δ<sub>avg</sub>. Above 1.2 the plan has the torsional irregularity H-1 | Table 5.3-1 |
| 4 | States A<sub>x</sub> = (δ<sub>max</sub> / (1.2 δ<sub>avg</sub>))² for every story, between 1 and 3 | §7.2.6.5, Eq. (7.2-11) |
| 5 | With design values: works out the seismic design category from S<sub>DS</sub>, S<sub>D1</sub> and the seismic class. For an irregular plan in category C or D the torsional moments are multiplied by A<sub>x</sub>, and the design drift is taken with the amplified twist | §5.2, Tables 5.2-1 and 5.2-2, §7.2.6.5 |

The page draws the plan with the positions of the moved force and lists the torsional moment, δ<sub>max</sub> / δ<sub>avg</sub> and A<sub>x</sub> of every story.

![Accidental torsion of a long, narrow three-story plan: the plan with the force moved 2.8 m to either side, the reading that finds the torsional irregularity H-1 with A<sub>x</sub> up to 1.042, and the design torsional moment, displacement ratio and A<sub>x</sub> of every story](images/workspace-accidental-torsion.jpg)

In the files, `--format story-csv` holds the same values, and `--format design-csv` the design torsional moments.

**The bundled example** has a plan of 12 m by 13 m. The force along X is moved by 0.65 m and the force along Y by 0.6 m. In the first story the torsional moment is 4,024 kN × 0.65 m = 2,615 kN·m along X, and 634 kN·m as a design value. The larger end of a floor moves at most 1.074 times the mean of its two ends, so the plan is not torsionally irregular and A<sub>x</sub> is 1. The twist adds up to 7.6 % to the drift at the plan edge.

**A long, narrow plan** twists more. Take three stories on 8 bays of 7 m by a single bay of 7 m: the force along Y is moved by 5 % of 56 m, which is 2.8 m. Nine equal frames, 7 m apart, resist it. If they alone resisted the twist, the end frame would move 1 + 0.05 × 56 × 28 × 9 / 2,940 = 1.24 times the mean, where 2,940 m² is the sum of the squared distances of the nine frames from the centre. The two long frames help a little, and Windforma finds 1.225: above 1.2, so the plan has the irregularity H-1. In seismic design category D the torsional moments are multiplied by A<sub>x</sub> = (1.225 / 1.2)² = 1.042.

Where the code leaves room, Windforma states its reading:

- §7.3 does not say how accidental torsion enters a response spectrum analysis or a time history. Windforma applies the static rule of §7.2.6.4 to the combined story shears, or to the design story shears of a suite.
- Table 5.3-1 words the irregularity H-1 with story displacements, so the ratio is formed from the end displacements of every floor, the same ratio as in A<sub>x</sub>.
- Eq. (7.2-11) names 3.0 as the largest A<sub>x</sub> and no smallest value. Windforma never takes it below 1, so the moment is never reduced.
- A<sub>x</sub> comes from one static solution and is not iterated with the amplified moments.
- The plan dimension is the distance between the outer column lines. A floor that reaches beyond them needs a larger eccentricity.
- When both plan edges drift alike to nine digits, as on a symmetric plan, the edge on the positive side is reported.
- A response spectrum analysis and a linear time history are dynamic analyses, which §7.1 accepts for an irregular building in every seismic design category.

**A suite of records** carries the same accidental torsion. The story shears are the design values of the suite, the mean of the record peaks with seven or more records and the largest of them with fewer, and the static twist is solved on the frame of the records. Two things differ from a response spectrum analysis:

- The story drift of a suite is the largest at either plan edge, and the records do not say at which edge. Windforma adds the largest edge drift of the twist to it, which is on the safe side when the two are largest at different edges.
- The drift charts, the story table and the project drift limit of the suite show the records alone. The accidental torsion has its own section on the page and enters the KDS design values: the design torsional moments, the design drift and the allowable drift check.

In the bundled suite the force is moved by 0.65 m along X and 0.6 m along Y, as for the response spectrum analysis. The first story carries 3,624 kN along X, so its torsional moment is 3,624 kN × 0.65 m = 2,356 kN·m, and its design value 2,356 × 1.2 / 5 × C<sub>m</sub> 1.121 = 634 kN·m. The twist raises the drift of the third story along X from 0.409 % to 0.439 %. The plan is not torsionally irregular: the larger end moves at most 1.074 times the mean.

In every run OpenSees is loaded with the story forces and then with the torsional moments. Its floor displacements and rotations must agree with the floor model, and its columns must carry the same story shears and story torques, to a relative 10⁻⁶. The bundled example agrees to 5.7 × 10⁻¹².

### What it does not do

- **One spectrum, 5 % damping.** The design spectrum of KDS 41 17 00:2022 holds for 5 % damping, and CQC uses 5 % for every mode. The damping ratio in a building model file is not used by this analysis; the result page says so when it differs.
- **Each direction on its own.** The response to shaking along X and the response to shaking along Y are reported side by side and not combined with each other. Vertical motion is not included.
- **One kind of irregularity.** [Accidental torsion](#accidental-torsion) and the torsional irregularity H-1 are worked out. The other plan and vertical irregularities of Tables 5.3-1 and 5.3-2 are not checked.
- **The optional short-period formula of Eq. (7.3-4) is not used.** Every mode reads the design spectrum of §4.2.1.
- **No history.** There is no time axis: for the response through time, run a [suite of records](#run-a-suite-of-records).

## Design values to KDS 41 17 00:2022

Everything above is **elastic**: the analysis assumes that nothing in the frame yields, however strong the shaking. A real frame is designed to yield in a controlled way during a rare earthquake, so a design code does not use the elastic forces as they are. It divides them by a factor that depends on how the frame is built, and it multiplies the reduced displacements back up to estimate how far the yielding frame really moves. Windforma makes this conversion for the Korean seismic design code for buildings, KDS 41 17 00:2022, and states the result beside the elastic response of a suite or of a response spectrum analysis.

![Design values of the bundled suite: what they say, the design base shear step by step and the design values of every story](images/workspace-design-values.jpg)

Open **Design values to KDS 41 17 00 (optional)** in step 3 and make two choices. They need a design spectrum, because the code compares the result with a base shear that follows from that spectrum, and either a suite of at least three records or a response spectrum analysis.

| Structural system | Row of Table 6.2-1 | R | C<sub>d</sub> | Approximate period T<sub>a</sub>, Eq. (7.2-6) |
| --- | --- | --- | --- | --- |
| Reinforced concrete special moment frame | 3-h | 8 | 5.5 | 0.0466 h<sub>n</sub><sup>0.9</sup> |
| Reinforced concrete intermediate moment frame | 3-i | 5 | 4.5 | 0.0466 h<sub>n</sub><sup>0.9</sup> |
| Reinforced concrete ordinary moment frame | 3-j | 3 | 2.5 | 0.0466 h<sub>n</sub><sup>0.9</sup> |
| Steel special moment frame | 3-a | 8 | 5.5 | 0.0724 h<sub>n</sub><sup>0.8</sup> |
| Steel intermediate moment frame | 3-b | 4.5 | 4 | 0.0724 h<sub>n</sub><sup>0.8</sup> |
| Steel ordinary moment frame | 3-c | 3.5 | 3 | 0.0724 h<sub>n</sub><sup>0.8</sup> |

R is the response modification factor: the more a frame can yield without losing strength, the larger R and the smaller the design forces. C<sub>d</sub> is the deflection amplification factor that turns the displacement under those reduced forces into the displacement of the yielding frame. h<sub>n</sub> is the height of the building in metres.

| Seismic class | Importance factor I<sub>E</sub>, Table 2.2-1 | Allowable story drift, Table 8.2-1 |
| --- | --- | --- |
| Special | 1.5 | 0.010 h<sub>sx</sub> |
| I | 1.2 | 0.015 h<sub>sx</sub> |
| II | 1.0 | 0.020 h<sub>sx</sub> |

The form asks for the importance of the building once, and uses it for the seismic class and for the snow load; with importance (2) or (3) the snow load is that of (2), the larger one. The command line refuses `--seismic-class` and `--importance` that do not belong together. The seismic class follows from the importance of the building: Table 2.2-1 assigns importance (special) to class Special, importance (1) to class I and importance (2) and (3) to class II. Importance itself is defined in KDS 41 10 05, which was not read for Windforma, so take it from your project. h<sub>sx</sub> is the story height.

### How the values are computed

| Step | What Windforma does | KDS 41 17 00:2022 |
| --- | --- | --- |
| 1 | Takes the elastic value of every response. For a suite it is the mean of the peaks with seven or more records, the largest with fewer. For a response spectrum analysis it is the combined value | §7.3.4.1(1), §7.3.3.5(1) |
| 2 | Multiplies story shears and overturning moments by I<sub>E</sub> / R. For a response spectrum analysis this is the same as dividing the spectral acceleration of every mode by R / I<sub>E</sub>, because the frame is linear | §7.3.4.2(1), Eq. (7.3-3) |
| 3 | Finds the base shear of the equivalent static method, V = C<sub>s</sub> W, for each direction. C<sub>s</sub> = S<sub>DS</sub> / (R / I<sub>E</sub>), at most S<sub>D1</sub> / ((R / I<sub>E</sub>) T) up to T<sub>L</sub> and S<sub>D1</sub> T<sub>L</sub> / ((R / I<sub>E</sub>) T²) beyond it, and at least 0.044 S<sub>DS</sub> I<sub>E</sub> and 0.01 | Eq. (7.2-1) to (7.2-5) |
| 4 | Uses for T the period of the analysis model in that direction, but no more than C<sub>u</sub> T<sub>a</sub>. C<sub>u</sub> runs from 1.7 for S<sub>D1</sub> ≤ 0.1 to 1.4 for S<sub>D1</sub> ≥ 0.3 | §7.2.3, Table 7.2-1 |
| 5 | Compares the reduced base shear V<sub>t</sub> with 0.85 V. If it is smaller, every force in that direction is multiplied by C<sub>m</sub> = 0.85 V / V<sub>t</sub>. Drift is not. V<sub>t</sub> is the sum of the floor forces, without the P-Δ shear that the columns carry on top of them, because V does not hold that shear either | §7.3.3.5(2), Eq. (7.3-9) |
| 6 | Multiplies elastic displacements and story drifts by C<sub>d</sub> / R. For a concrete frame they come from the [frame with cracked sections](#cracked-sections) | Eq. (7.2-13), Eq. (7.3-7) |
| 7 | Compares the design story drift of every story with the allowable drift of the seismic class | Table 8.2-1 |
| 8 | Compares the stability coefficient θ of every story, for a concrete frame with cracked sections and under the full dead, live and roof load, with 0.10, below which P-Δ may be ignored, and with the limit θ<sub>max</sub> = 0.5 / C<sub>d</sub>, at most 0.25 | Eq. (7.2-14), (7.2-15) |

W is the effective weight of the building: the floor masses of the model times g.

#### Mass and permanent mass

An earthquake shakes everything that is in the building. KDS 41 17 00, 7.2.1 counts the permanent load and, on top of it, at least a quarter of the live load where goods are stored and 20 % of the roof snow where it is above 1.5 kN/m². The dead load D of the [load combinations](#member-forces-with-gravity-loads) is the permanent load alone: goods that may be taken away do not hold a column down when the building sways.

In the form, the [weight of the floors](#what-a-floor-weighs) is the permanent part. Tick **Storage** where goods are stored; Windforma then adds a quarter of the live load to the mass that shakes, and the counted part of the snow to the roof. In a model file for the command line, `story_mass_kg` is the mass that shakes and the optional `story_permanent_mass_kg` the part of it that is permanent. Leave the second one out when both are the same. With `--storage`, or with heavy snow, the result says whether the model holds the share the code asks for.

#### Cracked sections

A concrete member cracks as it bends, and a cracked frame sways further. KDS 41 17 00, 7.3.2 (1) asks for the effect of cracks, and 9.8.1 (2) warns against too much stiffness where displacements are calculated. Windforma solves a concrete frame twice:

| Result | Frame | Why |
| --- | --- | --- |
| Forces, periods for the base shear | Full sections | A stiff frame has shorter periods and draws the larger earthquake load. 9.8.1 (1) warns against too little stiffness here |
| Story drift, displacements, stability coefficient θ | 70 % of the bending stiffness of the columns, 35 % of that of the beams | KDS 14 20 10, 4.3.6 (2), which refers to KDS 14 20 20, 4.4.4 (2) |

The second frame gets the same earthquake: the design spectrum with its own periods, or every scaled record once more. The records are scaled over a range that covers the periods of both frames. The beams are bare rectangles. A slab cast with them would stiffen them, so the drift is on the safe side.

For a one-story portal the drift can be written down by hand, from the sway stiffness 24 E I<sub>c</sub> / h³ × (1 + 6k) / (4 + 6k) of its two columns, with k = (I<sub>b</sub> / l) / (I<sub>c</sub> / h) and the reduced stiffnesses. The tests compare both frames with it, along two spans; they agree within 0.5 %. In every analysis OpenSees also repeats the checks of the first frame on the second. A steel frame keeps its full sections. For its drift KDS asks for the deformation of the joint panels, which Windforma does not model, so that condition stays open.

**Why displacements are multiplied by C<sub>d</sub> / R.** Eq. (7.2-13) gives the design displacement as δ<sub>x</sub> = C<sub>d</sub> δ<sub>xe</sub> / I<sub>E</sub>, where δ<sub>xe</sub> is the elastic displacement under the reduced design forces. Those forces are the elastic ones times I<sub>E</sub> / R, and the frame is linear, so δ<sub>xe</sub> is the elastic displacement times I<sub>E</sub> / R. The importance factor cancels: δ<sub>x</sub> = elastic displacement × C<sub>d</sub> / R. A more important building is held to a smaller allowable drift instead.

**Why forces can go up again.** A time history with a long model period or weak records can give a base shear far below the equivalent static method. The code does not allow a design below 85 % of that method, and step 5 raises the forces to it. Drift keeps the value of step 6.

### The bundled example

The solved suite of seven records is read as a reinforced concrete intermediate moment frame (R = 5, C<sub>d</sub> = 4.5) in seismic class I (I<sub>E</sub> = 1.2). Forces are multiplied by 1.2 / 5 = 0.24 and displacements by 4.5 / 5 = 0.9.

| Quantity | Along X | Along Y |
| --- | --- | --- |
| Effective weight W | 21,182 kN | 21,182 kN |
| Longest period for V: C<sub>u</sub> T<sub>a</sub> = 1.4 × 0.0466 × 40<sup>0.9</sup> | 1.805 s | 1.805 s |
| Period of the analysis model T | 1.351 s | 1.380 s |
| C<sub>s</sub> = 0.3 / ((5 / 1.2) T), Eq. (7.2-3) | 0.0533 | 0.0522 |
| Equivalent static base shear V | 1,129 kN | 1,105 kN |
| Elastic base shear of the suite, floor forces | 3,566 kN | 2,768 kN |
| Reduced base shear V<sub>t</sub> | 856 kN | 664 kN |
| 85 % of V | 959 kN | 939 kN |
| C<sub>m</sub> | 1.121 | 1.414 |
| Design base shear | 959 kN | 939 kN |

In both directions the reduced base shear is below 85 % of the equivalent static one, so the 85 % rule governs the forces. The columns of the first story carry 1.6 % more than the floor forces, because the weight of the building pushes on the swaying frame. The design story drift, with cracked sections and accidental torsion, is 0.734 % × 0.9 = 0.661 % in the third story along X, 44 % of the 1.5 % allowed for class I; without cracks it would be 0.395 %. The largest stability coefficient is 0.063, below 0.10.

The bundled suite is scaled to 100 % of the design spectrum and each record runs in one orientation, so its result page shows two conditions as open. Run the same suite the way KDS asks for two directions, scaled to 117 % and with X and Y exchanged, and the floor forces add up to 4,367 kN along X and 4,316 kN along Y. The reduced values, 1,048 kN and 1,036 kN, are then above 85 % of V, C<sub>m</sub> is 1 and they are the design base shears. The design story drift becomes 0.909 % × 0.9 = 0.818 % in the third story along Y, with cracked sections and accidental torsion. The bundled records are synthetic and only demonstrate the workflow.

A response spectrum analysis of the same frame, with the same system and class, gives floor forces that add up to 3,959 kN along X and 3,884 kN along Y. The reduced values, 950 kN and 932 kN, are 1 % below 85 % of V, so C<sub>m</sub> is 1.010 and 1.008 and the design base shears are again 959 kN and 939 kN. The design story drift, with cracked sections and accidental torsion, is 0.817 % × 0.9 = 0.735 % in the third story along Y, 49 % of the 1.5 % allowed.

### Member forces in two directions

The design values above are story values. A column or a beam has to be designed for the forces at its own ends, and an earthquake does not keep to one direction: a corner column is pulled by sway along X and along Y at the same time. KDS 41 17 00:2022 §8.1.3 says how much of the two directions a member has to carry together. With design values, a response spectrum analysis also states the seismic force of every column and beam end and combines the two directions.

| Seismic design category | What KDS asks | What Windforma does |
| --- | --- | --- |
| A and B | Apply the force in the direction that gives each member its largest effect; applying it along two orthogonal directions in turn satisfies this (§8.1.3.1) | Takes for every force the larger of the X and Y values |
| C | §8.1.3.1, and for a plan of the non-parallel type H-5 of Table 5.3-1 either rule of category D (§8.1.3.2) | The column lines of a Windforma frame are always parallel to X and Y, so the plan is never H-5: the larger of the X and Y values |
| D | For every member, either ① 100 % of the effect of one direction plus 30 % of the other, the larger of the two sums, or ② the square root of the sum of the squares (SRSS) of the two (§8.1.3.3) | Shows rule ① on the page; the file lists both, so you choose |

**How a member force is found.**

1. For every vibration mode, OpenSees is loaded with the floor forces that hold the frame in that mode shape, and the forces at both ends of every column and beam are read. Columns give the axial force, the two shears, the torsion and the moments about X and Y at the bottom and the top; beams give the vertical shear and the bending moment at each end.
2. The modes of one direction are combined by the rule of the analysis, CQC or SRSS, one force at a time.
3. The force of the accidental torsion of that direction is added on the unfavourable side, with A<sub>x</sub> where it applies.
4. The sum is multiplied by I<sub>E</sub> / R and by C<sub>m</sub> of that direction, as the story shears are.
5. The two directions are combined by the rule of the category.

The forces are those of the earthquake alone, without sign. Enter a live load to [combine them with gravity](#member-forces-with-gravity-loads); member design itself stays with you.

The table of every story names the member that carries the largest force. Symmetric members carry the same force, and rounding differs between computers in the last digits. Where several members come within one billionth of the largest value, the table states that largest value and names the first of them in the order of `member-forces.csv`, so the same model names the same member everywhere. The tables of the load combinations and of the ground motion records follow the same rule, also between two combinations or two senses that give the same value.

![Seismic member forces of the bundled response spectrum analysis: the reading and the largest design forces of every story](images/workspace-member-forces.jpg)

**Verification.** In every mode and every torsion case, the column forces of every story are summed and compared with the floor forces above that story. This covers both shears, the torque about the vertical axis and the overturning moment about X and about Y. The largest relative difference is in the analysis record as `member_equilibrium_relative` and has to stay below 10<sup>−6</sup>; in the bundled example it is 7 × 10<sup>−12</sup>. The tests also take a one-story, one-bay frame of square plan. There every column carries a quarter of the story shear, its two end moments add up to that shear times the story height, and its axial force closes the overturning moment.

**The bundled example.** The corner column of the first story at x = −6 m, y = −6.5 m:

| | Along X | Along Y |
| --- | --- | --- |
| Elastic axial force from the combined modes | 2,575 kN | 2,324 kN |
| Added by the accidental torsion | 33 kN | 30 kN |
| Design value, × 1.2 / 5 × C<sub>m</sub> = 0.24 | 626 kN | 565 kN |

In category D, rule ① gives 626 + 0.3 × 565 = 795 kN, 27 % more than either direction alone, and rule ② gives √(626² + 565²) = 843 kN. All four corner columns rise alike. The column in the middle of an edge stays at 618 kN or 558 kN: sway in only one direction gives it an axial force, so 30 % of the other adds nothing. The column at the centre of the plan carries almost no axial force from the earthquake.

**Files.** `member-forces.csv` on the result page, and `--format members-csv` from the command line, list every force of every column and beam end. Each row gives the design value of X and of Y, the larger of the two, rule ① and rule ②, and the rule the category asks for.

### Member forces with gravity loads

A column or a beam is designed for the earthquake together with the weight it carries. KDS 41 17 00:2022 §8.1.2.1 sends the strength design combinations that contain the earthquake to the design load code: it names KDS 41 10 15, §1.5, and its own §14.4.2 names the same combinations as KDS 41 12 00, §1.7. Windforma follows the text of KDS 41 12 00, 1.7.1. Under **Design values to KDS 41 17 00** of a response spectrum analysis or of a suite of records, enter the live load of the floors and the roof live load, and tick **Parking or public assembly** where that is the use.

| Load | What Windforma puts on the frame |
| --- | --- |
| Dead load D | The [permanent mass](#mass-and-permanent-mass) of the floors × g, spread evenly over the plan. That weight already holds the beams, the columns and the finishes, so nothing is added to it |
| Live load L | The live load you enter, in kN/m², on every floor below the roof |
| Roof live load L<sub>r</sub> | The load you enter for the roof, for maintenance and workers on a roof that nobody uses: 1 kN/m² by Table 3.2-1 |
| Earthquake E | The design member force of [Member forces in two directions](#member-forces-in-two-directions) or, for a suite of records, of [Member forces from ground motion records](#member-forces-from-ground-motion-records): both directions, the accidental torsion, I<sub>E</sub> / R and C<sub>m</sub> |

#### A roof that people use

KDS 41 12 00 keeps the roof live load L<sub>r</sub> for loads that have nothing to do with the use of the building. A garden, a terrace, a walkway, a roof for assembly or a helipad carries an ordinary live load, 3 to 5 kN/m² by Table 3.2-1. The difference matters: L acts with a factor of 1.6 together with the other floors and also together with the earthquake, L<sub>r</sub> does not. Enter the load and tick **The roof is used**, or add `--roof-in-use`.

The slabs are not modelled. The load of every floor panel reaches its four edge beams by the 45° rule: a triangle on the short sides and a trapezoid on the long sides, together the whole panel. Each beam takes its share as 16 uniform pieces, so the shape of the load and its total are both kept. A fixed-end beam under the triangle of a square panel gets 0.3 % less end moment from the pieces than from the exact triangle, because the pieces flatten its peak. OpenSees then solves the frame under each of the three loads on its own, and reads the forces at both ends of every column and beam and the bending moment at the middle of every beam.

The dead load is solved twice: placed on the finished frame in one step, and placed floor by floor on the frame built up to that floor, the way a building is levelled as it goes up. Columns that carry more load for their size shorten more, and the first analysis lets all of that shortening bend the beams, while the second leaves out the part that happened before a floor was cast. Every combination takes the worse of the two for every force. [The dead load, placed twice](frame-analysis.md#the-dead-load-placed-twice) shows what the difference is and why neither analysis is right alone.

The combinations of 1.7.1 (1) that contain no wind, rain or earth pressure. If you enter a ground snow load, those with [snow on the roof](frame-analysis.md#snow-on-the-roof) come on top, and (1.7-5) takes 0.2 S:

| Equation | Combination |
| --- | --- |
| (1.7-1) | 1.4D |
| (1.7-2) | 1.2D + 1.6L + 0.5L<sub>r</sub> |
| (1.7-3) | 1.2D + 1.6L<sub>r</sub> + 1.0L |
| (1.7-5) | 1.2D + 1.0E + 1.0L |
| (1.7-7) | 0.9D + 1.0E |

1.7.1 (2) lets the factor of L in (1.7-3), (1.7-4) and (1.7-5) drop to 0.5 for uses with a live load of no more than 5.0 kN/m², other than parking and public assembly. Windforma applies it when the live load is at most 5.0 kN/m² and the box is not ticked. 1.7 (2) asks for every load other than the dead load to be left off where that is worse, so each combination is worked out with each live load on or off, over the whole floor and [on part of it](frame-analysis.md#live-load-on-part-of-the-floor), and E is added in whichever sense is worse. The table on the page lists, for every story, the largest column compression, the column tension where a column pulls up, and the largest column moment, column shear, beam end moment, beam midspan moment and beam shear, each with the combination that gives it.

![Member forces with gravity loads of the bundled response spectrum analysis: the reading, the combinations and the largest combined forces of every story](images/workspace-load-combinations.jpg)

**Verification.** Under each of the three loads, under the dead load placed floor by floor and under every arrangement of the live loads, the column forces of every story are summed and compared with the loads on the floors above: the axial force, both shears, the torque and the moments about X and Y of the vertical loads about the plan centre. Both ends of every beam also have to carry the load on that beam. The largest relative difference is in the record as `gravity_equilibrium_relative` and has to stay below 10<sup>−6</sup>; in the bundled example it is 9 × 10<sup>−15</sup>. The tests also take a one-bay frame of square plan with very stiff columns. There every beam carries the triangle of its panel as a fixed-end beam, its end moment matches the closed-form fixed-end moment of the 16 pieces within 0.01 %, and its midspan moment is the simple-span moment less the end moment. For a three-story frame of uneven bays the tests build the floor-by-floor dead load a second way, from three separate building models of one, two and three stories that each carry only their top floor, and add the forces member by member.

**The bundled example** uses a live load of 2.5 kN/m² and a roof live load of 1.0 kN/m², which are example values: take the live load of your use from the design load code. The floors weigh 13.83 kN/m² (11.32 kN/m² on the roof), the live load factor drops to 0.5, and the axial forces of three first-story columns are, compression negative:

| Column | D in one step | D floor by floor | L | L<sub>r</sub> | E | Governing compression |
| --- | --- | --- | --- | --- | --- | --- |
| Corner, x = 6 m, y = 6.5 m | −1,584 kN | −1,423 kN | −261 kN | −12 kN | 804 kN | (1.7-5): 1.2 × 1,584 + 0.5 × 261 + 804 = 2,835 kN |
| Middle of an edge, x = 6 m, y = 0 | −2,653 kN | −2,678 kN | −440 kN | −20 kN | 625 kN | (1.7-5): 1.2 × 2,678 + 0.5 × 440 + 625 = 4,058 kN |
| Centre, x = 0, y = 0 | −4,421 kN | −4,944 kN | −737 kN | −30 kN | 0 | (1.7-2): 1.2 × 4,944 + 1.6 × 737 + 0.5 × 30 = 7,127 kN |

The centre column, the only one inside the plan, carries the most load for its size. Placed in one step, it passes 523 kN more of its dead load to the columns around it than floor by floor, so each column takes the larger of its two values in compression. Under 0.9D + 1.0E the corner column takes the smaller and keeps 0.9 × 1,423 − 804 = 477 kN of compression, so no column of the example goes into tension. The beams show why the light combination matters. At the end of an interior beam the dead load gives −158 kN·m in one step and −152 kN·m floor by floor, and the earthquake ±258 kN·m: (1.7-5) gives −463 kN·m, and (1.7-7) gives 0.9 × −152 + 258 = +122 kN·m. The moment at that end changes sign, so the beam needs reinforcement for both.

**Files.** `load-combinations.csv` on the result page, and `--format combinations-csv` from the command line, list every force of every column and beam: the dead load value of both analyses (`dead` in one step, `dead_staged` floor by floor), the live, roof live and snow values with their sign, the largest and smallest value of each live load over all its arrangements, the seismic design value, the largest and smallest result of each combination, and the overall largest and smallest with the combination that gives them.

**Not included.** Rain, drifting snow, earth pressure, temperature and construction loads, and the combinations that contain them; the wind, whose combinations (1.7-3), (1.7-4) and (1.7-6) belong to the [frame analysis under CFD story loads](frame-analysis.md#member-forces-with-gravity-loads); the allowable stress combinations of 1.7.2; member P-δ and the P-Δ effect of the gravity loads themselves, which are solved first-order; the creep and shrinkage of concrete columns and the shores of the construction, which move force between the members beyond the [two elastic dead load analyses](frame-analysis.md#the-dead-load-placed-twice). The edition of KDS 41 12 00 was read from a copy of clause 1.7 that names no date: check the combinations against the edition you design to.

### Member forces from ground motion records

A time history analysis gives the member forces of every instant, so it needs no rule for combining modes. Windforma keeps, for every column and beam, the largest value that each force reaches during a record.

**One record.** The result page of every earthquake run lists the **largest member forces** of every story, and `member-forces.csv` lists the largest value of every force of every column and beam end. These values are elastic and belong to that one record. They are not design forces.

**A suite with design values.** With a structural system and a seismic class, a suite of at least three records states the design force of every column and beam:

1. Each record gives every force its largest magnitude during the record. When the two directions were exchanged, the larger of the two runs counts, as for the story values.
2. The value of the suite is the mean of those peaks with seven or more records and the largest with fewer (§7.3.4.1).
3. The force of the accidental torsion is added on the unfavourable side. The design story shears of the suite are moved by 5 % of the plan, one direction at a time, and each member takes the larger of the two effects, with A<sub>x</sub> where it applies.
4. The sum is multiplied by I<sub>E</sub> / R and by C<sub>m</sub> (§7.3.4.2).

With a live load, the result is combined with gravity exactly as in [Member forces with gravity loads](#member-forces-with-gravity-loads).

![Seismic member forces of the bundled suite of seven records: the reading and the largest design forces of every story](images/workspace-suite-member-forces.jpg)

**No 100 % + 30 % rule.** When a record has two components, both shake the frame at the same time. A member force then already holds the effect of both directions at every instant, so the rule of §8.1.3.3 for separate analyses of each direction is not added. With records along one direction only, the forces hold that direction alone: KDS asks for the direction that gives each member its largest effect, so supply both components.

**One factor for every member.** C<sub>m</sub> = 0.85 V / V<sub>t</sub> is found for each direction from its own base shear, so X and Y usually get different values. A force caused by both components at once does not belong to one direction, and KDS 41 17 00 does not say which C<sub>m</sub> it takes. Windforma multiplies every member force by the larger of the two. That keeps the base shear of both directions at or above 85 % of the static one, and it is on the safe side for members that mainly resist the other direction. In the bundled example C<sub>m</sub> is 1.121 along X and 1.414 along Y, so a member that works only along X gets a design force 26 % above what its own direction would ask for. The page and the files state both values and the one that was used.

**How a member force is found.** The frame is linear, and its floors are rigid in their plane, so every member force is a fixed combination of the two displacements and the rotation of every floor. Windforma finds that combination once: OpenSees is loaded with the floor forces that hold the frame in each vibration shape of the floors, all of them and not only the modes of the analysis, and the member forces are read as in a response spectrum analysis. During a record, the floor motion of every analysis step then gives the force of every member, and the largest magnitude is kept. With P-Δ the same geometric stiffness is part of both solutions.

**Verification.** Three checks cover the member forces of a record:

- *Member forces.* For every vibration shape the column forces of every story are summed and compared with the floor forces above it, as in a response spectrum analysis: `member_equilibrium_relative`, at most 10<sup>−6</sup>.
- *Member force peaks.* OpenSees keeps its own record of the largest force in every member during the transient run, through an envelope recorder that is independent of the floor motion Windforma uses. The two sets of peaks have to agree: `member_envelope_relative`, at most 10<sup>−6</sup>. In the bundled example the largest difference is 6 × 10<sup>−12</sup> of the largest force. The midspan moment of a beam is not part of that record; it follows from the two end moments.
- The tests take a one-story, one-bay frame of square plan shaken along X. The peak shear of every column is a quarter of the peak base shear, its two end moments add up to that shear times the story height, the beam shear equals twice its end moment over the span and the column axial force, and doubling the record doubles every peak. A test that skews the rebuilt forces by 0.1 % makes the peak check fail.

**The bundled example.** The corner column of the first story at x = −6 m, y = 6.5 m, in the seven records of the bundled suite:

| Step | Axial force |
| --- | --- |
| Peak of each record | 3,140, 3,455, 2,316, 3,091, 2,650, 2,445 and 3,091 kN |
| Mean of the seven peaks | 2,884 kN |
| Added by the accidental torsion, the larger of X (30 kN) and Y (23 kN) | 30 kN |
| Design value, × 1.2 / 5 × 1.414 = 0.339 | 989 kN |

The response spectrum analysis of the same frame gives a corner column 804 kN by the 100 % + 30 % rule, from an elastic 2,612 + 0.3 × 2,358 = 3,319 kN. The elastic value of the suite, 2,884 kN, is lower. Its design value is higher only because the records of this suite give less than 85 % of the static base shear, most of all along Y, so every member force is raised by C<sub>m</sub> = 1.414; the response spectrum analysis needs 1 % at most. Under 1.2D + 1.0E + 0.5L the column carries 1.2 × 1,584 + 989 + 0.5 × 261 = 3,020 kN of compression, and under 0.9D + 1.0E, with the lighter of its two dead loads, it keeps 0.9 × 1,423 − 989 = 292 kN, so no column goes into tension. The bundled suite was not run with its directions exchanged; with the exchange C<sub>m</sub> becomes 1.071 and 1.061 and the largest column axial force is 775 kN.

**Files.** `member-forces.csv` of a suite, and `--format members-csv` from the command line, list every force of every column and beam end: the peak of every record, the value of the suite, the factor, the design share of the records and of the accidental torsion of each direction, and the design value. `load-combinations.csv` and `--format combinations-csv` add the gravity values and every combination.

**Readings and limits.**

- Each force is treated on its own. The axial force and the moments of one column are peaks that need not occur at the same instant or in the same record, so designing for all of them together is on the safe side and may be conservative for a column in combined bending and compression.
- The forces have no sign: each is to be taken in whichever sense governs.
- The accidental torsion is the static one of §7.2.6.4, applied to the design story shears of the suite. The mass is not moved in the dynamic model.

### Beam reinforcement

For a reinforced concrete frame, a response spectrum analysis or a suite of records can go one step past the forces and size the steel of every beam for the combinations above. Under **Design values to KDS 41 17 00**, below the live loads, enter the concrete strength, the yield strengths of the main bars and of the stirrups, and the distance from the concrete face to the centre of the main bars. The four entries, the three values of every story, the rules for bending and shear and the worked steel are those of the [beam reinforcement of the frame analysis](frame-analysis.md#beam-reinforcement). This section states what the earthquake adds.

The structural system you chose for the design values decides which rules apply:

| Structural system | Beam design |
| --- | --- |
| Reinforced concrete ordinary moment frame | The rules of KDS 14 20 20 for bending and KDS 14 20 22 for shear. KDS 14 20 80 has no beam rules for this system: 4.1.1 (2) sends it to the general concrete standards, together with its own general clause 4.1 |
| Reinforced concrete intermediate moment frame | Those rules, and the three beam rules of KDS 14 20 80, 4.3 below |
| Reinforced concrete special moment frame | The [design of a special moment frame](#special-moment-frame), KDS 14 20 80, 4.4 to 4.6. It needs the bars of the columns too |
| Steel moment frames | Refused: there is no reinforcement to size |

What KDS 14 20 80, 4.3 adds for the beams of an intermediate moment frame:

| Rule | What Windforma does | Clause |
| --- | --- | --- |
| Shear | The design shear is the largest of the load combinations with the earthquake load doubled: 1.2D + 2.0E + 0.5L in place of 1.2D + 1.0E + 0.5L, and 0.9D + 2.0E. The combination under a stirrup value on the page shows 2.0E | 4.3.3 (3) |
| Bottom steel at a column | The bottom steel at each column gives at least a third of the strength of the top steel there | 4.3.4 (1) |
| Steel everywhere | At both columns and at midspan, the top and the bottom each give at least a fifth of the largest strength at either column | 4.3.4 (1) |
| Hoops | Stated on the page, with the stirrup spacing closed to it at both ends: closed hoops over twice the beam depth from each column face, the first within 50 mm of the face, the rest no further apart than d / 4 and 300 mm. The code also limits the spacing to 8 diameters of the thinnest main bar and 24 hoop diameters, which depend on the bars you choose | 4.3.4 (2) |
| Stirrups | Along the rest of the beam, no further apart than d / 2 | 4.3.4 (3) |

Where one of the two strength rules sets a steel area, the page names it in place of a load combination, and `beam-design.csv` lists it as `one_third_of_top_strength` or `one_fifth_of_largest_end_strength`. The file also gains a column `earthquake_multiple` for the two shear rows of every beam: 2.0 where the governing combination contains the earthquake. The analysis record holds the rules and their lengths under `beam_design.frame_rules`.

![Beam reinforcement of the bundled response spectrum analysis: the reading, the largest top steel, bottom steel and stirrups of every story with the combination behind each, and the rules of the intermediate moment frame](images/workspace-seismic-beam-design.jpg)

**The bundled example.** Both bundled analyses use the intermediate moment frame with f<sub>ck</sub> = 40 MPa, f<sub>y</sub> = f<sub>yt</sub> = 400 MPa and 65 mm to the bar centre, which are example values. The beams are 400 × 700 mm, so d = 635 mm. In the response spectrum analysis the most top steel is in the third story, in the beam on x = 0 between the edge column at y = −6.5 m and the centre column, at the edge column:

| Step | Value |
| --- | --- |
| Dead load moment | 232.4 kN·m in one step, 213.8 kN·m floor by floor |
| Live load moment | 41.2 kN·m |
| Earthquake moment E | 281.5 kN·m, in either sense |
| [Raise for sway](frame-analysis.md#beams-at-columns-that-sway) under (1.7-5) | Q = 0.0686 in the third story and 0.0629 in the fourth, so δ<sub>s</sub> = 1.0737 and 1.0671. The earthquake bends the column below the joint with 155.0 kN·m and the one above with 132.8 kN·m: 0.0737 × 155.0 + 0.0671 × 132.8 = 20.3 kN·m, all for the one beam along Y at this edge column |
| Design moment at the top | (1.7-5): 1.2 × 232.4 + 281.5 + 20.3 + 0.5 × 41.2 = 601.3 kN·m |
| Top steel | **2,992 mm²**, 1.18 % of b·d, with ε<sub>t</sub> = 0.0157 and φ = 0.85 |
| Moment at the bottom from the analysis | (1.7-7): 281.5 − 0.9 × 213.8 = 89.1 kN·m. With only 0.9D the third and the fourth story do not sway. The earthquake reverses the moment, and the least steel of 1.2 M<sub>cr</sub> = 156.2 kN·m would cover it with 736 mm² |
| A third of the top strength | The top steel gives M<sub>n</sub> = 601.3 / 0.85 = 707.4 kN·m, so the bottom has to reach 0.85 × 707.4 / 3 = 200.4 kN·m |
| Bottom steel | **949 mm²** |
| Top steel at midspan | The analysis asks for none. A fifth of the largest strength, 0.85 × 707.4 / 5 = 120.3 kN·m, asks for **564 mm²** |

The shear at the same end:

| Step | Value |
| --- | --- |
| Dead load shear | 158.6 kN in one step, 154.8 kN floor by floor |
| Live load shear | 28.4 kN |
| Earthquake shear E | 84.3 kN, and 6.05 kN from the raise for sway: 20.33 + 18.98 kN·m at the two ends over 6.5 m |
| Design shear | 1.2 × 158.6 + 2 × (84.3 + 6.05) + 0.5 × 28.4 = 385.2 kN. With the earthquake taken once it would be 294.9 kN |
| Shear for the stirrups | V<sub>c</sub> = (√40 / 6) × 400 × 635 = 267.74 kN, so V<sub>s</sub> = 385.2 / 0.75 − 267.74 = 245.9 kN |
| Stirrups | 245,900 / (400 × 635) = 0.968 mm²/mm, or **968 mm²/m**. With the earthquake taken once: 494 mm²/m |
| Hoop spacing | Over 2 × 700 = 1,400 mm from each column face, no more than 635 / 4 = 158.75 mm. A two-legged 10 mm hoop (2 × 71 = 142 mm²) every 140 mm gives 1,014 mm²/m |

Of the 720 places checked for bending, 352 are sized by their moment, 196 by the least steel, 52 by a third of the top strength and 120 by a fifth of the largest strength: with these two rules every face of every beam holds steel. Of the 240 beam ends, 98 need stirrups for strength, 138 the minimum of 395 mm²/m and 4, in the roof story, none; the hoops of 4.3.4 (2) are placed there all the same. No beam is too small and none is deep.

| Story | Top steel | Bottom steel | Stirrups |
| --- | --- | --- | --- |
| 10 | 1,518 mm² | 736 mm² | 395 mm²/m |
| 9 | 2,234 mm² | 918 mm² | 409 mm²/m |
| 8 | 2,406 mm² | 915 mm² | 535 mm²/m |
| 7 | 2,590 mm² | 917 mm² | 652 mm²/m |
| 6 | 2,716 mm² | 937 mm² | 741 mm²/m |
| 5 | 2,850 mm² | 1,060 mm² | 836 mm²/m |
| 4 | 2,956 mm² | 1,190 mm² | 920 mm²/m |
| 3 | 2,992 mm² | 1,262 mm² | 968 mm²/m |
| 2 | 2,935 mm² | 1,250 mm² | 962 mm²/m |
| 1 | 2,501 mm² | 1,005 mm² | 749 mm²/m |

In the first five stories these values hold the [raised end moments of columns that sway](frame-analysis.md#beams-at-columns-that-sway): up to 23.0 kN·m, 5 % on top of the moment without them. The earthquake forces of a beam have no sign, so the raise is added in the unfavourable sense. Where the analysis itself includes [P-Δ](#gravity-and-the-p-δ-effect), as this example does, the effect is counted twice, on the safe side.

The bundled suite of seven records asks for more on the same frame, because its member forces are raised by C<sub>m</sub>: 3,126 mm² of top steel in the third story, 1,579 mm² of bottom steel and 1,187 mm²/m of stirrups in the second. There the two strength rules set 164 of the 720 places, and 124 of the 240 beam ends need stirrups for strength.

**Verification.** The check **Beam design strength** is that of the frame analysis: for every steel area, the design strength found again from the steel by force equilibrium has to equal the design moment within 10<sup>−9</sup>. It is 7 × 10<sup>−15</sup> in the bundled response spectrum analysis and 1 × 10<sup>−14</sup> in the bundled suite. The tests rebuild the design of both records from their stored forces, work the raise at every joint and the doubled-earthquake shear of every beam end out again from the gravity cases and the seismic design forces, and check both strength rules at every face against the nominal strengths of the beam.

**Readings.** Where KDS 14 20 80 leaves room, Windforma states its reading:

- 4.3.3 allows two design shears: (2) from the nominal moment strengths at both ends of the clear span with the gravity shear, or (3) with the earthquake load doubled. Windforma uses (3), because (2) needs the bars that are placed.
- The strengths of 4.3.4 (1) are nominal strengths, M<sub>n</sub> = φM<sub>n</sub> / φ of the required steel. They are worked out from the required areas: where you place more top steel at a column than is required, take a third and a fifth of its strength again.
- "Anywhere along the member" is checked at the three sections of the beam design: both column centre lines and midspan.
- A face that only the two strength rules give steel is not raised to 1.2 M<sub>cr</sub>: KDS 14 20 20, 4.2.2 asks for that where the analysis requires tension steel.
- 4.3.2 (1) sends a frame member with a factored axial force of no more than A<sub>g</sub> f<sub>ck</sub> / 10 to the beam rules of 4.3.4. The floors of the model are rigid in their plane, so its beams carry no axial force.

**Not included.**

- Everything the [beam design of the frame analysis](frame-analysis.md#beam-file-and-limits) leaves out: the slab, the column face, compression steel, deflection, crack width and torsion.
- Slabs and foundations. Columns have a [design of their own](#column-reinforcement), and the joints a [check](#beam-column-joints).
- The shear of 4.3.3 (2) for the intermediate moment frame. The [special moment frame](#special-moment-frame) has a section of its own.
- The grade of the main bars that 4.1.5 asks for in intermediate and special frames.
- Whether the system is allowed. KDS 14 20 80, 4.1.1 (3) and (4) tie the system to the seismic risk: an ordinary moment frame only where it is low, and a special moment frame where it is high. KDS 41 17 00 limits each system by seismic design category and height. Windforma checks neither, and the bundled example is an example of the workflow, not of a permitted system.

The clauses of KDS 14 20 80 were read from an online copy kept by a third party, not from the official publisher; that copy gives 2021 as the year. Check the rules against the edition you design to. The result is a check of required steel areas. It is not a set of drawings, and a licensed engineer has to review it before anything is built from it.

### Column reinforcement

Enter **how many main bars stand along each face** of a column below the four values of the beams, and the same analysis sizes every column for axial force with bending in both directions, slenderness and shear. The entry, the values of every story and the rules are those of the [column reinforcement of the frame analysis](frame-analysis.md#column-reinforcement). This section states what the earthquake adds.

**The earthquake in the forces of a column.** The seismic member forces have no sign, because the earthquake shakes both ways and the peaks of the modes are combined. Windforma adds the axial force of the earthquake to that of the weight in one sense and takes it off in the other, and in each case adds the seismic moments to the size of the gravity moments. In category D the two directions act as 100 % of one with 30 % of the other, and both orders are tried, for the axial force and the two moments together. A suite of records takes the peaks of each record along both directions at once. The peaks need not occur at the same instant, so this is the safe side.

What KDS 14 20 80, 4.3 adds for the columns of an intermediate moment frame:

| Rule | What Windforma does | Clause |
| --- | --- | --- |
| Shear | The design shear is the largest of the load combinations with the earthquake load doubled, with the axial force of the same loading | 4.3.3 (3) |
| Hoops at both ends | Stated on the page: over the largest of a sixth of the clear height, the larger column width and 450 mm, no further apart than half the smaller column width and 300 mm. The code also limits the spacing to 8 diameters of the thinnest main bar and 24 hoop diameters. The first hoop is within half the spacing of the joint | 4.3.5 (2) and (3) |

The columns of an ordinary moment frame follow the general rules alone, as its beams do. Special moment frames and steel frames are refused with the beams.

**The bundled example.** With 4 bars along each face, no column of the bundled response spectrum analysis needs more than the least steel of 4,900 mm². The inner column of the first story works hardest, at 74 %, under 1.2D + 1.6L + 0.5L<sub>r</sub> without the earthquake. Through the first seven stories the doubled shear passes half of what the concrete of some columns carries, so they need the least ties, 692 mm²/m in each direction: 0.0625 × √40 × 700 / 400 mm²/mm, held to 0.35 × 700 / 400 where that is more. The bundled suite has larger member forces and uses up to 87 % of a first-story column. In both, the second to the sixth story sways and its moments are raised by up to 1.17.

**Verification.** The check **Column design strength** integrates the section again, independently, for the governing load of every column. It is 4 × 10<sup>−16</sup> in both bundled analyses. The tests go through every combination, live load, sense and direction of the earthquake for a sample of columns and find no load that asks more than the record says. They also compare the bending strength with a sum over the bar layers, the effective length factors with the alignment chart, the sway of a portal with its closed form, and the raised moments with a calculation by hand.

**Not included.** Everything the [column design of the frame analysis](frame-analysis.md#column-file-and-limits) leaves out, and the shear from the strength of the bars placed that 4.3.3 (2) allows. The ties inside the joints belong to the [joint check](#beam-column-joints). Whether the system may be used for the building is not checked, as for the beams.

### Beam-column joints

Every beam design for an earthquake comes with a check of all joints. The drawing, the values of every story, the rules and their limits are those of the [frame analysis](frame-analysis.md#beam-column-joints). This section states what the earthquake adds for an intermediate moment frame. The joints of an ordinary moment frame are checked as in the frame analysis, with the bars at f<sub>y</sub>.

| Rule | What Windforma does | Clause |
| --- | --- | --- |
| Stress in the beam bars | KDS 41 17 00 asks for the joint shear at the actual bending strength of the beams or the columns. Windforma uses the beams, with the required steel at 1.25 f<sub>y</sub>, the assumption KDS 14 20 80 makes for special moment frames. It is not an upper limit | KDS 41 17 00, 9.5.3; KDS 14 20 80, 4.6.1 (1) |
| Columns stronger than beams | The bending strengths of the columns above and below a joint should add up to more than those of the beams on both sides. At the roof only the column below counts | KDS 41 17 00, 9.5.1 (1) |
| Where they are not | The columns get ties over their full height, no further apart than half the smaller column width, with at least one crosstie in each direction. That is allowed, not a failure | KDS 41 17 00, 9.5.1 (2) |
| Ties in the joint | The least area of KDS 14 20 22, 4.10 (2), at the spacing of the column ends: 8 main bar diameters, 24 tie diameters, half the smaller column width and 300 mm. That spacing is Windforma's safe reading of "the same detail as the column end" | KDS 14 20 80, 4.3.5 (5); KDS 41 20 00, 4.3.2 (1) |
| Hooked beam bars | Besides l<sub>dh</sub>, the straight length of a bar in compression up to the hook and its bend have to fit into the column | KDS 41 17 00, 9.5.4 |

**Columns against beams** needs a column design, so enter the main bars along each column face. The strengths are design strengths. The column is taken at its weakest over the whole range of axial force that the combinations with the earthquake give it, one direction at a time. The beam is taken with as much of its other steel in compression as helps it, which is the unfavourable side. Slab bars, which KDS 14 20 80, 4.5.2 (2) also counts, are not in the values. The [bar arrangement](#bar-arrangement) compares the two again with the bars as placed. `joint-design.csv` gives, in `spare_beam_steel_mm2`, the steel that may be added before the columns stop being the stronger.

**The bundled example.** In the response spectrum analysis the inner joint of the second story at (0, 0) m works hardest, along Y. The bars at the top need 2,505 mm² and those at the bottom 802 mm², so they pull with 1,253 and 401 kN at 500 MPa. Their moments add up to 986 kN·m, and over a height of 4 m the column takes 247 kN of the shear. That leaves 1,407 kN against a design strength of 2,324 kN, 61 %, and room for 1,834 mm² more steel. The columns are stronger than the beams everywhere; the lowest ratio, 604 / 346 = 1.75, is at the roof, where one column stands against two beams with little weight on it. Hooked beam bars up to D25 fit into the edge columns, against D35 in the wind analysis. The bundled suite has larger member forces: 71 %, room for 1,358 mm² and a lowest ratio of 1.68.

**Verification.** The check **Joint design strength** also integrates the governing column strength again over the outline of the compressed concrete, and searches the beam strength directly instead of by formula. The largest difference in the two bundled analyses is 7 × 10<sup>−16</sup>. The tests find the weakest axial force of a sample of columns again on 2,001 points between its limits, compare it with a sum over the bar layers, and confirm at random that steel within the stated room keeps the columns stronger.

**Not included.** Everything the [joint check of the frame analysis](frame-analysis.md#joint-file-and-limits) leaves out. KDS 41 17 00, 9.5.2 also asks for hoops that confine the joints of edge and corner columns, without a number: whether the least ties are enough there is the engineer's decision. The limit on bars that run through an inner joint, 20 or 25 bar diameters in the column depth, belongs to special moment frames and is stated as good practice. When only one direction is shaken, the page says that the other direction is not covered.

### Bar arrangement

Every beam design for an earthquake ends with real bars: their number, size, layers and spacing, and the strength and the joints worked out again with them. The rules, files and limits are those of the [frame analysis](frame-analysis.md#bar-arrangement). For an intermediate moment frame these are added:

| Rule | What Windforma does | Source |
| --- | --- | --- |
| Strength at the columns | With the bars as placed, the bottom strength at a column is at least a third of the top strength there, and every section has at least a fifth of the strongest end. One more bar goes in until that holds | KDS 14 20 80, 4.3.4 (1) |
| Hoops at the beam ends | Over twice the beam depth, no further apart than a quarter of the effective depth, 8 main bar and 24 hoop diameters and 300 mm | KDS 14 20 80, 4.3.4 (2) |
| Hoops at the column ends | No further apart than 8 main bar and 24 tie diameters, half the smaller column width and 300 mm; the ties in the joint as at the ends | KDS 14 20 80, 4.3.5 |
| Columns that are not stronger than the beams | Compared again with the placed bars. Where they are not stronger, ties at half the smaller column width over the full height and a crosstie each way | KDS 41 17 00, 9.5.1 (2) |
| Laps | None where a member may yield: outside the hoops in beams, in the middle of the height in columns. The page says so; positions are not worked out | KDS 41 17 00, 9.3.2 (1) |

An earthquake bends a beam most to one side of its middle, so the bottom bars between the columns are chosen for the largest moment along the whole span, and some reach only one of the two columns. Between the three sections of the analysis the seismic moment is taken as a straight line. The moments of all vibration modes and records are combined from peaks, so the true value lies on or below that line.

The shear still comes from the doubled earthquake load of 4.3.3 (3), one of the two ways the clause allows, and not from the strength of the placed bars.

**The bundled example.** The 400 × 700 mm beams of the response spectrum analysis get D25 bars. Five fit in one layer, so 22 of the 120 beams need a sixth in a second layer. Hoops of D10 stand every 125 or 150 mm at the ends. The columns get 12-D25 with D10 ties every 200 mm at the ends and 275 mm between. With these bars the joint shear rises from 61 to 74 %, and the lowest ratio of columns to beams falls from 1.75 to 1.35, at the roof. The added top bars reach up to 1,950 mm into the span, and the main bars of the beams weigh 15.8 t, 22 % less than if every bar ran through. The bundled suite, with larger forces, needs up to seven bars and hoops every 100 mm, and its joints use up to 84 %.

### Special moment frame

A special moment frame is meant for places where strong earthquakes are likely. It is designed for smaller forces (R = 8 instead of 5), because its beams may bend beyond the strength of their steel many times without breaking. That only works if nothing breaks first, so the code designs its shear from the bars that are placed, not from the forces of the analysis. Choose **Reinforced concrete special moment frame**, enter the strengths and the number of bars along each column face, and Windforma does this in order: the required steel, real bars, the forces those bars can cause, and the hoops for them.

| Step | What Windforma does | KDS 14 20 80 |
| --- | --- | --- |
| Sizes | Concrete of at least 21 MPa; beams at least 250 mm and 0.3 times their depth wide, with a clear span of at least 4 effective depths; columns at least 300 mm wide and no flatter than 0.4. The page lists each limit | 4.1.4, 4.4.1, 4.5.1 |
| Beam steel | At least 1.4 b d / f<sub>y</sub> and 1.2 M<sub>cr</sub> at the top and the bottom everywhere, at most 2.5 %. The bottom strength at a column is at least half of the top, and every section has a quarter of the strongest end | 4.4.2 |
| Beam shear | Both ends of the beam at 1.25 f<sub>y</sub> without reduction factor, in the worse of the two directions, plus the factored weight of the earthquake combinations. Over twice the beam depth from a column the concrete counts for nothing where the earthquake makes up at least half | 4.4.4 |
| Beam hoops | Over twice the beam depth, at most a quarter of the effective depth, 8 bar and 24 hoop diameters and 300 mm apart; half the effective depth between. Every other bar between the corners is held by a leg | 4.4.3 |
| Column steel | 1 to 6 % | 4.5.3 |
| Columns stronger than beams | Design strengths of the columns at a joint at least 1.2 times those of the beams, wherever a column there carries more than A<sub>g</sub> f<sub>ck</sub> / 10. With less, the columns only have to be the stronger (KDS 41 17 00, 9.5.1). A joint that misses 1.2 fails: the code would otherwise leave its columns out of the frame | 4.5.2 |
| Column shear | Both ends at the strength of the column at 1.25 f<sub>y</sub>, the largest over the axial forces of the earthquake, but no more than all beams at that joint can pass on, and at least the shear of the analysis. The concrete counts for nothing at the ends where the axial force falls to A<sub>g</sub> f<sub>ck</sub> / 20 | 4.5.5 |
| Column ties | At the ends enough to hold the core, A<sub>sh</sub> of (4.5-3) and (4.5-4), at most a quarter of the smaller width, 6 bar diameters and s<sub>x</sub> of (4.5-5) apart; between the ends 6 bar diameters and 150 mm. Held bars at most 350 mm apart | 4.5.4 |
| Joints | The ties of the column ends run through. Beam bars at most 1/20 of the column depth thick, 1/25 above 400 MPa, and hooks by (4.6-3). The shear strength of 4.6.3 is written for these joints | 4.6 |

**The bundled frame as a special moment frame.** `windforma analyze-response-spectrum --design-system rc-special-moment-frame --seismic-class i --live-load 2.5 --roof-live-load 1 --concrete-strength 40 --rebar-yield 400 --bar-centre 65 --column-bars 4` designs the same ten stories. The smaller forces need at most five D25 bars at the top of a beam instead of six, but hoops of D10 every 100 mm. The beam with the most shear carries 369 kN when its bars yield. The columns keep 12-D25, now with D16 ties every 100 mm at the ends and 150 mm between, and the joints use at most 56 % of their strength.

**Verification.** The check **Strength of the bars as placed** also integrates the column strengths at 1.25 f<sub>y</sub> a second time over the outline of the compressed concrete. The tests work out the shear of every beam by hand formula, compare a column with a sum over its bar layers, and go through all limits.

**Not included.** Slab bars, which make the beams stronger, raise their shear and ask more of the columns; the grade of the bars, which must be S of KS D 3504 or shown by test to match it (4.1.5); columns that stand on walls (4.5.4 (5)); couplers and welds; laps, whose places and hoops the page describes; and the height limits of KDS 41 17 00. The clauses were read from the same third-party copy as above. A licensed engineer has to review the result.

### Conditions that are checked

KDS attaches conditions to a linear time history and to a response spectrum analysis. The result page lists the ones Windforma can see in the run as **met** or **open**, and the analysis record holds them under `seismic_design.conditions`. An open condition does not stop the run: it tells you what separates the result from the procedure of the code. As long as one is open, the verdict at the top of the page reads **Not a design check yet** instead of a pass, however small the drift is.

| Condition | Met when | KDS 41 17 00:2022 |
| --- | --- | --- |
| Number of records | Always, because design values are refused for fewer than three records. The mean is used with seven or more | §7.3.4.1(1) |
| Scaling level | The required level is at least 117 % for two directions (1.3 × 90 % on the SRSS spectrum) or 90 % for one direction. These are the levels for recorded motions scaled in amplitude | §7.3.4.1(2), (3) |
| Scaling range | The spectra are compared over 0.2 T to 1.5 T or more | §7.3.4.1(2) |
| Long-period transition | T<sub>L</sub> is 5 s | §7.2.2 |
| Both orientations | With two directions: every record also ran with X and Y exchanged | §7.3.4.1(2) |
| Accidental torsion | Always: the seismic force is moved by 5 % of the plan dimension, and the row states whether the plan is torsionally irregular and whether A<sub>x</sub> applies | §7.2.6.4, §7.2.6.5, Table 5.3-1 |
| Sway stability | The weight of the building acts in the analysis (P-Δ), the live load of the floors was entered (0 where there is none), and θ of every story is within θ<sub>max</sub> | Eq. (7.2-14), (7.2-15), §7.3.3.6 |
| Damping | For records: the frame is damped by no more than the 5 % of the design spectrum | §7.3.4.1(2) |
| Both directions | The earthquake was analysed along X and along Y | §8.1.3 |
| Height of the system | An ordinary concrete frame in seismic design category D is no more than 30 m high. The other five systems have no limit | Table 6.2-1, §6.5 |
| Cracked sections | For a concrete frame: drift and stability come from the frame with cracked sections | §7.3.2 (1), §9.8.1 |
| Joints of the steel frame | Never met: the shear deformation of the joint panels is not modelled | §7.3.2 (1) |
| Stiffness of the concrete | For a concrete frame: Young's modulus is within 10 % of the value for the concrete strength you entered, or, without a strength, between 22 and 33 GPa, the range of concrete of 18 to 55 MPa | KDS 14 20 10, Eq. (4.3-2) |
| Weight of the floors | For a concrete frame: every floor weighs at least its beams, its columns and a 90 mm slab, and at most 3 t/m², about 29 kN/m² | KDS 14 20 30, 4.2.2 |
| Sections of the steel frame | Never met: the members are solid rectangles, and a rolled section of the same outline is several times more flexible | |
| Live load and snow in the seismic weight | Shown for storage and for heavy snow: the mass holds the share the code counts | §7.2.1 |

The number of records, the scaling rows, both orientations and damping belong to a suite of records; the other rows apply to both methods. A response spectrum analysis has three rows of its own:

| Condition | Met when | KDS 41 17 00:2022 |
| --- | --- | --- |
| Modes included | The combined modes move at least 90 % of the mass in each direction. Windforma combines all modes, so this is met | §7.3.3.1(1) |
| Combination of the modes | The modes are combined by CQC, or by SRSS while no two modes that each move at least 1 % of the mass in one direction have periods within 25 % of each other | §7.3.3.5(1) |
| Level of the spectrum | The scale factor of every analysed direction is at least 1, so the design spectrum acts at full size | Eq. (7.3-3) |

### Readings and limits

Where the code leaves room, Windforma states its reading:

- C<sub>m</sub> is found for each direction from the design value of the base shear of the suite, and applied to the design values of that direction.
- Drift is taken at the plan edge that moves most. KDS names the drift at the mass centre, and at the corners for plan irregularity H-1 in seismic design categories C and D (§7.2.8.1); the edge value is never smaller. The design drift includes the accidental torsion.
- Eq. (7.2-14) divides by C<sub>d</sub> the drift that Eq. (7.2-13) multiplied by C<sub>d</sub> / I<sub>E</sub>. Read to the letter, that leaves the elastic stability coefficient divided by I<sub>E</sub>, so that a more important building would count as more stable. The ratio of the P-Δ push to the resistance of the story does not depend on I<sub>E</sub>, so Windforma does not divide by it. That is up to 1.5 times the value by the letter, on the safe side.
- The vertical load P<sub>x</sub> of Eq. (7.2-14) is the sum of the vertical loads with factors of no more than 1.0. With a live load entered, Windforma takes 1.0 D + 1.0 L + the larger of L<sub>r</sub> and S on every floor, but no less than the entered gravity load factor times the floor weight. The same load acts in the P-Δ analysis.
- §7.3.3.6 says for the response spectrum method that P-Δ is not considered again when the analysis includes it. Windforma reads the same for a time history, so a run with P-Δ does not amplify its drift a second time. Without P-Δ the stability condition stays open.
- KDS asks for CQC when the periods of successive modes lie within 25 %. Windforma looks at successive modes among those that move at least 1 % of the mass in the analysed direction, because a mode that does not respond to that direction adds nothing to the combination.
- The period that step 4 compares with C<sub>u</sub> T<sub>a</sub> is, for a response spectrum analysis, the period of the mode with the largest mass share in that direction.

What the design values do not include:

- The vertical seismic force (§8.1.4) and the special seismic loads with the overstrength factor Ω<sub>0</sub> (§8.1.2.3). They apply to cantilevers and prestressed members, to columns that carry a wall or a column that stops above them, and to members that collect forces for walls. The frame model, with a column at every grid crossing of every story and beams only between columns, has none of these. If the building has, design them separately.
- The plan and vertical irregularities of Tables 5.3-1 and 5.3-2 other than the torsional irregularity H-1. A first story much higher than the others can be a soft story (V-1) or a weak one (V-5), and §8.3.1 limits the height of a building with a weak story: check it when the first story is high.
- Member design, other than the beams, columns and joints of a concrete frame. A response spectrum analysis and a suite of records state the seismic member forces ([Member forces in two directions](#member-forces-in-two-directions), [Member forces from ground motion records](#member-forces-from-ground-motion-records)) and, with a live load, their strength design load combinations with gravity ([Member forces with gravity loads](#member-forces-with-gravity-loads)). With the material strengths they also size the [beams](#beam-reinforcement) and, on request, the [columns](#column-reinforcement) of a concrete moment frame and check its [joints](#beam-column-joints). They also place the [bars](#bar-arrangement). Steel members stay with you.
- Systems other than the six moment frames above. Walls, braced frames and dual systems are not offered.
- The alternatives for the approximate period: two thirds of the formula for moment frames whose infill walls stiffen them, and 0.1 N for moment frames of up to 12 stories (Eq. 7.2-7). The plain formula is always used.
- The reduction factor τ that Eq. (7.2-12) applies to the overturning moment of the equivalent static method.
- The other scaling levels of §7.3.4.1(2), 110 % for spectrally matched motions and 80 % for motions from a site response analysis. The scaling condition assumes recorded motions scaled in amplitude.
- Nonlinear analysis. The conversion belongs to the linear procedure, and KDS does not reduce a nonlinear time history by R.

The factors were read from the October 2022 edition of KDS 41 17 00. Confirm them, and every condition above, in the edition you design to.

## Gravity and the P-Δ effect

When a floor sways, the weight above it no longer sits straight over the columns. The weight P, moved sideways by the story drift Δ, pushes the story further over with a moment P × Δ. A frame that carries its weight is therefore softer than the same frame without it: periods lengthen, drifts grow and the columns carry more shear. Engineers call this the P-Δ effect.

The earthquake form includes it by default. Choose **Leave out** under **Weight of the building (P-Δ)** for a first-order run.

| Input | Meaning |
| --- | --- |
| Weight of the building (P-Δ) | **Include** lets the weight of every floor act on the columns. **Leave out** runs the frame without gravity |
| Gravity load (× floor weight) | The weight of a floor is its mass times 9.80665 m/s². With a live load entered for the load combinations, the full dead, live and roof loads act, and the factor only counts where it asks for more. Below 1 the stability condition stays open |

**What the model does.** The weight of each floor is shared among the column lines by tributary plan area: a line carries the floor strip that reaches halfway to its neighbours. At every column line a pin-ended strut carries that weight down to the ground through the OpenSees `PDelta` transformation, and the rigid floors tie the struts to the frame. The beams and columns of the frame keep the first-order `Linear` transformation. The axial force in a strut is the weight above it and does not change during the record, so the model stays linear and the exact-solution check still applies.

**The independent solution.** The weight P above a story of height h removes the stiffness P / h from the sway of that story. With the share s<sub>j</sub> of the weight on column line j at plan offset (ξ<sub>j</sub>, η<sub>j</sub>) from the mass centre, the story block of the geometric stiffness for the relative motion (u<sub>x</sub>, u<sub>y</sub>, θ<sub>z</sub>) of its two floors is

```text
         P        |  1     0     −η_j        |
K_G  =  ---  Σ s_j|  0     1      ξ_j        |
         h    j   | −η_j   ξ_j   ξ_j² + η_j² |
```

Windforma assembles these blocks in NumPy, subtracts them from the condensed elastic floor stiffness and solves K − K<sub>G</sub> with the same independent Newmark and exact modal solutions as a first-order run. The torsional term is included, so a frame with uneven column lines is covered.

**Stability coefficient.** For each story and direction the result lists θ = P Δ / (V h): the weight above the story times its first-order drift, divided by the story shear times the story height. The drift and shear come from lateral forces in proportion to floor mass times height, applied to the frame without gravity. This is the stability coefficient of ASCE 7-16 §12.8.7, in which the deflection amplification factor and the importance factor cancel for an elastic analysis.

| θ | Reading |
| --- | --- |
| At most 0.10 | ASCE 7-16 lets P-Δ be left out. Including it changes the result only slightly |
| Above 0.10 | P-Δ must be considered, as this analysis does. ASCE 7-16 also caps θ at 0.5 / (β C<sub>d</sub>), never more than 0.25, which depends on the structural system and is not checked here |
| Above 0.25 | Above the highest value ASCE 7-16 accepts for any system. Stiffen the frame |

The limits were taken from ASCE 7-16. KDS 41 17 00 and other codes use a coefficient of the same form; confirm the limits in the edition you design to.

![The gravity section of the ten-story example: gravity load, period with and without P-Δ, and the stability coefficient of every story](images/workspace-time-history-gravity.jpg)

The result also states the first period with and without P-Δ and the factor on the gravity load at which the frame would buckle sideways. A run stops with a message when the entered gravity load reaches that factor. In the bundled ten-story time history the first period grows from 1.365 s to 1.378 s (0.9 %), the largest θ is 0.023 and the frame would buckle at 50 times its weight. The analyses of the same frame with a live load carry 17 % more on the columns: θ is 0.027 there with full sections and 0.063 with cracked ones.

**What changes in the results.** Displacements, drifts and accelerations are those of the softened frame. Story shear is the force the columns of the frame carry, so it includes the P-Δ shear P Δ / h of the weight above. The overturning moment includes the moment of the floor weights about their displaced positions.

Limits of the P-Δ model:

- Only the sway of whole stories is covered. Bowing of a member between its ends (P-δ) is not.
- The weight on each column line stays constant. The change of column axial force from overturning is not fed back into the stiffness. In a pure sway it cancels over a story.
- Gravity does not bend the beams or shorten the columns, so member forces from gravity itself are not part of the result.
- Vertical ground motion is not included.
- The gust time history and the static frame analysis remain first-order.

## What the result contains

| Result | Meaning |
| --- | --- |
| Peak roof displacement | Largest movement of the roof mass centre. For earthquakes it is relative to the ground |
| Peak story drift | Largest difference between two neighbouring floors divided by the story height, taken at the plan edge so floor rotation counts |
| Peak base shear | Largest total horizontal force in the first-story columns, also given as a share of the building weight |
| Peak roof acceleration | Absolute acceleration for earthquakes (ground plus structure). In milli-g for wind, the quantity comfort criteria limit |
| Story table | Peak displacement, drift, acceleration and story shear for every story and direction |
| Response spectrum | Peak pseudo-acceleration of a simple oscillator for 80 logarithmically spaced periods from 0.05 s to 6 s at the model damping, with the first mode marked. The periods are stated to six significant figures, so every computer evaluates the same values. The exact response to a record that varies linearly between samples is evaluated at 40 or more instants per oscillator period, so a peak between two samples is not missed. A record that would need more than 480,000 evaluation steps is evaluated more coarsely, and the analysis record states the value used as `points_per_shortest_period` |
| Design spectrum scaling | When requested: the scale factor, the controlling period, the building period of each direction, and the scaled record spectrum against the design spectrum |
| Gravity and sway stability | When P-Δ is included: the gravity load on the columns, the first period with and without it, the stability coefficient θ of every story and direction, and the factor on the gravity load at which the frame would buckle sideways |
| Drift check | Each story against the limit you entered, with the governing story |
| Largest member forces | For an earthquake record: the largest elastic force of the columns and beams of every story during the record, and `member-forces.csv` with every force of every member. [Member forces from ground motion records](#member-forces-from-ground-motion-records) |
| Record suite | With several records: the design value of every response and the spread between the records. [Suite results and files](#suite-results-and-files) |
| Design values | For a suite with a structural system and a seismic class: story shears, displacements, drifts and member forces converted to the design values of KDS 41 17 00:2022, and with a live load their combinations with gravity. [Design values](#design-values-to-kds-41-17-002022) |

Tables show magnitudes. The analysis record keeps the sign and time of every peak.

### Print the calculation report

Choose **Print report** on a result page, or print from the browser, and save the result as a PDF or send it to a printer. The page is laid out again for paper rather than scaled down from the screen.

![Print layout of a time history: the report sheet, the peak values, what the result says, the frame at its largest roof movement and the drift profile](images/workspace-print-report.jpg)

| On paper | What it is |
| --- | --- |
| Report sheet | The analysis, the Windforma and OpenSees versions, the time of printing, and the analysis record with its SHA-256 fingerprint. Lines for **Prepared by**, **Checked by** and **Date** are left empty for signatures |
| 3D figure | A still of the frame with the display, the instant and the exaggeration written beneath it. A time history prints the instant you chose with the time slider or a chart. If you chose none, it prints the instant at which the roof is furthest from rest in the stored history. A vibration mode prints at full swing |
| Charts and tables | Charts are drawn again at the width of the paper, and every table fits the page. A table that would be too wide is set in smaller type |
| Left out | Navigation, buttons, upload forms, playback controls and the list of download links |
| Page foot | The page number and the page count |

The fingerprint ties the paper to one file. Download the analysis record from **Analysis files** on the same page (`time-history.json`, `suite.json` or `frame-response.json`) and compare its SHA-256 with the one printed:

```bash
sha256sum time-history.json
```

On macOS use `shasum -a 256 time-history.json`, and on Windows `certutil -hashfile time-history.json SHA256`. The record in turn lists the SHA-256 of each input file, so a printed report can be traced back to the ground motion and the model that produced it.

Limits of the printed report:

- It was checked in Chromium, the engine of Chrome and Edge, on A4 paper. Firefox and Safari were not checked.
- The page number in the foot needs a browser that prints CSS page-margin boxes. Where it is missing, switch on headers and footers in the print dialog.
- It prints what the page shows. It is a record of one analysis and not a design check: the [assumptions and limits](#assumptions-and-limits) apply unchanged.

## Gust time history from CFD story loads

Gust loading starts from a [frame analysis](frame-analysis.md) of a solved case. Open the saved frame analysis, find **Gust time history**, choose the built-in sample or upload a CSV with `time_s` and `along_wind_m_s` columns, and choose **Run gust time history**.

Every story load is multiplied by (U / Ū)², the squared ratio of the wind speed to the record mean. The record mean therefore reproduces the CFD loads, and the analysis starts from static equilibrium under the first sample. Results add the mean, standard deviation and peak of the roof displacement.

![Wind speed, base shear and roof acceleration histories of the tower in gusting wind](images/workspace-gust-history.jpg)

The built-in wind record is synthetic: a von Kármán spectrum with a 20 m/s mean, 120 m length scale and about 15 % turbulence intensity over three minutes. Use a measured record or a longer synthetic one for study work. [Inspect a wind record](wind-record.md)

## How each run is verified

| Check | Passes when |
| --- | --- |
| Support reactions and story shear | Reactions balance a reference lateral load and every story's column shears equal the load above |
| Rigid floors | Every column top follows its floor within 1 × 10⁻⁹ |
| Reciprocity | The floor flexibility matrix is symmetric within 1 × 10⁻⁹ |
| Vibration modes | OpenSees frequencies match the condensed floor model within 1 × 10⁻⁶. With P-Δ this holds for the frame without gravity and for the frame under gravity |
| Gravity (P-Δ) | Only when P-Δ is included: under gravity and a reference lateral load, the floor displacements and the story shears carried by the frame columns in OpenSees match the independent geometric stiffness within 1 × 10⁻⁶ |
| Solver agreement | The OpenSees Newmark history matches an independent NumPy Newmark solution of the condensed floor model at every step within 1 × 10⁻⁶. A floor motion that stays below 1 × 10⁻⁹ m or 1 × 10⁻¹⁰ rad, such as the rotation of a symmetric frame, must agree within that floor and is left out of the reported relative difference |
| Time step accuracy | Peak displacements and drifts match the exact solution for a record that varies linearly between samples within 2 % |
| Member forces | Only for an earthquake record: for every vibration shape of the floors, the column forces of every story balance the floor forces above it within 1 × 10⁻⁶ |
| Member force peaks | Only for an earthquake record: the largest force of every column and beam end, rebuilt from the floor motion of every step, matches the envelope that OpenSees records in that member during the run within 1 × 10⁻⁶ of the largest force. [Member forces from ground motion records](#member-forces-from-ground-motion-records) |
| Spectrum scaling | Only when a design spectrum is entered: an independent Newmark oscillator at the controlling period reaches the required level within 1 % |
| Suite scaling | Only for a suite scaled by its average: independent Newmark oscillators, one for every scaled record, reach the required level on average within 1 % at the controlling period |
| Cracked frame | Only for the design values of a concrete frame: the frame with [cracked sections](#cracked-sections) passes the checks of the first frame again, and for records two independent time integrations of it agree on every peak within 2 % |
| Modal response | Only for a response spectrum analysis: OpenSees, loaded with the inertia forces of one mode at a time, gives the floor displacements and the story shears of the modal solution within 1 × 10⁻⁶. Enough modes are solved to cover 99 % of the mass in each direction |
| All of the mass | Only for a response spectrum analysis: the modes together reproduce a uniform push on every floor within 1 × 10⁻⁹, so no mass is left out of the combination |

The checks down to solver agreement show that the two programs solve the same equations. The time step check is different: it compares the numerical method with the exact modal solution, so a time step that is too coarse fails even though both solvers agree.

**How the time step is chosen.** The analysis starts from 25 steps per period of the mode that brings the effective mass to 90 %. Before OpenSees runs, the independent Newmark solution and the exact solution are compared at that step. If their peaks differ by more than 2 %, the step is halved and the comparison repeated, up to four times and never beyond 120,000 steps. OpenSees then runs once at the step that was found, and its own result is checked against the exact solution as before. The analysis record states the number of halvings as `time_step_refinements`; the field is absent when the first step was fine enough. A step you set yourself with `steps_per_sample` is never changed.

A response spectrum analysis runs the checks down to Gravity (P-Δ) and its own two. It has no time steps, so solver agreement and time step accuracy do not apply. The combination rule itself is a statistical estimate of the peak. It is stated on the page, and tested against its published formula, but it cannot be verified against a second solver the way the modal response can.

A record is marked verified only when every check passes. The workspace shows a warning above the results when the time step check fails.

## Command line

The workspace runs the same commands and stores their output unchanged, so a saved analysis and a command-line run with the same inputs are byte-identical on the same computer. Between computers the last digits can differ, because processors and linear algebra libraries round differently; every analysis repeats its verification checks wherever it runs.

```sh
windforma analyze-ground-motion \
  --model building.json \
  --record-x RSN6_H1.AT2 --record-y RSN6_H2.AT2 \
  --drift-limit-pct 1.5 > time-history.json
```

```sh
windforma analyze-gust \
  --case runs/my-tower --loads story-loads.csv \
  --schedule node-schedule.csv --model frame-model.json \
  --wind wind-speed.csv > gust-history.json
```

To scale the records to a design spectrum, add the three values of the spectrum. The range and level are optional and default to 0.2 to 1.5 times the building period and a ratio of 1:

```sh
windforma analyze-ground-motion \
  --model building.json \
  --record-x RSN6_H1.AT2 --record-y RSN6_H2.AT2 \
  --design-sds 0.5 --design-sd1 0.3 --design-long-period 5 \
  --scaling-range 0.2 1.5 --scaling-ratio 1.17 > time-history.json
```

The record then holds a `spectrum_scaling` object with the target, the period range, the factor, the controlling period and both spectra, and each component lists its total scale.

To run a suite, list the files of every record in the same order for both directions:

```sh
windforma analyze-ground-motion-suite \
  --model building.json \
  --records-x kobe-x.at2 northridge-x.at2 chichi-x.at2 \
  --records-y kobe-y.at2 northridge-y.at2 chichi-y.at2 \
  --names Kobe Northridge Chi-Chi \
  --design-sds 0.5 --design-sd1 0.3 --design-long-period 5 \
  --drift-limit-pct 1.5 --reports-dir reports > suite.json
```

The command prints the suite record. `--reports-dir` names a new or empty folder that receives the full time history of every record as `record-01.json`, `record-02.json` and so on; the suite record lists the SHA-256 of each. `--scaling each-record` scales every record on its own instead of the average, `--names` defaults to the file names, and `--format story-csv` prints the story table. `--exchange-components` runs every record a second time with its X and Y files exchanged and writes those records as `record-01-exchanged.json` and so on. The design spectrum, drift limit and `--require-within-limit` options work as for one record, with the drift limit applied to the design values.

For the [design values of KDS 41 17 00:2022](#design-values-to-kds-41-17-002022) add the structural system and the seismic class to a suite of three or more records with a design spectrum:

```sh
windforma analyze-ground-motion-suite \
  --model building.json \
  --records-x kobe-x.at2 northridge-x.at2 chichi-x.at2 \
  --records-y kobe-y.at2 northridge-y.at2 chichi-y.at2 \
  --design-sds 0.5 --design-sd1 0.3 --design-long-period 5 \
  --scaling-ratio 1.17 --exchange-components \
  --design-system rc-special-moment-frame --seismic-class i > suite.json
```

`--design-system` takes `rc-special-moment-frame`, `rc-intermediate-moment-frame`, `rc-ordinary-moment-frame`, `steel-special-moment-frame`, `steel-intermediate-moment-frame` or `steel-ordinary-moment-frame`, and `--seismic-class` takes `special`, `i` or `ii`. The suite record then holds a `seismic_design` object with every step, and `--format design-csv` prints the design values of every story. `--format members-csv` prints the [design force of every column and beam](#member-forces-from-ground-motion-records) with the peak of every record. `--live-load 2.5 --roof-live-load 1` adds the gravity loads in kN/m², `--parking-or-assembly` keeps the full live load in the combinations with the earthquake, and `--format combinations-csv` prints every load combination of every member. With a reinforced concrete moment frame and the gravity loads, `--concrete-strength 40 --rebar-yield 400 --bar-centre 65` sizes the [reinforcement of every beam](#beam-reinforcement) and `--format beams-csv` prints it; `--column-bars 4` adds the [columns](#column-reinforcement) with that many bars along each face, and `--format columns-csv` prints them; `--format joints-csv` prints the check of every [joint](#beam-column-joints), which a beam design always includes; `--format beam-bars-csv` and `--format column-bars-csv` print the [bars placed](#bar-arrangement), `--format beam-cutoffs-csv` where the beam bars end; their sizes `--beam-bar`, `--column-bar` and `--tie-bar` can set; `--stirrup-yield` defaults to the yield strength of the main bars. The drift limit of `--drift-limit-pct` and `--require-within-limit` still refer to the elastic design values.

A response spectrum analysis takes the same building model and the three values of the design spectrum:

```sh
windforma analyze-response-spectrum \
  --model building.json \
  --design-sds 0.5 --design-sd1 0.3 --design-long-period 5 \
  --drift-limit-pct 1.5 \
  --design-system rc-intermediate-moment-frame --seismic-class i \
  --live-load 2.5 --roof-live-load 1 > response-spectrum.json
```

`--seismic-zone 1 --site-class s4` takes the place of the three `--design-…` options and works the spectrum out for a [site in Korea](#design-spectrum-of-a-site-in-korea); the same options work with `analyze-ground-motion` and `analyze-ground-motion-suite`, where they give the spectrum the records are scaled to. `--map-acceleration` supplies S from the hazard map in g, `--stiff-deep-soil` the 80 % of F<sub>v</sub> for site class S4 on soil of 360 m/s or more, and `--bedrock-depth-unclear` the 110 % for site class S5. To see the worksheet alone, without an analysis and without the structural extra:

```sh
windforma design-spectrum --seismic-zone 1 --site-class s4
```

The directions are the keys of `record_scale` in the model, and each factor multiplies the spectrum. `--combination srss` replaces CQC. `--format story-csv` prints the combined response of every story, `--format modes-csv` every mode with its period, spectral acceleration, mass share and base shear, and `--format design-csv` the design values of every story. With a design system, `--live-load 2.5 --roof-live-load 1` combines the member forces with gravity loads in kN/m², `--parking-or-assembly` keeps the full live load factor, `--roof-in-use` makes the load of the roof an [ordinary live load](#a-roof-that-people-use), `--storage` checks that the [mass](#mass-and-permanent-mass) holds a quarter of the live load, and `--format combinations-csv` lists the combined forces of every member. The beam and column options work as for a suite, `--format beams-csv` and `--format columns-csv` list the required reinforcement of every beam and every column, `--format joints-csv` the check of every joint, `--format beam-bars-csv` and `--format column-bars-csv` the bars placed, and `--format beam-cutoffs-csv` where the beam bars end. Without arguments the command analyses the bundled ten-story frame under S<sub>DS</sub> = 0.5 g, S<sub>D1</sub> = 0.3 g and T<sub>L</sub> = 5 s; add `--drift-limit-pct 1.5 --design-system rc-intermediate-moment-frame --seismic-class i --live-load 2.5 --roof-live-load 1 --concrete-strength 40 --rebar-yield 400 --bar-centre 65 --column-bars 4` to reproduce the bundled example. In `modes-csv` and in the record, `participation_factor` belongs to the mode shape scaled to 1 at the roof in the analysed direction, so the factors of all modes add up to 1.

Run `analyze-ground-motion` or `analyze-gust` without arguments to reproduce its bundled example. Without arguments, `analyze-ground-motion-suite` runs the seven bundled records as supplied; add `--design-sds 0.5 --design-sd1 0.3 --design-long-period 5 --drift-limit-pct 1.5 --design-system rc-intermediate-moment-frame --seismic-class i --live-load 2.5 --roof-live-load 1 --concrete-strength 40 --rebar-yield 400 --bar-centre 65` to reproduce the bundled suite. Add `--format history-csv` for floor displacement and drift histories, `--format members-csv` for the largest force of every column and beam during one record, or `--require-within-limit` to exit with status 2 when a story exceeds the drift limit. All of them need the structural extra: `python -m pip install 'windforma[structural]'`.

The building model for `analyze-ground-motion` is version 1 JSON:

```json
{
  "schema_version": 1,
  "story_heights_m": [4.0, 4.0, 4.0],
  "story_mass_kg": [220000, 220000, 180000],
  "column_lines_x_m": [-6.0, 0.0, 6.0],
  "column_lines_y_m": [-6.5, 0.0, 6.5],
  "youngs_modulus_pa": 30000000000.0,
  "poisson_ratio": 0.2,
  "column_width_x_m": 0.7,
  "column_depth_y_m": 0.7,
  "beam_width_m": 0.4,
  "beam_depth_m": 0.7,
  "damping_ratio": 0.05,
  "p_delta_gravity_factor": 1.0,
  "modes": 9,
  "record_scale": {"x": 1.0, "y": 1.0},
  "steps_per_sample": null
}
```

`story_permanent_mass_kg` is optional: one value per story, no more than its mass, when a part of the mass is [not permanent](#mass-and-permanent-mass).

`p_delta_gravity_factor` is optional. It puts that multiple of every floor weight on the columns as described under [Gravity and the P-Δ effect](#gravity-and-the-p-δ-effect); leave the field out for a first-order analysis. The record then holds a `p_delta` object with the floor loads, the share of each column line, the first-order periods, the stability coefficient of every story and the buckling factor.

Set `steps_per_sample` to a whole number to override the automatic time step. The time step check still applies, and a step you set is not refined.

### Follow a long run from a script

Set `WINDFORMA_PROGRESS=1` to receive a line on standard error when each stage starts, and about 200 more spread over the transient analysis. The workspace reads the same lines to draw its progress sheet. The result on standard output is byte-identical with and without the variable.

```text
windforma-progress {"stage": "model"}
windforma-progress {"stage": "transient", "done": 1200, "total": 2400}
windforma-progress {"stage": "report"}
```

A response spectrum analysis reports `model`, `gravity` when P-Δ is included, `modes`, `verification`, `members`, `torsion`, `cracked` for the design values of a concrete frame, `loads` with a live load, and `report`.

Stages of a time history are `transfer` for a gust analysis, `model`, `gravity` when P-Δ is included, `scaling` when a design spectrum is given, `reference` for the independent and exact solutions that settle the time step, `transient`, `spectrum` for an earthquake and `report`. The workspace gives the transient stage 85 % of its ring, close to its measured share of the run time in the bundled two-direction example, and shares the rest between the stages that follow. The ring estimates work done. No result depends on it.

A suite reports the record it is working on as the stage and the step inside that record as `part`, then `statistics` and `report`:

```text
windforma-progress {"stage": "record-2", "part": "transient", "done": 1200, "total": 2000}
windforma-progress {"stage": "statistics"}
```

## Assumptions and limits

| Topic | What the model does |
| --- | --- |
| Material | Linear elastic members. No yielding or hysteresis, so results hold only while the structure stays elastic. Cracks count only in the [design values of drift and stability](#cracked-sections) of a concrete frame |
| Floors and supports | Rigid diaphragms with three degrees of freedom per floor (two translations and rotation), fixed column bases |
| Gravity | An earthquake run includes the linearised story P-Δ effect of the floor weights unless it is left out. Member bowing (P-δ) and member forces from gravity itself are not modelled. Gust runs carry no gravity |
| Damping | Rayleigh damping equal to the entered ratio at the first period T₁ and at T₁ / 5. Modes between those periods have slightly less damping. A response spectrum analysis uses the 5 % of the design spectrum for every mode |
| Ground motion | The same horizontal acceleration under every column. No vertical motion and no soil–structure interaction |
| Start of the record | Both solvers start at rest with zero acceleration. A record that begins with a large acceleration is caught by the time step check |
| Gust loading | Quasi-steady and fully correlated: all floors gust together. This overstates along-wind gust loads on a large building. Vortex shedding, across-wind and torsional buffeting and aerodynamic damping are not modelled |
| Design use | One record is not a design check, scaled or not. A suite gives the mean or the largest response that codes ask for, and a response spectrum analysis the combined peak response to the design spectrum. For KDS 41 17 00:2022 both give the design values that follow, but the records still have to be selected for the site, and the response combined with gravity loads and the other requirements of the code. [What the design values do not include](#readings-and-limits) Gust results do not replace a code gust factor or a wind tunnel study |

Stored histories keep at most 30,000 floor samples per analysis. Peaks are always taken from every analysis step.
