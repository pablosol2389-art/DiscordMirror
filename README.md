# Discord Mirror (v1.17 — Automatic Format-Aware Cropping, Username Header Parsing & Strictly Once-Per-Message Ingestion)

## What's New in v1.17
- **Automatic Format-Aware Discord Message Column Cropping (`auto_crop_discord_message_column`)**:
  - Dynamically detects Discord window dimensions and trims the left server/channel sidebar, top channel titlebar, bottom `"Message #channel"` input box, and right-hand member list sidebar automatically.
  - Masks the left circular avatar strip inside the message pane so profile pictures never leak symbol artifacts into OCR.
- **Formatting-Driven Username & Body Extraction (`image_to_data` + Header Anchoring)**:
  - Parses Discord's `Username + Timestamp` headers (`12:13 PM`, `Today at 3:42 PM`, `12/16/26, 5:49 PM`) to pull the clean username without ever importing the header or guild badges as message text.
  - Discards cut-off orphan lines above the first visible header when scrolling, strips inline reply-quote previews (`┌ @user ...`), and merges multi-line message bodies into a single clean message.
- **Strictly Once-Per-Message Deduplication (`ingested_message_keys`)**:
  - Tracks canonical `(channel, author, timestamp, normalized_text)` fingerprints plus fuzzy/containment checks so each Discord message is ingested once and never re-imported or re-triggered as Discord scrolls.
