# Riak iOS app: design

Status: agreed (2026-11-30). Nothing here is built yet.
Decisions so far: native iOS look (system fonts, grouped cards, Swift Charts, light and dark mode), iOS 17 minimum, no Figma (straight from this wireframe to SwiftUI previews).

The app's job is the part Open-Meteo doesn't do: **tell a surfer whether Uluwatu is worth it in the next 24 hours, and when.**

---

## 1. Screen and flow

One screen. Pull to refresh. No tabs, no settings, no onboarding.

```
┌──────────────────────────────────────┐
│ Uluwatu                     ⟳        │  nav title + refresh
│                                      │
│ ┌──────────────────────────────────┐ │  ① Verdict card
│ │ GOOD  6–9am                      │ │     best window, big
│ │ Wind turns onshore after 11am    │ │     one-line warning
│ │ 1.6 m · 14 s SW · offshore ESE   │ │     conditions at window start
│ └──────────────────────────────────┘ │
│                                      │
│ ┌──────────────────────────────────┐ │  ② Next 24 hours
│ │ 2m ┤      ╭──╮                   │ │     line: wave height (m)
│ │    ┤  ╭───╯  ╰──╮                │ │     dashed rule: now
│ │ 1m ┤──╯         ╰────            │ │     strip below: one colour
│ │    ▇▇▇▇▇▆▆▃▃▂▂▂▂▃▃▃▂▂▂▂▂▂▂▂       │ │     block per hour = rating
│ │    6a   9a   12p   3p   6p  …    │ │     night hours dimmed
│ └──────────────────────────────────┘ │
│   tap/drag on chart → hour detail    │
│                                      │
│ ┌──────────────────────────────────┐ │  ③ Hour detail (follows the
│ │ 7am · Good 7/10                  │ │     chart selection; defaults
│ │ ✓ Size 1.6 m            +2       │ │     to the current hour)
│ │ ✓ Period 14 s           +2       │ │     = the score breakdown
│ │ ✓ Swell SW 215°         +2       │ │
│ │ ✓ Wind 9 km/h ESE off   +3       │ │
│ │ ✗ Tide low, rising      +0       │ │
│ └──────────────────────────────────┘ │
│                                      │
│ ┌──────────────────────────────────┐ │  ④ Conditions now
│ │ Swell   1.6 m  14 s  SW ↗        │ │     three rows, SF Symbols
│ │ Wind    9 km/h  gust 18  ESE ↗   │ │     arrows rotate to direction
│ │ Tide    0.4 m, rising (high 11am)│ │
│ └──────────────────────────────────┘ │
│                                      │
│ Source: Open-Meteo forecast          │  ⑤ Footer, small grey text
│ Weekly model check (30 Nov): no      │
│ model beat Open-Meteo                │
│ Updated 07:12 WITA                   │
└──────────────────────────────────────┘
```

States:

| State | What shows |
|---|---|
| Loading (first launch) | Cards with `.redacted(reason: .placeholder)` |
| Loaded | As above |
| Refresh failed, old data cached | Old data + yellow line "Couldn't refresh, showing 07:12" |
| Failed, nothing cached | `ContentUnavailableView` with a Retry button |
| No good window today | Verdict reads "No good window. Best: Fair 7–8am" or "Flat" |

Times are shown in **WITA (Asia/Makassar, UTC+8)**. Everything inside the app stays in UTC; convert only in the views.

Why ③ matters for a portfolio: every rating is explainable from the screen itself. No black box.

---

## 2. Surf rating for Uluwatu

A score from 0 to 10 for each hour: five parts, each with a few plain thresholds. Each part also returns a short reason string, and that's what ③ shows.

All constants live in one `UluwatuSpot` struct, so tuning them is one edit.

### The five parts

| Part | Input | Points | Why |
|---|---|---|---|
| **Size** | displayed `wave_height` (model or Open-Meteo) | < 0.7 m → 0 · 0.7–1.2 → 1 · 1.2–2.8 → 2 · > 2.8 → 1 ("big, experienced only") | Uluwatu needs about a metre to break properly. Very big days close out the inside. Using the *displayed* height means a Core ML model, once it passes, really does change the rating. |
| **Period** | `swell_wave_period` | < 10 s → 0 · 10–13 s → 1 · ≥ 13 s → 2 | Long-period groundswell wraps onto the reef with power. Short wind swell is mushy. |
| **Swell direction** | `swell_wave_direction` (degrees it comes *from*) | 195–240° (SSW–SW) → 2 · 170–195° or 240–260° → 1 · otherwise → 0 | SW swell lines up with the reef. Straight S is OK. W starts to miss. |
| **Wind** | `wind_speed_10m`, `wind_direction_10m` | see below, 0–3 | Wind is what most often ruins a session, so it gets the most points. |
| **Tide** | `sea_level_height_msl` | in the top 60% of today's range → 1 · else 0 | Several sections (and getting in and out by the cave) want mid to high tide. |

**Wind (0–3).** Let `d` = the smallest angle between the wind's "from" direction and `offshoreFrom = 110°` (ESE, the SE trades).

| Wind | Points | Label |
|---|---|---|
| speed < 8 km/h, any direction | 3 | glassy |
| d ≤ 45° (offshore) | 3, or 2 if speed ≥ 35 km/h | offshore |
| 45° < d ≤ 90° | 2 if speed < 20, else 1 | cross-offshore |
| 90° < d ≤ 135° | 1 if speed < 15, else 0 | cross-onshore |
| d > 135° | 0 | onshore |

Decided: `offshoreFrom = 110°`, from the local knowledge that the SE trades blow offshore at Uluwatu. ENE (≈ 70°) would be the strict geometric offshore for a WSW-facing coast. That was considered and not chosen; it stays one constant if you ever revisit it.

**Gate.** If `wave_height < 0.5 m`, the hour is "Flat" and scores 0 no matter what else is true.

### Labels

| Score | Label | Colour |
|---|---|---|
| Flat (gate) | Flat | `.gray` |
| 0–3 | Poor | `.red` |
| 4–5 | Fair | `.orange` |
| 6–7 | Good | `.green` |
| 8–10 | Great | `.teal` |

### Best window and the wind warning

1. Keep only daylight hours (sunrise to sunset, from the Forecast API's `daily=sunrise,sunset`).
2. Find runs of consecutive hours with label ≥ Good. Pick the run with the highest mean score, and the longer run on a tie.
3. If there's no Good run, use the best Fair run and word the card as "No good window. Best: Fair 7–8am".
4. Warning: the first daylight hour after the window where the wind label becomes cross-onshore or onshore → "Wind turns onshore after 11am". If the window ends for another reason, name that part instead ("Tide drops after 10am"), using the part that lost the most points.

### Known limits (worth one line in your README)

- It's a rule-based heuristic, not trained on surf reports.
- Open-Meteo's grid cell is offshore (−8.875, 115.042 for marine), so it sees the open-ocean swell, not what breaks on the reef.
- `sea_level_height_msl` is a model value, so treat tide as "low / mid / high, rising / falling", not centimetres.
- In late November the wet-season westerlies are in, so many days will honestly rate Poor on wind. That's correct, not a bug; the call above returned W–NW winds for most of today.

---

## 3. Data flow

```
 app launch / pull to refresh
          │
          ▼
 ModelPointer (bundled current.json)
          │  model == "openmeteo"? ───── yes ──► no Core ML loaded
          │                                         │
          ▼                                         │
 OpenMeteoClient  (async let, two calls in parallel)
   Marine:   past 2 days + next 3 days, 9 vars
   Forecast: same window, 3 wind vars + daily sunrise/sunset
          │
          ▼
 merge on UTC hour  →  [HourRecord]   (hours on a full grid, missing = nil)
          │
          ├── openmeteo path:  wave height = record.waveHeight
          │
          └── coreML path:     InputBuilder → 24 windows → WavePredictor
                               (any hour it can't predict → Open-Meteo, flagged)
          │
          ▼
 SurfRater (per hour) → BestWindow → ForecastViewModel → views
          │
          ▼
 cache last good responses (JSON in Caches/) for offline and failure states
```

### The two requests (tested today, both return 96 hourly rows with no gaps)

```
https://marine-api.open-meteo.com/v1/marine
  ?latitude=-8.85&longitude=115.05
  &hourly=wave_height,swell_wave_height,swell_wave_period,swell_wave_direction,
          sea_level_height_msl,wave_period,wind_wave_height,wind_wave_period,wind_wave_direction
  &past_days=2&forecast_days=3&timezone=GMT&cell_selection=sea

https://api.open-meteo.com/v1/forecast
  ?latitude=-8.85&longitude=115.05
  &hourly=wind_speed_10m,wind_gusts_10m,wind_direction_10m
  &daily=sunrise,sunset
  &past_days=2&forecast_days=3&timezone=GMT&cell_selection=sea
```

Notes:
- Use `forecast_days=3`, not 2. At 23:00 UTC, `2` only reaches the end of tomorrow UTC, and you need 24 hours ahead.
- `past_days=2` gives 48 past hours. The Core ML path needs 47 (see below).
- Wind comes in km/h, the same default as training. Don't pass `wind_speed_unit`.
- Times come back as `"2026-11-30T07:00"` with no zone. Parse them with a UTC `DateFormatter` (`yyyy-MM-dd'T'HH:mm`, `TimeZone(identifier: "UTC")`).
- Daily sunrise in GMT shows up under the *previous* UTC date (sunrise 21:50 UTC = 05:50 WITA). Treat the sunrise and sunset values as plain instants, not as "the sunrise for that date".
- The app uses `api.open-meteo.com/v1/forecast`; training used `historical-forecast-api`. They're the same weather models, the historical one is just the archive. Fine for the app.

### Model pointer

Bundle `models/current.json` as a resource. Decode only what you need:

```
struct ModelPointer: Decodable { let run: String; let model: String; let model_file: String?; let features_file: String? }
```

`model_file` is a repo path, so in the app map `model` to bundled resource names (`Riak<model>.mlpackage`, `features.json`) instead. A remote pointer later is a one-line URL change in the same type.

### When a Core ML model is in use (dormant today)

This is the part that's easy to get wrong:

- **Each model predicts one number:** wave height **24 hours after the last input hour**. It doesn't give a 24-hour curve.
- **For a 24-hour curve, run it 24 times.** The window ending at `now − 23h` predicts `now + 1h`, …, and the window ending at `now` predicts `now + 24h`. The earliest window starts at `now − 46h`, so you need 47 past hours, and `past_days=2` covers that.
- **The correction model** also takes `openmeteo` = Open-Meteo's `wave_height` for the target hour. Training used `wave_height_previous_day1` (a forecast made about a day earlier). The app passes the live forecast instead, which has a shorter lead time. That's slightly better information than training had, so mention it, don't fix it.
- **XGBoost has a different input contract.** Its `features.json` says `input: "f0..f407"`: 408 scalar inputs named `f{hour*17 + feature}`, hour 0 = oldest, each computed as `Float` then passed as `Double`. Linear, LSTM and correction take `x` with shape (1, 24, 17). `WavePredictor` should read `features.json["input"]` and branch on it, so the app works whichever model wins.

---

## 4. Swift structure

Split it so everything with logic is a **pure function on plain structs**. Those get unit tests; the views stay thin.

```
Riak/
  RiakApp.swift
  Spot/
    UluwatuSpot.swift          constants: lat/lon, offshoreFrom, thresholds, time zone
  Data/
    HourRecord.swift           one UTC hour, all fields Double? (nil = missing)
    OpenMeteoClient.swift      2 URLRequests, Decodable responses, merge → [HourRecord]
    ModelPointer.swift         bundled current.json + features.json (FeatureSpec)
    ForecastCache.swift        save/load last raw responses (optional, day 2)
  Prediction/
    InputBuilder.swift         pure: [HourRecord], endHour → [[Float]] 24×17 or nil
    WavePredictor.swift        Core ML wrapper, handles "x" and "f0..fN" contracts
    ForecastSource.swift       enum: .openMeteo / .coreML(name) → [Date: Double] wave heights
  Rating/
    SurfRater.swift            pure: HourInputs → HourRating (score, label, [Reason])
    BestWindow.swift           pure: [HourRating], sunrise/sunset → Verdict
  Features/Forecast/
    ForecastViewModel.swift    @Observable, state: loading / loaded / failed(cached?)
    ForecastScreen.swift       ScrollView + the cards below, .refreshable
    VerdictCard.swift
    WaveChart.swift            Swift Charts: LineMark + RectangleMark strip + RuleMark(now),
                               .chartXSelection(value:) for the tap/drag
    HourDetailCard.swift       renders [Reason]
    ConditionsCard.swift
    SourceFooter.swift
RiakTests/
  SurfRaterTests.swift
  BestWindowTests.swift
  InputBuilderGoldenTests.swift
  Fixtures/golden_windows.json
```

Key types (shapes only, for you to write):

```
struct HourRecord { let time: Date; var waveHeight, swellHeight, swellPeriod, swellDirection,
                    seaLevel, wavePeriod, windWaveHeight, windWavePeriod, windWaveDirection,
                    windSpeed, windGusts, windDirection: Double? }

struct Reason { let part: Part; let text: String; let points: Int; let ok: Bool }
struct HourRating { let time: Date; let score: Int; let label: Label; let reasons: [Reason] }
struct Verdict { let window: ClosedRange<Date>?; let label: Label; let warning: String? }
```

### InputBuilder: copy `features.py` exactly

The order of operations matters, because that's what Python does in `train.py`:

1. Put records on a **full hourly UTC grid**. A missing hour becomes a row of `nil`s.
2. **sin/cos first** for the three directions: `sin(deg × π/180)`, `cos(...)`. Day: `2π × ordinalDay / 365.25`, where the ordinal day comes from a **UTC** calendar (`Calendar(identifier: .gregorian)` with `timeZone = UTC`, `.ordinality(of: .day, in: .year, for:)`).
3. **Then interpolate** each of the 17 columns separately (so sin and cos are interpolated on their own, not the angle). Linear, only for runs of ≤ 3 nil hours that have a value on both sides. Longer runs stay nil. Polars `interpolate()` leaves leading and trailing nils alone, so do the same.
4. Window = the 24 rows ending at `endHour`, in `FEATURES` order (read the order from `features.json`, don't hard-code it). Any nil left → return `nil` for that window, so that hour falls back to Open-Meteo.

One subtle difference: Python interpolates over the whole split, but the app only sees 2 past days. A gap that touches the first fetched hour can't be filled in Swift. That's rare, it falls back safely, and the golden test below documents it.

### Golden test (Swift ≡ Python)

The idea: Python makes the fixture, Swift has to reproduce it.

1. A small Python script (yours, e.g. `scripts/make_golden.py`) takes about 60 hours of raw merged rows. Use a real fetch, then **punch holes on purpose**: a 2-hour gap in `swell_wave_period`, a 3-hour gap in `wind_direction_10m`, a 4-hour gap in `sea_level_height_msl`, and one fully missing hour (row deleted).
2. Run the same steps as training: `add_sin_cos` → `fill_short_gaps(FEATURES)` → slice windows exactly like `make_windows`.
3. Write `golden_windows.json`:
   ```
   { "features": [...17 names...],
     "rows":   [ { "time": "...Z", "wave_height": 1.9, "swell_wave_direction": 200, ... nulls kept }, ... ],
     "cases":  [ { "end": "...Z", "valid": true,  "x": [[17 floats] × 24] },
                 { "end": "...Z", "valid": false } ],             // windows that hit the 4h gap / missing hour
     "model_outputs": [ { "end": "...Z", "wave_height": 1.73 } ]  // optional: Python Core ML predict
   }
   ```
4. `InputBuilderGoldenTests` decodes `rows` into `[HourRecord]`, runs `InputBuilder` for each `end`, and asserts:
   - `valid` matches (nil vs non-nil)
   - every value within `1e-5` (Float32 rounding)
   - optional, once a model ships: `WavePredictor` output within `1e-4` of `model_outputs`. That's the same "Core ML must match Python" release check, now on the Swift side.
5. Re-run the script whenever `features.py` changes. If the fixture's `features` list differs from the bundled `features.json`, fail the test loudly.

Also worth a few plain tests: `SurfRaterTests` (one test per row of the wind table, the gate, the boundaries like 0.7 m and 13 s), and `BestWindowTests` (no Good hours, two runs with equal mean, a window cut off by sunset).

---

## 5. Suggested 2-day order

| When | What | Done when |
|---|---|---|
| Day 1 morning | `OpenMeteoClient` + `HourRecord` + merge, print in a preview | 96 merged hours on screen |
| Day 1 afternoon | `SurfRater` + `BestWindow` + their tests | Tests green |
| Day 1 evening | `ForecastScreen`: VerdictCard, WaveChart, HourDetail, Conditions, Footer | Looks right in the simulator, light and dark |
| Day 2 morning | `ModelPointer`, `ForecastSource` (`openmeteo` path), cache, error states | Airplane-mode launch shows cached data |
| Day 2 afternoon | `InputBuilder` + golden test (the portfolio "proof"), `WavePredictor` stub | Golden test green |
| Day 2 evening | README section + screenshots | Shipped |

If time runs short, cut in this order: cache → `WavePredictor` (keep `InputBuilder` + golden test, they show the engineering) → hour detail selection (show the current hour only).

## Open questions for you

1. ~~`offshoreFrom`~~ Decided: 110° (SE trades).
2. ~~Rating size~~ Decided: the displayed total `wave_height` (Open-Meteo's or a released model's), so a model that passes the checks changes the rating. Swell height still drives nothing directly. Period and direction come from the swell fields.
3. ~~Debug toggle~~ Decided: no toggle. The app only ever shows what `current.json` names, so it can't display a model that failed the release checks. The Core ML path is still covered by the golden test.
