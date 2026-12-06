# WizMarket shared receipt check lines, version 1 (`shared-receipt.v1`)

A [listing v3 shared receipt](listing.v3.md#shared-receipts-and-install-reports) holds its check results in `checks`. This contract fixes the exact text each of those lines may hold, so that a shared report has no place for a machine name, account label, path, link or id. The report producer writes only these lines, intake accepts only these lines, and the repository check refuses any other line. The six fields, their order and the file's path stay as listing v3 says.

The machine-readable copy is [`schema/shared-receipt.v1.json`](../schema/shared-receipt.v1.json): its `checks`, `slots` (one regular expression per slot, matched against the whole slot) and `results` hold the same identifiers, slots and templates as the tables below. Where this page and that file differ, neither is trusted: the repository's tests refuse the difference.

## A check line

Each line is `<verdict> <check>: <result>`, with single spaces as shown.

- `<verdict>` is `pass` or `fail`.
- `<check>` is one of the five check identifiers below.
- `<result>` is exactly one result template allowed for that verdict and that check, with each slot filled by a value of its type. Nothing may come before, between or after the template's own characters.

A producer whose own output does not fit a template reports the closest fixed result, such as `failed`, and keeps its raw output in the run's local record. It never copies free text into a shared report.

## Check identifiers

The identifiers are the driver kit's five checks, in the kit's order.

| Check | What ran |
| --- | --- |
| `version` | The driver reports its records version and schema. |
| `start` | The driver starts a run. |
| `wake` | The driver wakes the run. |
| `stop` | The driver stops the run. |
| `token` | No login or token passes through the driver. |

## Typed slots

A slot holds only a number in one of these forms. Whole numbers have no leading zero.

| Slot | Value |
| --- | --- |
| `{count}` | A whole number of at most six digits, such as `0` or `120`. |
| `{duration}` | A whole number of at most six digits, an optional decimal part of at most three digits, and one unit of `ms`, `s`, `m` or `h`, such as `120ms` or `2.5s`. |
| `{version}` | Two or three whole numbers of at most five digits joined by dots, with an optional leading `v`, or `v` and one such number: `1.2`, `1.2.0`, `v1.2.0` or `v1`. Four dotted numbers are refused, since that is an address. |
| `{score}` | Two whole numbers of at most six digits joined by a slash, such as `5/5`. |

## Result templates

In a template, `{count}`, `{duration}`, `{version}` and `{score}` are slots. Every other character is literal, including the fixed text `<note>`, which stands where the kit printed a status note's number, as in the [v1 kit receipt](listing.v1.md#the-receipt). A row marked any applies to all five checks.

| Verdict | Check | Result |
| --- | --- | --- |
| `pass` | any | `ok` |
| `pass` | any | `{score}` |
| `pass` | any | `{count} of {count} passed` |
| `pass` | any | `{version}` |
| `pass` | any | `answered in {duration}` |
| `pass` | any | `took {duration}` |
| `pass` | `version` | `openwiz:records v{count}, and the schema is driver v1` |
| `pass` | `version` | `version available` |
| `pass` | `version` | `version available, schema {version}` |
| `pass` | `start` | `the run posted builder status note <note>` |
| `pass` | `wake` | `the run edited builder status note <note>` |
| `pass` | `stop` | `the run ended, and a wake after it is refused` |
| `pass` | `token` | `no login or token passed through the driver` |
| `fail` | any | `failed` |
| `fail` | any | `did not respond` |
| `fail` | any | `timed out` |
| `fail` | any | `timed out after {duration}` |
| `fail` | any | `not run` |
| `fail` | any | `{score}` |
| `fail` | any | `{count} of {count} passed` |
| `fail` | `wake` | `not run: start failed` |
| `fail` | `stop` | `not run: start failed` |

## Changing this contract

This version is a fixed public format. A new check identifier, slot or template is a new version of this contract, taken up by the producer, intake and the check together.

## Synthetic lines

```text
pass version: openwiz:records v2, and the schema is driver v1
pass start: the run posted builder status note <note>
fail wake: timed out after 900s
fail stop: not run: start failed
pass token: no login or token passed through the driver
```
