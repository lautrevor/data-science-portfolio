# Who gets hurt: injury severity in 471,046 Canadian collision records

I wanted to know who gets hurt in a police-reported collision, and how much that depends on whether you were inside a vehicle.

The data is Transport Canada's [National Collision Database (NCDB)](https://open.canada.ca/data/en/dataset/1eb9eba7-71d1-4b30-9fb1-30cbdab7e63a) for 2019 and 2020: 471,046 person-level records, loaded into SQLite from the raw government files. SQL does the aggregation. R does the analysis and the charts.

The project has three parts: a road user comparison, a pedestrian breakdown, and a logistic regression on injury odds for vehicle occupants with a held-out prediction check.

---

## Finding 1: being outside the vehicle matters most

![Fatality rate by road user type](figures/road_user_fatality.png)

Per person involved in a police-reported injury collision, Canada, 2019 to 2020:

| Road user | Persons | Fatality % | × occupant fatality rate | Injured or killed % |
|---|---|---|---|---|
| Motorcyclist | 11,383 | 3.77 | 6.3× | 94.96 |
| Pedestrian | 18,950 | 3.17 | 5.3× | 97.86 |
| Cyclist | 8,989 | 0.99 | 1.7× | 96.25 |
| Driver | 280,893 | 0.61 | 1.0× | 53.45 |
| Passenger | 102,267 | 0.55 | 0.9× | 53.42 |

The occupant fatality rate is drivers and passengers combined, weighted by how many people are in each group.

Motorcyclists die at **6.3 times** the occupant rate and pedestrians at **5.3 times**.

I think the last column says more than the fatality rate does. Between 95 and 98 percent of people outside a vehicle were injured or killed, compared with 53 percent of people inside one. About half of everyone in a car walks away from a reported collision without an injury. Almost nobody on foot or on a bike does.

Cyclists surprised me. They get injured about as often as pedestrians and motorcyclists (96 percent), but their fatality rate is around 1 percent instead of 3 to 4.

Query: [`sql/01_road_user.sql`](sql/01_road_user.sql)

## Finding 2: pedestrians hit away from an intersection are 3.4 times as likely to die

![Pedestrian fatality rate by road configuration](figures/pedestrian_road_config.png)

| Road configuration (`C_RCFG`) | Pedestrians | Fatality % |
|---|---|---|
| At an intersection of public roads (02) | 10,746 | 1.94 |
| Not at an intersection, "mid-block" (01) | 4,656 | 6.59 |
| Driveway, parking lot entrance or laneway (03) | 912 | 2.74 |

Most pedestrian injuries happen at intersections. A pedestrian hit between intersections is much more likely to die, though: 6.59 percent, about **3.4 times** the rate at an intersection.

The data can't tell me why. The NCDB has no vehicle speed field. Cars probably move faster away from intersections, but that's my guess, not something this dataset shows.

I left configurations with fewer than 100 pedestrians off the chart (railroad crossings, bridges, tunnels, ramps and traffic circles, with 4 to 25 people each), because a rate on that few people doesn't mean much. 2,549 pedestrians have no road configuration recorded, so they're excluded.

I also checked whether the pedestrian coding is consistent. Only 1 pedestrian record has position or vehicle codes (`P_PSN`, `V_ID`) that contradict the pedestrian flag.

Query: [`sql/02_pedestrians.sql`](sql/02_pedestrians.sql)

## Finding 3: the outcome filter drops pedestrians far more than anyone else

The rates above only use rows where injury severity was recorded (`P_ISEV` in 1, 2, 3). That filter doesn't hit every group equally:

| Road user | Before filter | After | Dropped |
|---|---|---|---|
| Pedestrian | 22,709 | 18,950 | 16.6% |
| Driver | 296,152 | 280,893 | 5.2% |
| Motorcyclist | 11,658 | 11,383 | 2.4% |
| Cyclist | 9,049 | 8,989 | 0.7% |
| Passenger | 102,496 | 102,267 | 0.2% |

Pedestrians lose 16.6 percent of their rows to unknown severity, about 80 times the passenger rate. So the pedestrian numbers in Finding 1 come from a more filtered group than everyone else's. If the missing pedestrian outcomes lean one way, the comparison is biased, and nothing in this dataset tells me which way.

I can't fix this with the data I have, so I'm stating it here instead.

---

## Decisions

These are the choices that could change a number, and why I made them.

- Outcome filter: only `P_ISEV` 1, 2 or 3 (no injury, injury, fatality). Unknown severity is excluded and counted in Finding 3, not treated as "no injury".
- Road user: 28,982 rows (6.2 percent of the file) have no `P_USER` recorded. They're coded `U` in the raw data, become `NA` during cleaning, and are left out of every rate.
- Comparison baseline: the ratios in Finding 1 compare against all vehicle occupants, not drivers alone.
- Small groups: anything with fewer than 100 people shows up in the tables but not on the charts.
- Restraint use (regression only): `P_SAFE` 02 ("safety device used") counts as used and 01 as not used. I drop helmets (09, 11), reflective clothing (10), other devices (12) and "no device equipped" (13) instead of lumping them in with "did not use one". A helmet isn't a seatbelt, and a seat with no belt isn't a choice the person made.
- Regression population: drivers and passengers only, so "restraint" means the same thing in every row.
- Missing restraint: 49,425 occupants (12.9 percent) have no `P_SAFE` recorded and are left out of the regression. Only 27 percent of them were injured, against 57 percent of everyone else, so they aren't a random sample, and the model describes occupants whose restraint use was recorded.
- Clustered intervals: people in the same collision share weather and more, so their outcomes aren't independent. The regression's confidence intervals are clustered by collision (`sandwich::vcovCL`), and the 80/20 split is by collision too.
- Collision id: `C_CASE` repeats across the two years, so a collision is identified by year and case number together.
- Age bands: `P_AGE` is cut at 15, 24, 34, 44, 54 and 64.
- Unknown codes: `Q`, `QQ`, `U`, `UU` and `X` in the raw files become `NA`, never zero.
- The two years weren't coded the same way. I found this while cleaning. Since I pool the years and compare them, leaving it alone would have given wrong numbers that still looked fine. The fix is in [`notebooks/01_load_and_clean.ipynb`](notebooks/01_load_and_clean.ipynb).

## Limitations

- This is Canada, not BC. The NCDB has no province or location field, so I can't narrow it down geographically.
- There's no exposure data. The database records collisions, not trips, so nobody counts the people who travelled that day and got home fine. That means this shows who gets hurt once a serious collision has already happened. It doesn't say what causes collisions, or whether any road user is more likely to be in one.
- The population is already filtered. The NCDB only holds police-reported collisions with an injury or death, so minor crashes are mostly missing and every rate here assumes the crash was serious enough to report.
- There's no speed data, so any explanation that depends on speed (like the intersection result) is a guess I can't test.
- Weather is recorded per collision, so everyone in the same crash has the same value. The clustered intervals account for this, but the weather effects still rest on about 153,000 collisions, not 314,000 people.

## Finding 4: not wearing a seatbelt more than doubles the odds of injury

![Odds ratios for injury among vehicle occupants](figures/injury_odds_ratios.png)

A logistic regression on whether a driver or passenger was injured or killed, with restraint use, age, weather and year in the same model. 314,391 occupants in 152,993 collisions.

| Compared with | Odds ratio | 95% CI |
|---|---|---|
| Not restrained vs restrained | **2.28** | 2.08 to 2.49 |
| Age 0-15 vs 25-34 | 0.49 | 0.47 to 0.51 |
| Age 65+ vs 25-34 | 1.06 | 1.03 to 1.09 |
| Ages 16-24, 35-44, 45-54, 55-64 vs 25-34 | 0.98 to 1.02 | all cross 1.0 |
| Strong wind vs clear | 1.92 | 1.64 to 2.24 |
| Freezing rain, sleet or hail vs clear | 1.71 | 1.53 to 1.92 |
| Poor visibility vs clear | 1.33 | 1.22 to 1.44 |
| Overcast vs clear | 1.29 | 1.25 to 1.32 |
| Snow vs clear | 1.28 | 1.23 to 1.33 |
| Rain vs clear | 1.04 | 1.01 to 1.07 |
| 2020 vs 2019 | 1.03 | 1.01 to 1.04 |

An unrestrained occupant has about **2.3 times** the odds of being injured of a restrained one of the same age, in the same weather, in the same year.

Age barely matters for adults. Every band from 16 to 64 has an interval that crosses 1.0, so I can't tell any of them apart from 25 to 34. Children have about half the odds of injury, and people 65 and over are only slightly higher.

Bad weather pushes the odds up, from about 1.3 for overcast, snow or fog to 1.9 for strong wind. Rain is only 1.04, which I didn't expect.

These are associations among people who were already in a reported injury collision, not causes. The weather result could mean bad weather makes crashes worse, or that only the worse bad-weather crashes get reported. The data can't tell those apart.

Query: [`sql/03_occupants.sql`](sql/03_occupants.sql)

## Finding 5: the model explains the odds but can't predict who gets hurt

I fit the same model on 80 percent of collisions and tested it on the other 20 percent (62,651 occupants). The split is by collision, so people from the same crash never land on both sides.

| | Accuracy |
|---|---|
| Model | 58.7% |
| Always guess "injured" | 57.6% |

The model beats the baseline by about one point, and its AUC is 0.55, where 0.5 is a coin flip.

So these four variables say a lot about how the odds shift, and almost nothing about which person gets hurt. That makes sense. 97.6 percent of occupants were restrained, so the strongest effect only applies to a few people, and the things that probably decide injury most (speed, how the vehicles hit, vehicle size) aren't in the model or the database. I'm reporting the result as it is rather than tuning the model until it looks better.

---

## Repository

```
data/        NCD_2019.csv, NCD_2020.csv
sql/         collisions.db, 01_road_user.sql, 02_pedestrians.sql, 03_occupants.sql
notebooks/   01_load_and_clean.ipynb, 02_analysis.ipynb
figures/     road_user_fatality.png, pedestrian_road_config.png, injury_odds_ratios.png
```

Every query lives in a `.sql` file, and the notebook runs it from that file. That way the repo always matches what actually produced the numbers.

Tools: SQLite, R (DBI, RSQLite, dplyr, ggplot2, broom, sandwich), Google Colab.
