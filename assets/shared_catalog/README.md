# AstraKeys community catalogue

This directory contains the public catalogue manifest downloaded by AstraKeys. It is intentionally separate from each user's local playlist.

## Add a song

In AstraKeys, select a song in the Local tab and use the cloud/share button. The app opens a pre-filled GitHub issue. Review the title, notes, source and rights statement, then submit it.

A submitted issue is public as soon as it is posted. A song is **not added to the public catalogue automatically**. A repository maintainer must review it and add the exact comment `/catalog approve`. The workflow validates the submission and adds it to `catalog.json`; the next catalogue refresh makes it visible to every AstraKeys user.

## What may be published

Only publish an original arrangement you created, public-domain material, or material you have explicit permission to share. Do not copy songs from VP Sheets or another source into the public catalogue unless you have the right to redistribute that arrangement.

The catalogue is public. Do not put personal information into song titles, contributor names or source notes.

## Data format

`catalog.json` uses schema version 1 and stores a list of entries with `id`, `name`, `content`, `author`, `source` and `published_at`.
