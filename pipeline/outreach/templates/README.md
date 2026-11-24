# Email templates

There is one file per language, `<lang>.txt`, where `lang` is a code from `config/keywords.yaml`.
The first line must be `Subject: ...`. Placeholders use Python `string.Template` syntax:

| Placeholder        | Example                                              |
| ------------------ | ---------------------------------------------------- |
| `$organizer_name`  | `Berlin Sound Collective`                            |
| `$event_title`     | `Berlin Musikfestival 2027`                          |
| `$event_ref`       | `Berlin Musikfestival 2027 (Berlin, 14.03.2027)`     |
| `$needs`           | `Event-Plakaten, Social-Media-Karussells und einer Website` |
| `$sender_name`     | `GMAIL_SENDER_NAME`                                  |

Each language's `$needs` phrases live in `NEED_LABELS` in `../gmail_drafts.py`. They are
written to fit the template sentence: the German phrases are in the dative case because they
follow "bei".

Rules:

- Keep the opt-out footer in every template. It's required for GDPR and ePrivacy compliance, and helps with CAN-SPAM, CASL and LGPD.
- Leave out tracking pixels and link shorteners.
- **TODO:** have a native speaker review `es`, `pt`, `de`, `fr` and `it` before the first real campaign.
- **TODO:** add separate `pt-BR` and `pt-PT` variants, and formal ("Sie") versions for German B2B.
