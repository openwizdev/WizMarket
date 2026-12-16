# Listing relationships and disclosures

This folder holds optional, public, per-listing sidecar records describing any relationship between OpenWiz and a project listed in `listings/`. Keeping disclosures beside `listings/` leaves `schema/listing.v3.json` and every listing file unchanged.

## Baseline

There are no relationship files here yet: every current listing was listed by OpenWiz itself, so the baseline is zero partners.

## Format

One file per listing at `relationships/<id>.json`, validated against [`schema/relationship.v1.json`](../schema/relationship.v1.json) by `check/check.py`:

- `id`: the listing id (`[a-z0-9-]{2,40}`), matching both the file name and an existing `listings/<id>.json`
- `relationship`: `"partner"`, `"affiliate"`, or `"none"`
- `disclosure`: one public sentence describing the relationship (no secrets, private identifiers, machine paths, or personal email addresses)
- `partner_ok`: boolean (`true` or `false`); only the boolean is public — any evidence behind it stays private
- `recorded_at`: UTC timestamp in RFC 3339 format (`YYYY-MM-DDTHH:MM:SSZ`)

Example:

```json
{
  "id": "example-driver",
  "relationship": "partner",
  "disclosure": "OpenWiz and Example Driver co-maintain the driver integration.",
  "partner_ok": true,
  "recorded_at": "2026-12-16T00:00:00Z"
}
```

## Counting and verification rules

- The ladder counts a listing as outside or partner only when its `publisher` is not `openwizdev`, or its sidecar has `partner_ok` set to `true`.
- A listing's `status` stays `listed` until a receipt or skill check exists.

## Check locally

```sh
python3 -I check/check.py check
```
