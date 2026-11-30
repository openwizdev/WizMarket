# WizMarket revenue config v1

A business sets its own revenue terms in `revenue.json` at the registry root. The committed default is `{}`. An absent file has the same defaults. The registry check validates the working file, or the selected commit's file when called with `--rev`. A present file must be regular UTF-8 JSON. Unknown fields, repeated keys, private-looking text, and malformed records are refused with one diagnostic. Text values are nonempty, printable and on a single line.

| Optional field | Shape and defaults |
| --- | --- |
| `contract` | The literal `revenue.v1`, assumed if omitted. |
| `business` | A lowercase alphanumeric slug with single hyphens between groups. |
| `revenue_share` | A map from [listing v3 categories](listing.v3.md) to splits. Defaults to an empty map. |
| `creator_pricing` | An object with optional `models`, `prices`, `currency`, `default_split` and `model_splits`. Models are a distinct subset of `free`, `one-time`, `subscription` and `usage`. Prices are nonnegative JSON numbers keyed by permitted model. The free price, if specified, is zero. Currency is an optional three-letter uppercase code. The default split is optional and model splits are keyed by permitted model. No models, prices or splits are configured by default. |
| `sponsored_slots` | An object with optional boolean `enabled`, `label`, nonnegative integer `max_per_category` and `listings` array. When enabled, the label is `Sponsored` and the cap is positive. Each record has a unique listing `id` and optional integer `boost`. Defaults to disabled with cap zero and no listings. |
| `rank_boosts` | An object with optional boolean `enabled`, `label` and nonnegative integer `max_positions`. When enabled, the label is `Sponsored` and the cap is positive. Defaults to disabled with cap zero. |
| `referrals` | An object with the display `label` set to `Referral link`, which is also the default. Listing v3 still stores the maintainer-added referral block. |
| `paid_pilots` | An array of text-only offers, each with a unique `id` and `title`, `summary`, `price_note` and `contact_note`. Defaults to an empty list. |

A split has exactly the JSON number fields `creator_percent` and `market_percent`. Each is between 0 and 100 inclusive and they total exactly 100. For a configured model and optional category, use the model split if present, then the category split, then the default creator split. Compute the creator and market amounts from the configured model price and the selected percentages using decimal arithmetic. An absent price or split has no computed result. The calculation models a split only. It starts no payment or collection.

## Inputs to the index

Use `check/revenue.py`'s `load_config(root, rev, is_private=private)` with the same revision as the listing index and the registry's `private` checker. The result contains the normalized fields above. A supplied listing `boost` requires `rank_boosts.enabled: true` and must be an integer in `0..max_positions`, inclusive. Omission requests zero. The cap therefore applies even when a placement is configured ahead of enabling sponsorship. A supplied label in a disabled sponsored or rank-boost section must still be `Sponsored`.

`sponsored_slots.enabled` gates sponsored placements, `max_per_category` limits each category, and `listings` names the placements. The index uses the sponsored label, keeps earned rank, and emits shown rank separately. Disabled or absent boosts leave shown rank equal to earned rank. A referral alone affects neither rank.

## Updating a business config

Edit or add `revenue.json` in that business's registry, using public listing IDs and offer text. For example, this enables one sponsored slot per category and allows the identified listing to move up by one position.

```json
{
  "sponsored_slots": {"enabled": true, "label": "Sponsored", "max_per_category": 1,
                      "listings": [{"id": "syn-skill", "boost": 1}]},
  "rank_boosts": {"enabled": true, "label": "Sponsored", "max_positions": 1}
}
```

Run `python3 -I check/check.py check` before submitting the config. The check is read-only and preserves the original file on refusal. Run `python3 -I check/test_revenue.py` to exercise the config and payout cases. [WizMarket revenue decisions](https://github.com/openwizdev/OpenWiz/issues/3384#issuecomment-7236521678)
