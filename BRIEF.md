# Support operations review

Three synthetic experiments reuse the same users. Read each row separately.
Changes are B minus A per 1,000 assigned users. A resolution is a first closure with no recorded reopen in the 48-hour window.

## What changed at the same case mix?

| Experiment | A / B | Raw resolutions | Within segments | Mix shift | Reopens at fixed mix | CNY at fixed mix |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Early closure | 5,030 / 4,970 | +76.07 | +81.81 | -5.74 | +98.44 | -166.20 |
| Knowledge redesign | 5,030 / 4,970 | +88.75 | +94.45 | -5.70 | -15.29 | -120.71 |
| Uneven assignment | 4,218 / 5,782 | +98.65 | held | held | held | held |

Prioritize the knowledge redesign for engineering review. It raises durable resolutions while reducing both reopens and cost at a common mix. Keep the release on hold pending the [separate review](https://weizechen020420-sketch.github.io/liftcheck/release.html).

## Next decisions

### Early closure

Review reopened cases before counting closures as gains.

The **Payment issues** segment accounts for the largest absolute change in durable resolutions at common weights.

| Segment | A / B | B share of segment | Split warning | Resolution contribution per 1,000 |
| --- | ---: | ---: | --- | ---: |
| How-to questions | 2,309 / 2,195 | 48.7% | — | +25.19 |
| Payment issues | 1,475 / 1,482 | 50.1% | — | +30.86 |
| Returns and exchanges | 1,246 / 1,293 | 50.9% | — | +25.76 |

### Knowledge redesign

Review the improvement against interval estimates and unresolved engineering issues.

The **Payment issues** segment accounts for the largest absolute change in durable resolutions at common weights.

| Segment | A / B | B share of segment | Split warning | Resolution contribution per 1,000 |
| --- | ---: | ---: | --- | ---: |
| How-to questions | 2,309 / 2,195 | 48.7% | — | +28.68 |
| Payment issues | 1,475 / 1,482 | 50.1% | — | +38.24 |
| Returns and exchanges | 1,246 / 1,293 | 50.9% | — | +27.53 |

### Uneven assignment

Pause interpretation. Check enrollment, missing records and segment coverage.

Review these flags — `allocation`, `segment_allocation`.

The raw difference is descriptive. Check the planned 50/50 split before using it.

| Segment | A / B | B share of segment | Split warning | Resolution contribution per 1,000 |
| --- | ---: | ---: | --- | ---: |
| How-to questions | 1,920 / 2,584 | 57.4% | yes | held |
| Payment issues | 1,253 / 1,704 | 57.6% | yes | held |
| Returns and exchanges | 1,045 / 1,494 | 58.8% | yes | held |

## Reading the bridge

The reference population uses the average of the two arms’ segment shares. Within each segment we multiply the resolution-rate difference by that common share. For the mix shift we multiply the change in share by the average resolution rate. The two sums reconcile to the raw difference before rounding.

Every denominator includes users whose first contact remained open. Reopens and cost use the same common shares. Positive cost means higher spend in B. These are descriptive estimates. Check uncertainty and operational risks before a release.

The input has observation duration but no enrollment date. A daily trend cannot be recovered. See `mix.sql` in the source repository and [cell totals](mix.json) for the calculation.
